from rest_framework import serializers

from api.validators import eliminar_archivo_anterior, validar_archivo_imagen
from servicios.models import EmpleadosServicios, Servicios


class ServiciosSerializer(serializers.ModelSerializer):
    class Meta:
        model = Servicios
        fields = ('id_servicio', 'nombre', 'descripcion', 'precio', 'estado', 'foto')

    def validate_nombre(self, value):
        nombre = value.strip()
        if not nombre:
            raise serializers.ValidationError('El nombre del servicio es obligatorio.')
        return nombre

    def validate_precio(self, value):
        if value < 0:
            raise serializers.ValidationError('El precio no puede ser negativo.')
        return value

    def validate_foto(self, archivo):
        return validar_archivo_imagen(archivo)

    def update(self, instance, validated_data):
        if 'foto' in validated_data:
            eliminar_archivo_anterior(instance, 'foto', validated_data['foto'])
        return super().update(instance, validated_data)

    def validate(self, attrs):
        estado = attrs.get('estado', getattr(self.instance, 'estado', True))
        if self.instance and estado is False:
            from servicios.models import ServiciosTurnos
            pendientes = ServiciosTurnos.objects.filter(
                id_servicio=self.instance,
                id_turno__estado__in=['pendiente', 'en curso'],
            ).count()
            if pendientes:
                plural = 's' if pendientes != 1 else ''
                raise serializers.ValidationError({
                    'estado': (
                        f'No se puede desactivar el servicio "{self.instance.nombre}" porque '
                        f'tiene {pendientes} turno{plural} pendiente{plural} o en curso. '
                        'Finalizá o cancelá esos turnos antes de desactivarlo.'
                    )
                })
        return attrs


class EmpleadosServiciosSerializer(serializers.ModelSerializer):
    descripcion = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')

    class Meta:
        model = EmpleadosServicios
        fields = ('id_empleado_servicio', 'id_empleado', 'id_servicio', 'descripcion')

    def validate(self, attrs):
        empleado = attrs.get('id_empleado', getattr(self.instance, 'id_empleado', None))
        servicio = attrs.get('id_servicio', getattr(self.instance, 'id_servicio', None))
        if empleado and getattr(empleado, 'estado', 'activo') != 'activo':
            raise serializers.ValidationError('El empleado está inactivo y no puede asignarse a servicios.')
        if servicio and getattr(servicio, 'estado', True) is False:
            raise serializers.ValidationError('El servicio está inactivo y no puede asignarse.')
        qs = EmpleadosServicios.objects.filter(id_empleado=empleado, id_servicio=servicio)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('Ese barbero ya está asignado a este servicio.')
        return attrs
