from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers
from rest_framework.authtoken.models import Token

from api.validators import eliminar_archivo_anterior, validar_archivo_imagen
from empleados.models import Empleados, LiquidacionesSemanales, RegistrosAsistencias


class EmpleadosSerializer(serializers.ModelSerializer):
    cuenta = serializers.SerializerMethodField()
    rol_laboral = serializers.SerializerMethodField()
    usuario = serializers.CharField(required=False, allow_blank=True, max_length=150, write_only=True)
    contrasena = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )
    grupo_usuario = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = Empleados
        fields = (
            'id_empleado',
            'rol_laboral',
            'nombre',
            'apellido',
            'dni',
            'telefono',
            'foto_empleado',
            'porcentaje_comision',
            'estado',
            'cuenta',
            'usuario',
            'contrasena',
            'grupo_usuario',
        )
        extra_kwargs = {
            # La unicidad se valida en validate_dni con un mensaje propio.
            'dni': {'validators': []},
        }

    def validate_foto_empleado(self, archivo):
        return validar_archivo_imagen(archivo)

    def _validar_texto_persona(self, value, etiqueta):
        texto = str(value or '').strip()
        if not texto:
            raise serializers.ValidationError(f'El {etiqueta} es obligatorio.')
        if any(caracter.isascii() and caracter.isdigit() for caracter in texto):
            raise serializers.ValidationError(f'El {etiqueta} no puede contener números.')
        if len(texto) > 99:
            raise serializers.ValidationError(f'El {etiqueta} no puede superar los 99 caracteres.')
        return texto

    def validate_nombre(self, value):
        return self._validar_texto_persona(value, 'nombre')

    def validate_apellido(self, value):
        return self._validar_texto_persona(value, 'apellido')

    def validate_dni(self, value):
        dni = str(value or '').strip()
        if not dni:
            raise serializers.ValidationError('El DNI es obligatorio.')
        if not dni.isdigit() or len(dni) not in (7, 8):
            raise serializers.ValidationError('Ingresá 7 u 8 números sin puntos.')
        queryset = Empleados.objects.filter(dni=dni)
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError('Ya existe un empleado con ese DNI.')
        return dni

    def validate_telefono(self, value):
        telefono = str(value or '').strip()
        if not telefono:
            return ''
        if not telefono.isdigit():
            raise serializers.ValidationError('El teléfono solo puede contener números.')
        if not 7 <= len(telefono) <= 16:
            raise serializers.ValidationError('El teléfono debe tener entre 7 y 16 dígitos.')
        return telefono

    def validate_usuario(self, value):
        usuario = str(value or '').strip()
        if not usuario:
            return ''
        cuentas = get_user_model().objects.filter(username__iexact=usuario)
        if self.instance is not None and self.instance.id_user_id:
            cuentas = cuentas.exclude(pk=self.instance.id_user_id)
        if cuentas.exists():
            raise serializers.ValidationError('Ese nombre de usuario ya está en uso.')
        return usuario

    def _obtener_cuenta(self, empleado):
        """Devuelve el usuario de auth vinculado al empleado, si existe."""
        if empleado is None:
            return None
        return empleado.id_user

    def get_rol_laboral(self, empleado):
        usuario = self._obtener_cuenta(empleado)
        if usuario is None:
            return ''
        grupo = usuario.groups.first()
        return grupo.name if grupo else ''

    def get_cuenta(self, empleado):
        usuario = self._obtener_cuenta(empleado)
        if usuario is None:
            return None
        grupo = next(iter(usuario.groups.all()), None)
        return {
            'usuario': usuario.get_username(),
            'grupo': grupo.name if grupo else '',
        }

    def validate(self, attrs):
        cuenta_existente = self._obtener_cuenta(self.instance)
        valores = {
            campo: attrs.get(campo, '')
            for campo in ('usuario', 'contrasena', 'grupo_usuario')
        }
        usuario = str(valores['usuario'] or '').strip()
        contrasena = valores['contrasena'] or ''
        nombre_grupo = str(valores['grupo_usuario'] or '').strip()

        if cuenta_existente is None:
            if bool(usuario) != bool(contrasena):
                raise serializers.ValidationError(
                    'Completá usuario y contraseña, o dejá ambos vacíos.'
                )
            if not usuario:
                # Empleado sin cuenta: los datos de acceso son opcionales.
                return attrs
            if not nombre_grupo:
                raise serializers.ValidationError({
                    'grupo_usuario': 'Seleccioná un grupo para crear la cuenta.',
                })

        if nombre_grupo and not Group.objects.filter(name=nombre_grupo).exists():
            raise serializers.ValidationError({
                'grupo_usuario': 'Seleccioná un grupo existente.',
            })

        if contrasena:
            errores = []
            if len(contrasena) < 8:
                errores.append('Debe tener al menos 8 caracteres.')
            if not any(caracter.isupper() for caracter in contrasena):
                errores.append('Debe incluir al menos una letra mayúscula.')
            if not any(caracter.isdigit() for caracter in contrasena):
                errores.append('Debe incluir al menos un número.')
            if not any(
                not caracter.isalnum() and not caracter.isspace()
                for caracter in contrasena
            ):
                errores.append('Debe incluir al menos un carácter especial.')
            if errores:
                raise serializers.ValidationError({'contrasena': errores})

            try:
                validate_password(contrasena, user=cuenta_existente)
            except DjangoValidationError as error:
                raise serializers.ValidationError({
                    'contrasena': error.messages,
                }) from error

        return attrs

    def _guardar_cuenta(self, empleado, datos):
        usuario = datos.get('usuario', '')
        contrasena = datos.get('contrasena', '')
        nombre_grupo = datos.get('grupo_usuario', '')
        if not any((usuario, contrasena, nombre_grupo)):
            return

        usuario_actual = self._obtener_cuenta(empleado)
        if usuario_actual is None:
            if not usuario or not contrasena:
                return
            User = get_user_model()
            usuario_nuevo = User.objects.create_user(
                username=usuario,
                password=contrasena,
            )
            empleado.id_user = usuario_nuevo
            empleado.save(update_fields=['id_user'])
        else:
            usuario_nuevo = usuario_actual
            campos_actualizados = []
            if usuario:
                usuario_actual.username = usuario
                campos_actualizados.append('username')
            if contrasena:
                usuario_actual.set_password(contrasena)
                campos_actualizados.append('password')
            if campos_actualizados:
                usuario_actual.save(update_fields=campos_actualizados)

        if nombre_grupo:
            grupo = Group.objects.get(name=nombre_grupo)
            usuario_nuevo.groups.set([grupo])

    def _sincronizar_acceso(self, empleado):
        usuario = self._obtener_cuenta(empleado)
        if usuario is None:
            return
        activo = (getattr(empleado, 'estado', 'activo') or 'activo') == 'activo'
        if getattr(usuario, 'is_active', True) != activo:
            usuario.is_active = activo
            usuario.save(update_fields=['is_active'])
        if not activo:
            Token.objects.filter(user=usuario).delete()

    def create(self, validated_data):
        datos_cuenta = {
            campo: validated_data.pop(campo, '')
            for campo in ('usuario', 'contrasena', 'grupo_usuario')
        }
        with transaction.atomic():
            empleado = super().create(validated_data)
            self._guardar_cuenta(empleado, datos_cuenta)
            self._sincronizar_acceso(empleado)
        return empleado

    def update(self, instance, validated_data):
        datos_cuenta = {
            campo: validated_data.pop(campo, '')
            for campo in ('usuario', 'contrasena', 'grupo_usuario')
        }
        if 'foto_empleado' in validated_data:
            eliminar_archivo_anterior(instance, 'foto_empleado', validated_data['foto_empleado'])
        with transaction.atomic():
            empleado = super().update(instance, validated_data)
            self._guardar_cuenta(empleado, datos_cuenta)
            self._sincronizar_acceso(empleado)
        return empleado


class BarberoPublicoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Empleados
        fields = ('id_empleado', 'nombre', 'apellido', 'foto_empleado')


ESTADOS_ASISTENCIA = ('presente', 'ausente', 'justificado')


def validar_horas_asistencia(hora_entrada, hora_salida):
    """La salida nunca puede ser anterior al ingreso."""
    if hora_entrada is None or hora_salida is None:
        return
    if hora_salida < hora_entrada:
        raise serializers.ValidationError({
            'hora_salida': 'La hora de salida no puede ser anterior a la hora de entrada.',
        })


class RegistrosAsistenciasSerializer(serializers.ModelSerializer):
    empleado_nombre = serializers.CharField(
        source='id_empleado.nombre',
        read_only=True,
    )
    empleado_apellido = serializers.CharField(
        source='id_empleado.apellido',
        read_only=True,
    )
    rol = serializers.SerializerMethodField()
    hora_entrada = serializers.TimeField(required=False, allow_null=True)
    hora_salida = serializers.TimeField(required=False, allow_null=True)
    estado = serializers.ChoiceField(
        choices=ESTADOS_ASISTENCIA,
        required=False,
        default='presente',
    )
    observacion = serializers.CharField(
        required=False,
        allow_blank=True,
        default='',
        max_length=200,
    )

    class Meta:
        model = RegistrosAsistencias
        fields = (
            'id_asistencias',
            'id_empleado',
            'empleado_nombre',
            'empleado_apellido',
            'rol',
            'fecha',
            'hora_entrada',
            'hora_salida',
            'fecha_modificacion',
            'estado',
            'observacion',
        )
        read_only_fields = ('fecha', 'fecha_modificacion')

    def get_rol(self, registro):
        usuario = getattr(registro.id_empleado, 'id_user', None)
        if usuario is None:
            return ''
        grupo = usuario.groups.first()
        return grupo.name if grupo else ''

    def validate(self, attrs):
        if 'hora_entrada' in attrs or 'hora_salida' in attrs:
            entrada = attrs.get('hora_entrada', getattr(self.instance, 'hora_entrada', None))
            salida = attrs.get('hora_salida', getattr(self.instance, 'hora_salida', None))
            validar_horas_asistencia(entrada, salida)
        return attrs


class GrupoUsuarioSerializer(serializers.ModelSerializer):
    class Meta:
        model = Group
        fields = ('id', 'name')


class LiquidacionesSemanalesSerializer(serializers.ModelSerializer):
    empleado_nombre = serializers.CharField(source='id_empleado.nombre', read_only=True)
    empleado_apellido = serializers.CharField(source='id_empleado.apellido', read_only=True)
    porcentaje_comision = serializers.DecimalField(
        source='id_empleado.porcentaje_comision', max_digits=5, decimal_places=2, read_only=True
    )

    class Meta:
        model = LiquidacionesSemanales
        fields = (
            'id_liquidacion', 'id_empleado', 'empleado_nombre', 'empleado_apellido',
            'porcentaje_comision', 'fecha_generacion', 'fecha_inicio', 'fecha_fin',
            'total_comision', 'total_a_pagar', 'estado',
        )
        read_only_fields = ('fecha_generacion',)

    def validate(self, attrs):
        inicio = attrs.get('fecha_inicio', getattr(self.instance, 'fecha_inicio', None))
        fin = attrs.get('fecha_fin', getattr(self.instance, 'fecha_fin', None))
        if inicio and fin and inicio > fin:
            raise serializers.ValidationError({'fecha_fin': 'La fecha fin debe ser posterior a la fecha inicio.'})
        for campo in ('total_comision', 'total_a_pagar'):
            valor = attrs.get(campo, getattr(self.instance, campo, None))
            if valor is not None and valor < 0:
                raise serializers.ValidationError({campo: 'No puede ser negativo.'})
        return attrs
