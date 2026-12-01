from rest_framework import serializers

from api.validators import (
    validar_fecha_nacimiento,
    validar_nombre_persona,
    validar_telefono_persona,
)
from turnos.models import Clientes, Turnos, TurnosExpress


class DisponibilidadQuerySerializer(serializers.Serializer):
    empleado = serializers.IntegerField(min_value=1)
    desde = serializers.DateField()
    hasta = serializers.DateField()
    horas = serializers.ListField(
        child=serializers.TimeField(format='%H:%M', input_formats=['%H:%M']),
        allow_empty=False,
        max_length=24,
    )

    def validate(self, attrs):
        if attrs['hasta'] < attrs['desde']:
            raise serializers.ValidationError(
                {'hasta': 'Debe ser igual o posterior a desde.'}
            )
        if (attrs['hasta'] - attrs['desde']).days > 30:
            raise serializers.ValidationError(
                {'hasta': 'El rango no puede superar 31 días.'}
            )
        if len(set(attrs['horas'])) != len(attrs['horas']):
            raise serializers.ValidationError(
                {'horas': 'No se permiten horarios repetidos.'}
            )
        return attrs


class ReservaTurnoSerializer(serializers.Serializer):
    empleado = serializers.IntegerField(min_value=1)
    fecha = serializers.DateField()
    hora = serializers.TimeField(format='%H:%M', input_formats=['%H:%M'])
    nombre = serializers.CharField(
        allow_blank=False, trim_whitespace=True, max_length=80,
    )
    apellido = serializers.CharField(
        allow_blank=False, trim_whitespace=True, max_length=50,
    )
    telefono = serializers.CharField(
        allow_blank=False, trim_whitespace=True, max_length=16,
    )
    fecha_nacimiento = serializers.DateField(required=False, allow_null=True, default=None)
    servicios = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=True, default=list
    )
    id_servicio = serializers.IntegerField(min_value=1, required=False)

    def validate_nombre(self, valor):
        return validar_nombre_persona(valor, 'nombre', max_length=80)

    def validate_apellido(self, valor):
        return validar_nombre_persona(valor, 'apellido', max_length=50)

    def validate_telefono(self, valor):
        return validar_telefono_persona(
            valor, 'teléfono', obligatorio=True
        )

    def validate_fecha_nacimiento(self, valor):
        return validar_fecha_nacimiento(valor)


class ClientesSerializer(serializers.ModelSerializer):
    fecha_nacimiento = serializers.DateField(required=False, allow_null=True)

    class Meta:
        model = Clientes
        fields = ('id_cliente', 'nombre', 'apellido', 'telefono', 'fecha_nacimiento')

    def validate_nombre(self, value):
        return validar_nombre_persona(value, 'nombre', max_length=80)

    def validate_apellido(self, value):
        return validar_nombre_persona(value, 'apellido', max_length=50)

    def validate_telefono(self, value):
        return validar_telefono_persona(value, 'teléfono', obligatorio=True)

    def validate_fecha_nacimiento(self, value):
        return validar_fecha_nacimiento(value)


class TurnosSerializer(serializers.ModelSerializer):
    cliente = serializers.SerializerMethodField()
    barbero = serializers.SerializerMethodField()
    servicios = serializers.SerializerMethodField()
    hora = serializers.TimeField(format='%H:%M', read_only=True)

    class Meta:
        model = Turnos
        fields = (
            'id_turno',
            'fecha',
            'hora',
            'estado',
            'cliente',
            'barbero',
            'servicios',
        )

    def get_cliente(self, turno):
        cliente = turno.id_cliente
        if cliente is None:
            return None
        return {
            'id_cliente': cliente.pk,
            'nombre': cliente.nombre,
            'apellido': cliente.apellido,
            'telefono': cliente.telefono,
        }

    def get_barbero(self, turno):
        empleado = turno.id_empleado
        if empleado is None:
            return None
        return {
            'id_empleado': empleado.pk,
            'nombre': empleado.nombre,
            'apellido': empleado.apellido,
        }

    def get_servicios(self, turno):
        return [
            {
                'id_servicio': servicio.id_servicio.pk,
                'nombre': servicio.id_servicio.nombre,
                'precio': str(servicio.id_servicio.precio),
            }
            for servicio in turno.servicios_turnos.all()
            if servicio.id_servicio_id
        ]


class TurnosExpressSerializer(serializers.ModelSerializer):
    hora = serializers.TimeField(format='%H:%M', read_only=True)
    hora_fin = serializers.TimeField(format='%H:%M', read_only=True)
    cliente = serializers.SerializerMethodField()
    barbero = serializers.SerializerMethodField()
    servicio = serializers.CharField(source='id_servicio.nombre', read_only=True)

    class Meta:
        model = TurnosExpress
        fields = (
            'id_express',
            'fecha',
            'hora',
            'hora_fin',
            'estado',
            'cliente',
            'barbero',
            'servicio',
        )

    def get_cliente(self, turno):
        cliente = turno.id_cliente
        if cliente is None:
            return None
        return {
            'id_cliente': cliente.pk,
            'nombre': cliente.nombre,
            'apellido': cliente.apellido,
            'telefono': cliente.telefono,
        }

    def get_barbero(self, turno):
        empleado = turno.id_empleado
        if empleado is None:
            return None
        return {
            'id_empleado': empleado.pk,
            'nombre': empleado.nombre,
            'apellido': empleado.apellido,
        }
