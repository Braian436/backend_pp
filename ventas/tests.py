from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.test import SimpleTestCase
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from ventas.api.views import VentasViewSet


class VentasApiBaseTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.user = User(username='cajero_test', is_active=True)
        self.user._group_names = {'Cajero'}
        self.user._groups = SimpleNamespace(filter=lambda **kw: SimpleNamespace(exists=lambda: kw.get('name') in self.user._group_names))
        self.client.force_authenticate(user=self.user)

    @property
    def _auth_user(self):
        return self.user

    def tearDown(self):
        super().tearDown()

# monkeypatch-like: ensure permission checks see groups
_orig_getattribute = User.__getattribute__
def _ua_getattribute(self, name):
    if name == 'groups' and hasattr(self, '_groups'):
        return self._groups
    return _orig_getattribute(self, name)
User.__getattribute__ = _ua_getattribute

DATOS_ANULACION = {
    'motivo': 'Motivo válido de anulación',
    'usuario': 'cajero',
    'contrasena': 'clave',
}


class CrearTicketCajaTests(VentasApiBaseTests):
    @patch('ventas.api.views.Cajas.objects.filter')
    def test_crear_ticket_sin_caja_devuelve_409(self, filtrar):
        filtrar.return_value.exists.return_value = False

        response = self.client.post(
            '/api/ventas/crear-ticket/',
            {},
            format='json',
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['detail'], 'No hay una caja abierta.')


class VentasMetodosTests(VentasApiBaseTests):
    def test_no_permite_eliminar_ventas(self):
        response = self.client.delete('/api/ventas/1/')

        self.assertEqual(response.status_code, 405)
        self.assertNotIn('delete', VentasViewSet.http_method_names)

    def test_no_permite_editar_ventas(self):
        response = self.client.patch(
            '/api/ventas/1/',
            {'subtotal': '1.00'},
            format='json',
        )

        self.assertEqual(response.status_code, 405)
        self.assertNotIn('patch', VentasViewSet.http_method_names)
        self.assertNotIn('put', VentasViewSet.http_method_names)

    def test_no_permite_crear_venta_directa(self):
        response = self.client.post('/api/ventas/', {}, format='json')

        self.assertEqual(response.status_code, 405)


class AnularVentaTests(VentasApiBaseTests):
    def test_anular_exige_motivo_usuario_y_contrasena(self):
        response = self.client.post(
            '/api/ventas/1/anular/',
            {},
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('motivo', response.data)
        self.assertIn('usuario', response.data)
        self.assertIn('contrasena', response.data)

    @patch(
        'ventas.api.views.autenticar_cajero',
        side_effect=PermissionDenied('Usuario o contraseña incorrectos.'),
    )
    def test_anular_con_credenciales_invalidas_devuelve_403(self, _):
        response = self.client.post(
            '/api/ventas/1/anular/',
            DATOS_ANULACION,
            format='json',
        )

        self.assertEqual(response.status_code, 403)

    @patch('ventas.api.views.autenticar_cajero')
    @patch('ventas.api.views.Ventas.objects.select_for_update')
    def test_anular_venta_ya_anulada_devuelve_409(
        self,
        select_for_update,
        autenticar,
    ):
        autenticar.return_value = SimpleNamespace(pk=1, id_user_id=None)
        select_for_update.return_value.filter.return_value.first.return_value = (
            SimpleNamespace(anulada=True, estado=True)
        )

        with patch('ventas.api.views.transaction.atomic', nullcontext):
            response = self.client.post(
                '/api/ventas/1/anular/',
                DATOS_ANULACION,
                format='json',
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['detail'], 'La venta ya está anulada.')

    @patch('ventas.api.views.autenticar_cajero')
    @patch('ventas.api.views.Ventas.objects.select_for_update')
    def test_no_se_anula_un_ticket_pendiente(
        self,
        select_for_update,
        autenticar,
    ):
        autenticar.return_value = SimpleNamespace(pk=1, id_user_id=None)
        select_for_update.return_value.filter.return_value.first.return_value = (
            SimpleNamespace(anulada=False, estado=False)
        )

        with patch('ventas.api.views.transaction.atomic', nullcontext):
            response = self.client.post(
                '/api/ventas/1/anular/',
                DATOS_ANULACION,
                format='json',
            )

        self.assertEqual(response.status_code, 409)


class CancelarVentaTests(VentasApiBaseTests):
    def test_cancelar_exige_motivo(self):
        response = self.client.post(
            '/api/ventas/1/cancelar/',
            {},
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('motivo', response.data)

    @patch('ventas.api.views.Cajas.objects.select_related')
    @patch('ventas.api.views.Ventas.objects.select_for_update')
    def test_cancelar_sin_caja_abierta_devuelve_409(
        self,
        select_for_update,
        select_related,
    ):
        select_for_update.return_value.filter.return_value.first.return_value = (
            SimpleNamespace(anulada=False, estado=False)
        )
        select_related.return_value.filter.return_value.order_by.return_value.first.return_value = None

        with patch('ventas.api.views.transaction.atomic', nullcontext):
            response = self.client.post(
                '/api/ventas/1/cancelar/',
                {'motivo': 'Ticket duplicado en el mostrador'},
                format='json',
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['detail'], 'No hay una caja abierta.')


class ClienteNuevoValidacionTests(SimpleTestCase):
    def _serializer(self, **cambios):
        from ventas.api.serializers import ClienteNuevoSerializer

        datos = {
            'nombre': 'Ada',
            'apellido': 'Lovelace',
            'telefono': '3871234567',
        }
        datos.update(cambios)
        return ClienteNuevoSerializer(data=datos)

    def test_acepta_datos_validos(self):
        self.assertTrue(self._serializer().is_valid())

    def test_rechaza_nombre_con_numeros(self):
        serializer = self._serializer(nombre='Ada2')

        self.assertFalse(serializer.is_valid())
        self.assertIn('nombre', serializer.errors)

    def test_rechaza_telefono_corto(self):
        serializer = self._serializer(telefono='123456')

        self.assertFalse(serializer.is_valid())
        self.assertIn('telefono', serializer.errors)

    def test_rechaza_telefono_con_letras(self):
        serializer = self._serializer(telefono='387123ABC')

        self.assertFalse(serializer.is_valid())
        self.assertIn('telefono', serializer.errors)
