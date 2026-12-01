from types import SimpleNamespace
from datetime import date, time, timedelta
from unittest.mock import Mock, patch
from contextlib import nullcontext

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from django.contrib.auth.hashers import check_password, make_password
from django.urls import Resolver404, resolve, reverse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.test import APIClient

from empleados.api import serializer as empleado_serializer
from empleados.api.serializer import (
    EmpleadosSerializer,
    RegistrosAsistenciasSerializer,
    validar_horas_asistencia,
)
from empleados.api.view import (
    EmpleadosViewSet,
    GruposAPIView,
    LiquidacionesSemanalesViewSet,
    hay_caja_abierta,
    rango_dia,
)
from empleados.models import Empleados


class CuentaEmpleadoInputTests(SimpleTestCase):
    def test_crear_cuenta_requiere_usuario_contrasena_y_grupo(self):
        serializer = EmpleadosSerializer()

        with self.assertRaises(serializers.ValidationError):
            serializer.validate({'usuario': 'ana'})

    def test_empleado_sin_cuenta_acepta_campos_de_cuenta_vacios(self):
        serializer = EmpleadosSerializer()

        result = serializer.validate({
            'usuario': '',
            'contrasena': '',
            'grupo_usuario': '',
        })

        self.assertEqual(result['usuario'], '')
        self.assertEqual(result['contrasena'], '')
        self.assertEqual(result['grupo_usuario'], '')

    def test_grupo_solo_no_bloquea_el_alta_sin_cuenta(self):
        serializer = EmpleadosSerializer()

        resultado = serializer.validate({
            'usuario': '',
            'contrasena': '',
            'grupo_usuario': 'Barbero',
        })

        self.assertEqual(resultado['grupo_usuario'], 'Barbero')

    def test_cuenta_completa_requiere_grupo(self):
        serializer = EmpleadosSerializer()

        with self.assertRaises(serializers.ValidationError):
            serializer.validate({
                'usuario': 'ana',
                'contrasena': 'ClaveFuerte!234',
                'grupo_usuario': '',
            })

    def test_dni_duplicado_no_se_permite(self):
        with patch(
            'empleados.api.serializer.Empleados.objects.filter'
        ) as filtrar:
            filtrar.return_value.exists.return_value = True

            with self.assertRaises(serializers.ValidationError):
                EmpleadosSerializer().validate_dni('30123456')

    def test_usuario_duplicado_no_se_permite_sin_importar_mayusculas(self):
        with patch.object(empleado_serializer, 'get_user_model') as modelo:
            modelo.return_value.objects.filter.return_value.exists.return_value = True

            with self.assertRaises(serializers.ValidationError):
                EmpleadosSerializer().validate_usuario('Ana')

    def test_patch_con_campos_vacios_conserva_la_cuenta(self):
        usuario = SimpleNamespace(
            username='ana',
            password=make_password('ClaveAnterior!234'),
            save=Mock(),
        )
        empleado = SimpleNamespace(id_user=usuario)
        serializer = EmpleadosSerializer(instance=empleado, partial=True)

        with (
            patch.object(
                serializers.ModelSerializer,
                'update',
                return_value=empleado,
            ),
            patch.object(empleado_serializer.transaction, 'atomic', nullcontext),
        ):
            serializer.update(empleado, {
                'usuario': '',
                'contrasena': '',
                'grupo_usuario': '',
            })

        self.assertEqual(usuario.username, 'ana')
        self.assertTrue(check_password('ClaveAnterior!234', usuario.password))
        usuario.save.assert_not_called()

    def test_patch_con_contrasena_almacena_hash(self):
        usuario = SimpleNamespace(
            username='ana',
            password='',
            set_password=lambda password: setattr(
                usuario,
                'password',
                make_password(password),
            ),
            save=Mock(),
        )
        empleado = SimpleNamespace(id_user=usuario)
        serializer = EmpleadosSerializer(instance=empleado, partial=True)

        with (
            patch.object(
                serializers.ModelSerializer,
                'update',
                return_value=empleado,
            ),
            patch.object(empleado_serializer.transaction, 'atomic', nullcontext),
        ):
            serializer.update(empleado, {'contrasena': 'ClaveNueva!567'})

        self.assertNotEqual(usuario.password, 'ClaveNueva!567')
        self.assertTrue(check_password('ClaveNueva!567', usuario.password))
        usuario.save.assert_called_once_with(update_fields=['password'])

    def test_respuesta_de_cuenta_no_incluye_contrasena(self):
        usuario = SimpleNamespace(
            get_username=lambda: 'ana',
            groups=Mock(),
        )
        usuario.groups.all.return_value = [SimpleNamespace(name='Barberos')]
        empleado = SimpleNamespace(id_user=usuario)

        resultado = EmpleadosSerializer().get_cuenta(empleado)

        self.assertEqual(resultado, {'usuario': 'ana', 'grupo': 'Barberos'})
        self.assertNotIn('contrasena', resultado)

    def test_crear_cuenta_asocia_usuario_directamente_al_empleado(self):
        usuario = SimpleNamespace(groups=Mock())
        empleado = SimpleNamespace(id_user=None, save=Mock())
        user_model = Mock()
        user_model.objects.create_user.return_value = usuario

        with (
            patch.object(empleado_serializer, 'get_user_model', return_value=user_model),
            patch.object(empleado_serializer.Group.objects, 'get') as obtener_grupo,
        ):
            obtener_grupo.return_value = SimpleNamespace(name='Barberos')
            EmpleadosSerializer()._guardar_cuenta(
                empleado,
                {
                    'usuario': 'ana',
                    'contrasena': 'ClaveFuerte!234',
                    'grupo_usuario': 'Barberos',
                },
            )

        self.assertIs(empleado.id_user, usuario)
        empleado.save.assert_called_once_with(update_fields=['id_user'])
        usuario.groups.set.assert_called_once()


class DatosEmpleadoInputTests(SimpleTestCase):
    def test_nombre_y_apellido_rechazan_numeros(self):
        serializer = EmpleadosSerializer()

        with self.assertRaises(serializers.ValidationError):
            serializer.validate_nombre('Juan1')
        with self.assertRaises(serializers.ValidationError):
            serializer.validate_apellido('Pérez2')

    def test_nombre_y_apellido_aceptan_letras_y_quitan_espacios_bordes(self):
        serializer = EmpleadosSerializer()

        self.assertEqual(serializer.validate_nombre('  José María '), 'José María')
        self.assertEqual(serializer.validate_apellido('  Muñoz '), 'Muñoz')

    def test_nombre_y_apellido_rechazan_mas_de_99_caracteres(self):
        texto_largo = 'a' * 100
        serializer = EmpleadosSerializer()

        with self.assertRaises(serializers.ValidationError):
            serializer.validate_nombre(texto_largo)
        with self.assertRaises(serializers.ValidationError):
            serializer.validate_apellido(texto_largo)

    def test_dni_rechaza_formatos_invalidos(self):
        serializer = EmpleadosSerializer()

        for dni in ('abc12345', '30.123.456', '123456', '123456789'):
            with self.subTest(dni=dni), self.assertRaises(serializers.ValidationError):
                serializer.validate_dni(dni)

    def test_telefono_rechaza_menos_de_7_digitos(self):
        with self.assertRaises(serializers.ValidationError):
            EmpleadosSerializer().validate_telefono('123456')

    def test_telefono_acepta_entre_7_y_16_digitos(self):
        serializer = EmpleadosSerializer()

        self.assertEqual(serializer.validate_telefono('3871234'), '3871234')
        self.assertEqual(serializer.validate_telefono(''), '')


class EmpleadosModelTests(SimpleTestCase):
    def test_id_user_es_una_relacion_one_to_one_con_el_usuario_de_django(self):
        field = Empleados._meta.get_field('id_user')

        self.assertTrue(field.one_to_one)
        self.assertIs(field.remote_field.model, get_user_model())
        self.assertEqual(field.db_column, 'id_user')

    def test_representacion_del_empleado_no_depende_de_rol(self):
        empleado = Empleados(
            nombre='Ada',
            apellido='Lovelace',
            dni='123',
        )

        self.assertEqual(str(empleado), 'Ada Lovelace (DNI: 123)')

    def test_eliminar_empleado_usa_estado_y_no_borra(self):
        empleado = SimpleNamespace(id_user=SimpleNamespace(is_active=True, save=Mock()), delete=Mock())

        with self.assertRaises(Exception) as ctx:
            EmpleadosViewSet().perform_destroy(empleado)

        self.assertIn('Usá el estado', str(ctx.exception))
        empleado.delete.assert_not_called()

    def test_eliminar_empleado_sin_usuario_tambien_bloquea_delete(self):
        empleado = SimpleNamespace(id_user=None, delete=Mock())

        with self.assertRaises(Exception) as ctx:
            EmpleadosViewSet().perform_destroy(empleado)

        self.assertIn('Usá el estado', str(ctx.exception))
        empleado.delete.assert_not_called()


class LiquidacionesQuerysetTests(SimpleTestCase):
    def test_no_permite_eliminar_liquidaciones(self):
        self.assertNotIn('delete', LiquidacionesSemanalesViewSet.http_method_names)

    def test_consulta_liquidaciones_sin_filtro_de_usuario(self):
        queryset = Mock()
        view = LiquidacionesSemanalesViewSet()

        with patch(
            'empleados.api.view.LiquidacionesSemanales.objects.select_related',
        ) as select_related:
            select_related.return_value.order_by.return_value = queryset
            result = view.get_queryset()

        self.assertIs(result, queryset)
        select_related.assert_called_once_with('id_empleado')
        queryset.filter.assert_not_called()


class PublicBarberosApiTests(SimpleTestCase):
    def test_barberos_son_publicos_y_solo_exponen_datos_necesarios(self):
        empleados = [
            SimpleNamespace(
                id_empleado=7,
                nombre='Ada',
                apellido='Lovelace',
                foto_empleado=SimpleNamespace(url='/media/ada.jpg'),
                dni='dato-privado',
                porcentaje_comision=50,
            )
        ]
        client = APIClient()

        with patch('empleados.api.view.Empleados.objects.filter') as filtrar:
            filtrar.return_value.distinct.return_value.order_by.return_value = empleados
            response = client.get('/api/barberos/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data,
            [{
                'id_empleado': 7,
                'nombre': 'Ada',
                'apellido': 'Lovelace',
                'foto_empleado': 'http://testserver/media/ada.jpg',
            }],
        )
        filtrar.assert_called_once_with(
            estado='activo',
            id_user__groups__name__in=('Barbero', 'Barberos', 'Administrador'),
        )

    def test_ruta_de_roles_ya_no_esta_registrada(self):
        with self.assertRaises(Resolver404):
            resolve('/api/roles/')

    def test_lista_administrativa_de_empleados_requiere_autenticacion(self):
        with patch(
            'empleados.api.view.EmpleadosViewSet.queryset',
            [],
        ):
            response = APIClient().get(reverse('empleados-list'))

        self.assertEqual(response.status_code, 401)

    def test_creacion_de_empleado_requiere_autenticacion(self):
        serializer = Mock()
        serializer.data = {'id_empleado': 7}
        with patch.object(EmpleadosViewSet, 'get_serializer', return_value=serializer):
            response = APIClient().post(
                reverse('empleados-list'),
                {'nombre': 'Ada'},
                format='json',
            )

        self.assertEqual(response.status_code, 401)
        serializer.save.assert_not_called()

    def test_grupos_de_usuario_requieren_autenticacion(self):
        client = APIClient()
        with patch.object(
            GruposAPIView,
            'queryset',
            [SimpleNamespace(id=3, name='Barberos')],
        ):
            response = client.get(reverse('grupos-list'))

        self.assertEqual(response.status_code, 401)


class VerificarDniApiTests(SimpleTestCase):
    def setUp(self):
        self.cliente = APIClient()
        grupos = SimpleNamespace(
            filter=lambda **kw: SimpleNamespace(
                exists=lambda: kw.get('name') == 'Administrador'
            )
        )
        usuario = SimpleNamespace(
            username='admin_test',
            is_active=True,
            is_authenticated=True,
            is_superuser=False,
            groups=grupos,
        )
        self.cliente.force_authenticate(user=usuario)

    def test_dni_disponible(self):
        with patch('empleados.api.view.Empleados.objects.filter') as filtrar:
            filtrar.return_value.exists.return_value = False
            respuesta = self.cliente.get(
                reverse('empleados-verificar-dni'),
                {'dni': '30123456'},
            )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.data, {'disponible': True})
        filtrar.assert_called_once_with(dni='30123456')

    def test_dni_duplicado(self):
        with patch('empleados.api.view.Empleados.objects.filter') as filtrar:
            filtrar.return_value.exists.return_value = True
            respuesta = self.cliente.get(
                reverse('empleados-verificar-dni'),
                {'dni': '30123456'},
            )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.data, {'disponible': False})

    def test_excluye_el_empleado_que_se_edita(self):
        with patch('empleados.api.view.Empleados.objects.filter') as filtrar:
            filtrar.return_value.exclude.return_value.exists.return_value = False
            respuesta = self.cliente.get(
                reverse('empleados-verificar-dni'),
                {'dni': '30123456', 'id_empleado': '7'},
            )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.data, {'disponible': True})
        filtrar.return_value.exclude.assert_called_once_with(pk='7')

    def test_rechaza_dni_invalido(self):
        respuesta = self.cliente.get(
            reverse('empleados-verificar-dni'),
            {'dni': 'abc'},
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('dni', respuesta.data)

    def test_requiere_autenticacion(self):
        respuesta = APIClient().get(
            reverse('empleados-verificar-dni'),
            {'dni': '30123456'},
        )

        self.assertEqual(respuesta.status_code, 401)


class AsistenciasRangoTests(SimpleTestCase):
    def test_rango_dia_cubre_veinticuatro_horas_locales(self):
        inicio, fin = rango_dia(date(2026, 11, 26))

        self.assertEqual(fin - inicio, timedelta(days=1))
        self.assertEqual(timezone.localtime(inicio).time(), time.min)
        self.assertEqual(timezone.localtime(fin).date(), date(2026, 11, 27))

    def test_ruta_de_asistencias_esta_registrada(self):
        self.assertEqual(resolve('/api/asistencias/').url_name, 'asistencias-list')
        self.assertEqual(
            resolve('/api/asistencias/dia/').url_name,
            'asistencias-dia',
        )


class AsistenciasCajaTests(SimpleTestCase):
    @patch('empleados.api.view.Cajas.objects.filter')
    def test_hay_caja_abierta_consulta_cajas_sin_cierre(self, filtrar):
        filtrar.return_value.exists.return_value = True

        self.assertTrue(hay_caja_abierta())
        filtrar.assert_called_once_with(fecha_cierre__isnull=True)

    def _cliente_autenticado(self):
        client = APIClient()
        grupos = SimpleNamespace(
            filter=lambda **kw: SimpleNamespace(
                exists=lambda: kw.get('name') in {'Administrador', 'Cajero'}
            )
        )
        user = SimpleNamespace(
            username='admin_test',
            is_active=True,
            is_authenticated=True,
            is_superuser=False,
            groups=grupos,
        )
        client.force_authenticate(user=user)
        return client

    @patch('empleados.api.view.hay_caja_abierta', return_value=False)
    def test_registrar_asistencia_sin_caja_devuelve_409(self, _):
        client = self._cliente_autenticado()
        response = client.post(
            '/api/asistencias/',
            {'id_empleado': 4},
            format='json',
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['detail'], 'No hay una caja abierta.')

    @patch('empleados.api.view.hay_caja_abierta', return_value=False)
    def test_editar_asistencia_sin_caja_devuelve_409(self, _):
        client = self._cliente_autenticado()
        response = client.patch(
            '/api/asistencias/1/',
            {'estado': 'presente'},
            format='json',
        )

        self.assertEqual(response.status_code, 409)


class AsistenciasHorasTests(SimpleTestCase):
    def test_hora_igual_es_valida(self):
        validar_horas_asistencia(time(9, 0), time(9, 0))

    def test_salida_anterior_se_rechaza(self):
        with self.assertRaises(serializers.ValidationError) as contexto:
            validar_horas_asistencia(time(9, 0), time(8, 59))

        self.assertIn('hora_salida', contexto.exception.detail)
        self.assertIn(
            'no puede ser anterior',
            str(contexto.exception.detail['hora_salida']),
        )

    def test_falta_una_de_las_horas_no_se_valida(self):
        validar_horas_asistencia(time(9, 0), None)
        validar_horas_asistencia(None, time(8, 0))

    def test_serializer_rechaza_salida_anterior_a_la_entrada_guardada(self):
        registro = SimpleNamespace(
            hora_entrada=time(9, 0),
            hora_salida=None,
        )
        serializer = RegistrosAsistenciasSerializer(
            instance=registro,
            data={'hora_salida': '08:00'},
            partial=True,
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn('hora_salida', serializer.errors)

    def test_serializer_acepta_salida_posterior_a_la_entrada_guardada(self):
        registro = SimpleNamespace(
            hora_entrada=time(9, 0),
            hora_salida=None,
        )
        serializer = RegistrosAsistenciasSerializer(
            instance=registro,
            data={'hora_salida': '09:15'},
            partial=True,
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_patch_que_no_toca_horas_no_bloquea_registros_historicos(self):
        registro = SimpleNamespace(
            hora_entrada=time(10, 0),
            hora_salida=time(9, 0),
        )
        serializer = RegistrosAsistenciasSerializer(
            instance=registro,
            data={'observacion': 'Corrección de legajo'},
            partial=True,
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
