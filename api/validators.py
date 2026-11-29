from rest_framework import serializers

MAX_IMAGE_SIZE = 5 * 1024 * 1024


def validar_archivo_imagen(archivo):
    """Valida que el archivo subido sea una imagen y no supere los 5 MB."""
    if not archivo:
        return archivo

    content_type = str(getattr(archivo, 'content_type', '') or '')
    if not content_type.startswith('image/'):
        raise serializers.ValidationError(
            'El archivo debe ser una imagen (PNG, JPG o WebP).'
        )

    if getattr(archivo, 'size', 0) > MAX_IMAGE_SIZE:
        raise serializers.ValidationError('La imagen no puede superar los 5 MB.')

    return archivo


def eliminar_archivo_anterior(instancia, campo, nuevo):
    """Borra el archivo previo cuando se reemplaza o se quita una imagen."""
    anterior = getattr(instancia, campo, None)
    if anterior and anterior != nuevo:
        anterior.delete(save=False)
