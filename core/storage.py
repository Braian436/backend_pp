"""
Storage de Django que guarda los archivos subidos en Supabase Storage.

Los FileField siguen guardando en la base de datos la ruta relativa
(ej. "servicios/corte.jpeg"); este storage la sube al bucket y arma la URL
publica: {SUPABASE_URL}/storage/v1/object/public/{bucket}/{ruta}.
"""

import mimetypes
import posixpath
import uuid
from urllib import error, request
from urllib.parse import quote

from django.conf import settings
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class SupabaseStorage(Storage):
    def __init__(self, url=None, key=None, bucket=None, timeout=30):
        self.base_url = (url or settings.SUPABASE_URL).rstrip('/')
        self.key = key or settings.SUPABASE_SERVICE_KEY
        self.bucket = bucket or settings.SUPABASE_BUCKET
        self.timeout = timeout

    # ------------------------------------------------------------------
    # Helpers HTTP
    # ------------------------------------------------------------------
    def _ruta(self, name):
        return quote(name.replace('\\', '/').lstrip('/'))

    def _headers(self, extra=None):
        headers = {'apikey': self.key}
        # Las claves legacy (JWT) tambien deben ir como Bearer; las nuevas
        # "sb_secret_..." alcanzan con el header apikey.
        if self.key.startswith('eyJ'):
            headers['Authorization'] = f'Bearer {self.key}'
        headers.update(extra or {})
        return headers

    def _request(self, method, url, data=None, headers=None):
        req = request.Request(url, data=data, method=method, headers=self._headers(headers))
        try:
            with request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, resp.read()
        except error.HTTPError as exc:
            return exc.code, exc.read()

    # ------------------------------------------------------------------
    # API de Storage
    # ------------------------------------------------------------------
    def get_available_name(self, name, max_length=None):
        # Sufijo aleatorio para no pisar archivos sin tener que consultar Supabase.
        name = name.replace('\\', '/')
        carpeta, archivo = posixpath.split(name)
        base, ext = posixpath.splitext(archivo)
        sufijo = uuid.uuid4().hex[:8]
        if max_length:
            sobrante = len(carpeta) + len(ext) + len(sufijo) + 2
            base = base[: max(1, max_length - sobrante)]
        return posixpath.join(carpeta, f'{base}_{sufijo}{ext}')

    def _save(self, name, content):
        name = name.replace('\\', '/')
        if hasattr(content, 'seek'):
            content.seek(0)
        data = b''.join(content.chunks()) if hasattr(content, 'chunks') else content.read()
        content_type = (
            getattr(content, 'content_type', None)
            or mimetypes.guess_type(name)[0]
            or 'application/octet-stream'
        )
        status, body = self._request(
            'POST',
            f'{self.base_url}/storage/v1/object/{self.bucket}/{self._ruta(name)}',
            data=data,
            headers={'Content-Type': content_type, 'x-upsert': 'false'},
        )
        if status >= 400:
            raise OSError(
                f'No se pudo subir "{name}" a Supabase ({status}): '
                f'{body.decode(errors="replace")}'
            )
        return name

    def _open(self, name, mode='rb'):
        from django.core.files.base import ContentFile

        status, body = self._request('GET', self.url(name))
        if status >= 400:
            raise FileNotFoundError(name)
        return ContentFile(body, name=name)

    def delete(self, name):
        if not name:
            return
        self._request(
            'DELETE',
            f'{self.base_url}/storage/v1/object/{self.bucket}/{self._ruta(name)}',
        )

    def exists(self, name):
        status, _ = self._request('HEAD', self.url(name))
        return status == 200

    def url(self, name):
        if not name:
            return ''
        if name.startswith(('http://', 'https://')):
            return name
        return f'{self.base_url}/storage/v1/object/public/{self.bucket}/{self._ruta(name)}'
