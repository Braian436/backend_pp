from contextlib import nullcontext
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.test import APIClient, APIRequestFactory

from api.permissions import EsAdministrador, EsAdministradorOCajero
from empleados.models import Empleados
from turnos.api.horarios import es_dia_habil, es_reservable
from turnos.api.serializer import ReservaTurnoSerializer
from turnos.api.view import (
    ClientesViewSet,
    TurnosExpressViewSet,
    TurnosViewSet,
    motivo_para_no_iniciar,
)


class HorariosReservaTests(SimpleTestCase):
    def setUp(self):
        self.ahora = timezone.make_aware(datetime(2026, 11, 26, 17, 0))

    def test_margen_minimo_de_cinco_minutos(self):
        dia = date(2026, 11, 26)
        self.assertFalse(es_reservable(dia, time(16, 59), ahora=self.ahora))
        self.assertFalse(es_reservable(dia, time(17, 4), ahora=self.ahora))
        self.assertTrue(es_reservable(dia, time(17, 5), ahora=self.ahora))
        self.assertTrue(
            es_reservable(dia + timedelta(days=1), time(9, 0), ahora=self.ahora)
        )

    def test_domingos_estan_cerrados(self):
        self.assertFalse(es_dia_habil(date(2026, 11, 29)))
        self.assertTrue(es_dia_habil(date(2026, 11, 28)))


class TurnosApiTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.dia = timezone.localdate() + timedelta(days=2)

    def test_disponibilidad_retorna_cada_horario_candidato(self):
        occupied_query = Mock()
        occupied_query.values_list.return_value = [
            (self.dia, time(10, 0)),
        ]
        with (
            patch('turnos.api.view.Empleados.objects.filter') as employees,
            patch('turnos.api.view.Turnos.objects.filter', return_value=occupied_query),
        ):
            employees.return_value.first.return_value = SimpleNamespace(estado='activo')
            response = self.client.get(
                '/api/turnos/disponibilidad/',
                {
                    'empleado': 7,
                    'desde': self.dia.isoformat(),
                    'hasta': self.dia.isoformat(),
                    'horas': ['09:00', '10:00'],
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data['slots'],
            [
                {
                    'fecha': self.dia.isoformat(),
                    'hora': '09:00',
                    'estado': 'disponible',
                    'disponible': True,
                    'motivo': None,
                },
                {
                    'fecha': self.dia.isoformat(),
                    'hora': '10:00',
                    'estado': 'ocupado',
                    'disponible': False,
                    'motivo': 'ocupado',
                },
            ],
        )

    def test_disponibilidad_marca_horarios_pasados_como_no_disponibles(self):
        occupied_query = Mock()
        occupied_query.values_list.return_value = []
        limite = timezone.make_aware(datetime(2026, 11, 26, 17, 0))
        with (
            patch('turnos.api.view.Empleados.objects.filter') as employees,
            patch('turnos.api.view.Turnos.objects.filter', return_value=occupied_query),
            patch('turnos.api.view.hora_limite', return_value=limite),
        ):
            employees.return_value.first.return_value = SimpleNamespace(estado='activo')
            response = self.client.get(
                '/api/turnos/disponibilidad/',
                {
                    'empleado': 7,
                    'desde': '2026-11-26',
                    'hasta': '2026-11-26',
                    'horas': ['16:00', '17:10'],
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data['slots'],
            [
                {
                    'fecha': '2026-11-26',
                    'hora': '16:00',
                    'estado': 'ocupado',
                    'disponible': False,
                    'motivo': 'hora_no_disponible',
                },
                {
                    'fecha': '2026-11-26',
                    'hora': '17:10',
                    'estado': 'disponible',
                    'disponible': True,
                    'motivo': None,
                },
            ],
        )

    def test_disponibilidad_marca_el_domingo_como_cerrado(self):
        occupied_query = Mock()
        occupied_query.values_list.return_value = []
        with (
            patch('turnos.api.view.Empleados.objects.filter') as employees,
            patch('turnos.api.view.Turnos.objects.filter', return_value=occupied_query),
        ):
            employees.return_value.first.return_value = SimpleNamespace(estado='activo')
            response = self.client.get(
                '/api/turnos/disponibilidad/',
                {
                    'empleado': 7,
                    'desde': '2026-11-29',
                    'hasta': '2026-11-29',
                    'horas': ['10:00'],
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data['slots'],
            [{
                'fecha': '2026-11-29',
                'hora': '10:00',
                'estado': 'ocupado',
                'disponible': False,
                'motivo': 'dia_cerrado',
            }],
        )

    def test_reserva_rechaza_domingo_sin_crear_cliente(self):
        with (
            patch(
                'turnos.api.view.obtener_cliente_por_telefono'
            ) as obtener_cliente,
            patch('turnos.api.view.Clientes.objects.create') as crear_cliente,
            patch('turnos.api.view.Turnos.objects.create') as crear,
        ):
            response = self.client.post(
                '/api/turnos/reservas/',
                {
                    'empleado': 7,
                    'fecha': '2026-11-29',
                    'hora': '10:00',
                    'nombre': 'Ada',
                    'apellido': 'Lovelace',
                    'telefono': '5551234',
                },
                format='json',
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['error']['code'], 'dia_no_habil')
        obtener_cliente.assert_not_called()
        crear_cliente.assert_not_called()
        crear.assert_not_called()

    def test_reserva_rechaza_horario_ocupado_sin_crear_cliente(self):
        occupied_query = Mock()
        occupied_query.exists.return_value = True
        employee = SimpleNamespace(pk=7, estado='activo')
        with (
            patch('turnos.api.view.transaction.atomic', return_value=nullcontext()),
            patch(
                'turnos.api.view.Empleados.objects.select_for_update'
            ) as employees,
            patch('turnos.api.view.Turnos.objects.filter', return_value=occupied_query),
            patch(
                'turnos.api.view.obtener_cliente_por_telefono'
            ) as obtener_cliente,
            patch('turnos.api.view.Clientes.objects.create') as crear_cliente,
        ):
            employees.return_value.get.return_value = employee
            response = self.client.post(
                '/api/turnos/reservas/',
                {
                    'empleado': 7,
                    'fecha': self.dia.isoformat(),
                    'hora': '10:00',
                    'nombre': 'Ada',
                    'apellido': 'Lovelace',
                    'telefono': '5551234',
                },
                format='json',
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['error']['code'], 'slot_unavailable')
        obtener_cliente.assert_not_called()
        crear_cliente.assert_not_called()

    def test_reserva_rechaza_horario_sin_margen_sin_crear_cliente(self):
        with (
            patch('turnos.api.view.es_reservable', return_value=False),
            patch(
                'turnos.api.view.obtener_cliente_por_telefono'
            ) as obtener_cliente,
            patch('turnos.api.view.Clientes.objects.create') as crear_cliente,
            patch('turnos.api.view.Turnos.objects.create') as crear,
        ):
            response = self.client.post(
                '/api/turnos/reservas/',
                {
                    'empleado': 7,
                    'fecha': self.dia.isoformat(),
                    'hora': '10:00',
                    'nombre': 'Ada',
                    'apellido': 'Lovelace',
                    'telefono': '5551234',
                },
                format='json',
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['error']['code'], 'hora_no_disponible')
        obtener_cliente.assert_not_called()
        crear_cliente.assert_not_called()
        crear.assert_not_called()

    def test_reserva_reutiliza_cliente_y_crea_turno_pendiente(self):
        occupied_query = Mock()
        occupied_query.exists.return_value = False
        employee = SimpleNamespace(pk=7, estado='activo')
        customer = SimpleNamespace(pk=12)
        booking = SimpleNamespace(
            pk=34,
            fecha=self.dia,
            hora=time(10, 0),
            estado='pendiente',
        )
        with (
            patch(
                'turnos.api.view.transaction.atomic',
                return_value=nullcontext(),
            ) as atomic,
            patch(
                'turnos.api.view.Empleados.objects.select_for_update'
            ) as employees,
            patch('turnos.api.view.Turnos.objects.filter', return_value=occupied_query),
            patch(
                'turnos.api.view.obtener_cliente_por_telefono',
                return_value=customer,
            ) as get_cliente,
            patch('turnos.api.view.Turnos.objects.create', return_value=booking),
        ):
            employees.return_value.get.return_value = employee
            response = self.client.post(
                '/api/turnos/reservas/',
                {
                    'empleado': 7,
                    'fecha': self.dia.isoformat(),
                    'hora': '10:00',
                    'nombre': 'Ada',
                    'apellido': 'Lovelace',
                    'telefono': '5551234',
                },
                format='json',
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['cliente'], 12)
        self.assertEqual(response.data['estado'], 'pendiente')
        atomic.assert_called_once_with()
        employees.assert_called_once_with()
        get_cliente.assert_called_once_with('5551234')

    def test_reserva_rechaza_datos_invalidos_con_error_consistente(self):
        response = self.client.post(
            '/api/turnos/reservas/',
            {'empleado': 'no-es-id'},
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['error']['code'], 'validation_error')

    def test_reserva_informa_empleado_inexistente(self):
        with (
            patch('turnos.api.view.transaction.atomic', return_value=nullcontext()),
            patch(
                'turnos.api.view.Empleados.objects.select_for_update'
            ) as employees,
        ):
            employees.return_value.get.side_effect = Empleados.DoesNotExist
            response = self.client.post(
                '/api/turnos/reservas/',
                {
                    'empleado': 999,
                    'fecha': self.dia.isoformat(),
                    'hora': '10:00',
                    'nombre': 'Ada',
                    'apellido': 'Lovelace',
                    'telefono': '5551234',
                },
                format='json',
            )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.data['error']['code'], 'employee_not_found')


class ClientesPermisosTests(SimpleTestCase):
    def setUp(self):
        self.factory = APIRequestFactory()

    def _usuario(self, grupo):
        grupos = Mock()
        grupos.filter.side_effect = lambda name=None: [object()] if name == grupo else []
        return SimpleNamespace(
            is_authenticated=True,
            is_superuser=False,
            groups=grupos,
        )

    def _vista(self, accion, usuario, telefono=None):
        solicitud = self.factory.get('/api/clientes/')
        solicitud.user = usuario
        solicitud.query_params = {'telefono': telefono} if telefono else {}
        vista = ClientesViewSet()
        vista.action = accion
        vista.request = solicitud
        return vista

    def test_listado_clientes_permite_cajero(self):
        vista = self._vista('list', self._usuario('Cajero'))
        permisos = vista.get_permissions()
        self.assertEqual(len(permisos), 1)
        self.assertIsInstance(permisos[0], EsAdministradorOCajero)

    def test_busqueda_por_telefono_sigue_siendo_publica(self):
        usuario = SimpleNamespace(is_authenticated=False, is_superuser=False, groups=Mock())
        vista = self._vista('list', usuario, telefono='3871234567')
        permisos = vista.get_permissions()
        self.assertEqual(len(permisos), 1)
        self.assertIsInstance(permisos[0], AllowAny)

    def test_escritura_clientes_sigue_siendo_solo_admin(self):
        vista = self._vista('create', self._usuario('Cajero'))
        permisos = vista.get_permissions()
        self.assertEqual(len(permisos), 1)
        self.assertIsInstance(permisos[0], EsAdministrador)


class IniciarTurnoHorarioTests(SimpleTestCase):
    def _ahora(self, hora, dia=None):
        dia = dia or date(2026, 11, 26)
        return timezone.make_aware(datetime.combine(dia, hora))

    def test_administrador_no_necesita_asistencia(self):
        with patch(
            'turnos.api.view.RegistrosAsistencias.objects.filter'
        ) as asistencias:
            self.assertIsNone(
                motivo_para_no_iniciar(
                    1,
                    requerir_presencia=False,
                    ahora=self._ahora(time(12, 0)),
                )
            )

        asistencias.assert_not_called()

    def test_barbero_sin_asistencia_no_puede_iniciar(self):
        with patch(
            'turnos.api.view.RegistrosAsistencias.objects.filter'
        ) as asistencias:
            asistencias.return_value.exists.return_value = False
            motivo = motivo_para_no_iniciar(
                1, ahora=self._ahora(time(12, 0))
            )

        self.assertIn('no está presente', motivo)

    def test_barbero_con_entrada_y_sin_salida_puede_iniciar(self):
        with patch(
            'turnos.api.view.RegistrosAsistencias.objects.filter'
        ) as asistencias:
            asistencias.return_value.exists.return_value = True
            motivo = motivo_para_no_iniciar(
                1, ahora=self._ahora(time(12, 0))
            )

        self.assertIsNone(motivo)
        filtros = asistencias.call_args.kwargs
        self.assertEqual(filtros['estado'], 'presente')
        self.assertIs(filtros['hora_entrada__isnull'], False)
        self.assertIs(filtros['hora_salida__isnull'], True)

    def test_antes_de_las_diez_no_puede_iniciar(self):
        motivo = motivo_para_no_iniciar(
            1,
            requerir_presencia=False,
            ahora=self._ahora(time(9, 59)),
        )

        self.assertIn('10:00 y las 22:00', motivo)

    def test_despues_de_las_veintidos_no_puede_iniciar(self):
        motivo = motivo_para_no_iniciar(
            1,
            requerir_presencia=False,
            ahora=self._ahora(time(22, 1)),
        )

        self.assertIn('10:00 y las 22:00', motivo)

    def test_domingo_no_puede_iniciar(self):
        motivo = motivo_para_no_iniciar(
            1,
            requerir_presencia=False,
            ahora=self._ahora(time(12, 0), dia=date(2026, 11, 29)),
        )

        self.assertIn('domingos', motivo)


class IniciarTurnoEndpointTests(SimpleTestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.turno = SimpleNamespace(pk=1, id_empleado_id=5, estado='pendiente')

    def _request(self, admin=False):
        solicitud = self.factory.post('/api/turnos/1/iniciar/')
        solicitud.user = SimpleNamespace(
            is_authenticated=True,
            is_superuser=admin,
            groups=SimpleNamespace(
                filter=lambda **kw: SimpleNamespace(exists=lambda: admin)
            ),
        )
        return solicitud

    def test_turno_normal_rechaza_con_409(self):
        with (
            patch('turnos.api.view.transaction.atomic', nullcontext),
            patch.object(TurnosViewSet, 'get_object', return_value=self.turno),
            patch('turnos.api.view.Turnos.objects.select_for_update') as turnos,
            patch(
                'turnos.api.view.motivo_para_no_iniciar',
                return_value='No disponible.',
            ) as motivo,
        ):
            turnos.return_value.select_related.return_value.prefetch_related.return_value.get.return_value = (
                self.turno
            )
            response = TurnosViewSet().iniciar(self._request(admin=True), pk=1)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['detail'], 'No disponible.')
        self.assertFalse(motivo.call_args.kwargs['requerir_presencia'])

    def test_turno_express_rechaza_con_409(self):
        with (
            patch('turnos.api.view.transaction.atomic', nullcontext),
            patch.object(
                TurnosExpressViewSet, 'get_object', return_value=self.turno
            ),
            patch(
                'turnos.api.view.motivo_para_no_iniciar',
                return_value='No disponible.',
            ),
        ):
            response = TurnosExpressViewSet().iniciar(self._request(), pk=1)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['detail'], 'No disponible.')


class ReservaTurnoValidacionTests(SimpleTestCase):
    def _datos(self, **extra):
        base = {
            'empleado': 1,
            'fecha': '2026-11-26',
            'hora': '12:00',
            'nombre': 'Ada',
            'apellido': 'Lovelace',
            'telefono': '5551234',
            'servicios': [1],
        }
        base.update(extra)
        return base

    def test_nombre_demasiado_largo_no_llega_a_la_base(self):
        serializer = ReservaTurnoSerializer(data=self._datos(nombre='N' * 81))
        self.assertFalse(serializer.is_valid())
        self.assertIn('nombre', serializer.errors)

    def test_nombre_con_numeros_es_invalido(self):
        serializer = ReservaTurnoSerializer(data=self._datos(nombre='Ada2'))
        self.assertFalse(serializer.is_valid())
        self.assertIn('nombre', serializer.errors)

    def test_apellido_con_numeros_es_invalido(self):
        serializer = ReservaTurnoSerializer(
            data=self._datos(apellido='Love1ace')
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn('apellido', serializer.errors)

    def test_fecha_nacimiento_futura_es_invalida(self):
        serializer = ReservaTurnoSerializer(
            data=self._datos(fecha_nacimiento='2099-01-01')
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn('fecha_nacimiento', serializer.errors)

    def test_apellido_demasiado_largo_no_llega_a_la_base(self):
        serializer = ReservaTurnoSerializer(
            data=self._datos(apellido='A' * 51)
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn('apellido', serializer.errors)

    def test_telefono_de_mas_de_dieciseis_digitos_es_invalido(self):
        serializer = ReservaTurnoSerializer(
            data=self._datos(telefono='1' * 17)
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn('telefono', serializer.errors)

    def test_telefono_con_letras_es_invalido(self):
        serializer = ReservaTurnoSerializer(
            data=self._datos(telefono='55512AB')
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn('telefono', serializer.errors)

    def test_telefono_de_menos_de_siete_digitos_es_invalido(self):
        serializer = ReservaTurnoSerializer(data=self._datos(telefono='123456'))
        self.assertFalse(serializer.is_valid())
        self.assertIn('telefono', serializer.errors)

    def test_reserva_sin_servicio_sigue_siendo_valida(self):
        serializer = ReservaTurnoSerializer(data=self._datos(servicios=[]))
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data['servicios'], [])


class FinalizarTurnoPermisosTests(SimpleTestCase):
    def test_barbero_no_puede_finalizar(self):
        vista = TurnosViewSet()
        vista.action = 'finalizar'
        permisos = vista.get_permissions()

        self.assertEqual(len(permisos), 1)
        self.assertIsInstance(permisos[0], EsAdministradorOCajero)
