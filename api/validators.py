import datetime

from rest_framework import serializers

MAX_IMAGE_SIZE = 5 * 1024 * 1024

NOMBRE_PERSONA_MAX = 99
DNI_MIN = 7
DNI_MAX = 8
TELEFONO_MIN = 7
TELEFONO_MAX = 16


def validar_nombre_persona(valor, etiqueta, max_length=NOMBRE_PERSONA_MAX):
    """Nombre/apellido obligatorio, sin dígitos y con longitud máxima."""
    texto = str(valor or '').strip()
    if not texto:
        raise serializers.ValidationError(f'El {etiqueta} es obligatorio.')
    if any(caracter.isascii() and caracter.isdigit() for caracter in texto):
        raise serializers.ValidationError(f'El {etiqueta} no puede contener números.')
    if len(texto) > max_length:
        raise serializers.ValidationError(
            f'El {etiqueta} no puede superar los {max_length} caracteres.'
        )
    return texto


def validar_telefono_persona(valor, etiqueta='teléfono', obligatorio=False):
    """Teléfono opcional u obligatorio, solo dígitos y entre 7 y 16."""
    texto = str(valor or '').strip()
    if not texto:
        if obligatorio:
            raise serializers.ValidationError(f'El {etiqueta} es obligatorio.')
        return ''
    if not texto.isdigit():
        raise serializers.ValidationError(f'El {etiqueta} solo puede contener números.')
    if not TELEFONO_MIN <= len(texto) <= TELEFONO_MAX:
        raise serializers.ValidationError(
            f'El {etiqueta} debe tener entre {TELEFONO_MIN} y {TELEFONO_MAX} dígitos.'
        )
    return texto


def validar_fecha_nacimiento(valor):
    """La fecha de nacimiento no puede ser futura."""
    if valor is None:
        return valor

    if valor > datetime.date.today():
        raise serializers.ValidationError('La fecha de nacimiento no puede ser futura.')
    return valor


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
