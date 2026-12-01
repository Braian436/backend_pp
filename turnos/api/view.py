from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from api.auth import empleado_de_usuario
from api.permissions import (
    EsAdministrador,
    EsAdministradorOCajero,
    EsBarberoOAdministrador,
)
from cajas.models import Cajas
from empleados.models import Empleados, RegistrosAsistencias
from servicios.models import EmpleadosServicios, Servicios, ServiciosTurnos
from turnos.models import Clientes, Turnos, TurnosExpress
from ventas.models import DetallesServicios, Ventas
from turnos.api.serializer import (
    ClientesSerializer,
    DisponibilidadQuerySerializer,
    ReservaTurnoSerializer,
    TurnosExpressSerializer,
    TurnosSerializer,
)
from turnos.api.horarios import (
    es_dia_habil,
    es_hora_habil,
    es_reservable,
    hora_limite,
    momento_del_slot,
)


ESTADOS_OCUPADOS = ('pendiente', 'en curso', 'finalizado')


def normalizar_telefono(valor):
    return ''.join(ch for ch in str(valor or '') if ch.isdigit())


def usuario_es_administrador(usuario):
    """True si la sesión pertenece a un administrador o superusuario."""
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return False
    if getattr(usuario, 'is_superuser', False):
        return True
    grupos = getattr(usuario, 'groups', None)
    if grupos is None:
        return False
    return grupos.filter(name='Administrador').exists()


def motivo_para_no_iniciar(empleado_id, requerir_presencia=True, ahora=None):
    """Devuelve el motivo por el que no se puede iniciar un turno, o None."""
    momento = ahora or timezone.localtime()
    if not es_dia_habil(momento.date()):
        return 'La barbería está cerrada los domingos.'
    if not es_hora_habil(momento.time()):
        return 'Solo se pueden iniciar turnos entre las 10:00 y las 22:00.'
    if requerir_presencia:
        presente = RegistrosAsistencias.objects.filter(
            id_empleado_id=empleado_id,
            fecha__date=momento.date(),
            estado='presente',
            hora_entrada__isnull=False,
            hora_salida__isnull=True,
        ).exists()
        if not presente:
            return (
                'El barbero no está presente. '
                'Registrá su entrada en Asistencias.'
            )
    return None


def obtener_cliente_por_telefono(telefono):
    tel = normalizar_telefono(telefono)
    if not tel:
        return None
    telefono_raw = str(telefono or '').strip()
    candidatos = []
    for cliente in Clientes.objects.all().order_by('-id_cliente'):
        if normalizar_telefono(cliente.telefono) != tel:
            continue
        exacto = str(cliente.telefono or '').strip() == telefono_raw
        candidatos.append((exacto, cliente))
    if not candidatos:
        return None
    for exacto, cliente in candidatos:
        if exacto:
            return cliente
    return candidatos[0][1]


# ClientesViewSet definido más abajo (CRUD admin + búsqueda por teléfono).


def api_error(code, detail, http_status):
    return Response(
        {'error': {'code': code, 'detail': detail}},
        status=http_status,
    )


class DisponibilidadTurnosAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        query = request.query_params.copy()
        query.setlist('horas', request.query_params.getlist('horas'))
        serializer = DisponibilidadQuerySerializer(data=query)
        if not serializer.is_valid():
            return api_error(
                'validation_error',
                serializer.errors,
                status.HTTP_400_BAD_REQUEST,
            )

        data = serializer.validated_data
        empleado = Empleados.objects.filter(pk=data['empleado']).first()
        if empleado is None:
            return api_error(
                'employee_not_found',
                'No existe el empleado solicitado.',
                status.HTTP_404_NOT_FOUND,
            )
        if (empleado.estado or 'activo') != 'activo':
            return api_error(
                'employee_unavailable',
                'El profesional no está disponible para recibir turnos.',
                status.HTTP_409_CONFLICT,
            )

        occupied = set(
            Turnos.objects.filter(
                id_empleado_id=data['empleado'],
                fecha__range=(data['desde'], data['hasta']),
                hora__in=data['horas'],
                estado__in=ESTADOS_OCUPADOS,
            ).values_list('fecha', 'hora')
        )

        slots = []
        limite = hora_limite()
        current_date = data['desde']
        while current_date <= data['hasta']:
            for hour in sorted(data['horas']):
                dia_habil = es_dia_habil(current_date)
                dentro_del_margen = dia_habil and (
                    momento_del_slot(current_date, hour) >= limite
                )
                is_available = (
                    (current_date, hour) not in occupied and dentro_del_margen
                )
                if not dia_habil:
                    motivo = 'dia_cerrado'
                elif not dentro_del_margen:
                    motivo = 'hora_no_disponible'
                elif not is_available:
                    motivo = 'ocupado'
                else:
                    motivo = None
                slots.append({
                    'fecha': current_date.isoformat(),
                    'hora': hour.strftime('%H:%M'),
                    'estado': 'disponible' if is_available else 'ocupado',
                    'disponible': is_available,
                    'motivo': motivo,
                })
            current_date += timedelta(days=1)

        return Response({
            'empleado': data['empleado'],
            'desde': data['desde'].isoformat(),
            'hasta': data['hasta'].isoformat(),
            'slots': slots,
        })


class ReservarTurnoAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ReservaTurnoSerializer(data=request.data)
        if not serializer.is_valid():
            return api_error(
                'validation_error',
                serializer.errors,
                status.HTTP_400_BAD_REQUEST,
            )

        data = serializer.validated_data
        if not es_dia_habil(data['fecha']):
            return api_error(
                'dia_no_habil',
                'Los domingos no se atiende. Elegí otro día.',
                status.HTTP_409_CONFLICT,
            )

        if not es_hora_habil(data['hora']):
            return api_error(
                'hora_no_disponible',
                'El horario debe estar entre las 10:00 y las 22:00.',
                status.HTTP_409_CONFLICT,
            )

        if not es_reservable(data['fecha'], data['hora']):
            return api_error(
                'hora_no_disponible',
                'El horario ya pasó o tiene menos de 5 minutos de '
                'anticipación. Elegí otro.',
                status.HTTP_409_CONFLICT,
            )

        ids_servicios = list(dict.fromkeys([*data.get('servicios', []), *([data['id_servicio']] if data.get('id_servicio') else [])]))
        try:
            with transaction.atomic():
                empleado = Empleados.objects.select_for_update().get(pk=data['empleado'])

                if (empleado.estado or 'activo') != 'activo':
                    return api_error(
                        'employee_unavailable',
                        'El profesional no está disponible para recibir turnos.',
                        status.HTTP_409_CONFLICT,
                    )

                occupied = Turnos.objects.filter(
                    id_empleado=empleado, fecha=data['fecha'], hora=data['hora'], estado__in=ESTADOS_OCUPADOS,
                ).exists()
                if occupied:
                    return api_error('slot_unavailable', 'El horario seleccionado ya está ocupado.', status.HTTP_409_CONFLICT)

                if ids_servicios:
                    servicios_activos = set(
                        Servicios.objects.filter(id_servicio__in=ids_servicios, estado=True)
                        .values_list('id_servicio', flat=True)
                    )
                    if len(servicios_activos) != len(ids_servicios):
                        return api_error('service_unavailable', 'El servicio seleccionado no está disponible.', status.HTTP_409_CONFLICT)

                    asignados = set(
                        EmpleadosServicios.objects.filter(id_empleado=empleado, id_servicio_id__in=ids_servicios)
                        .values_list('id_servicio_id', flat=True)
                    )
                    faltantes = [sid for sid in ids_servicios if sid not in asignados]
                    if faltantes:
                        return api_error('invalid_service', 'El profesional no realiza uno de los servicios seleccionados.', status.HTTP_400_BAD_REQUEST)

                cliente = obtener_cliente_por_telefono(data['telefono'])
                fecha_nacimiento = data.get('fecha_nacimiento')
                if cliente is None:
                    cliente = Clientes.objects.create(
                        telefono=data['telefono'],
                        nombre=data['nombre'],
                        apellido=data['apellido'],
                        fecha_nacimiento=fecha_nacimiento,
                    )
                elif fecha_nacimiento:
                    cliente.fecha_nacimiento = fecha_nacimiento
                    cliente.save(update_fields=['fecha_nacimiento'])
                turno = Turnos.objects.create(
                    id_empleado=empleado, id_cliente=cliente, fecha=data['fecha'], hora=data['hora'], estado='pendiente',
                )
                for sid in ids_servicios:
                    ServiciosTurnos.objects.create(id_turno=turno, id_servicio_id=sid)
        except Empleados.DoesNotExist:
            return api_error('employee_not_found', 'No existe el empleado solicitado.', status.HTTP_404_NOT_FOUND)

        return Response({
            'id_turno': turno.pk, 'empleado': empleado.pk, 'cliente': cliente.pk,
            'fecha': turno.fecha.isoformat(), 'hora': turno.hora.strftime('%H:%M'), 'estado': turno.estado,
            'servicios': ids_servicios,
        }, status=status.HTTP_201_CREATED)


ESTADOS_FINALIZADOS_CLIENTELA = {
    'finalizado', 'completado', 'realizado', 'atendido',
    'asistio', 'done', 'finished', 'completed',
}


def _estado_finalizado(valor):
    return str(valor or '').strip().casefold() in ESTADOS_FINALIZADOS_CLIENTELA


def _nombre_cliente(turno):
    cliente = turno.id_cliente
    if cliente is None:
        return 'Cliente'
    return f'{cliente.nombre} {cliente.apellido}'.strip() or 'Cliente'


class ClientelaAPIView(APIView):
    permission_classes = [EsBarberoOAdministrador]

    def get(self, request):
        usuario = request.user
        empleado_id = request.query_params.get('empleado')

        if usuario is not None and usuario.groups.filter(name='Barbero').exists():
            empleado = empleado_de_usuario(usuario)
        elif empleado_id:
            empleado = Empleados.objects.filter(pk=empleado_id).first()
        else:
            empleado = empleado_de_usuario(usuario)

        if empleado is None:
            return Response([])

        filas = []

        turnos = (
            Turnos.objects.filter(id_empleado=empleado)
            .select_related('id_cliente')
            .prefetch_related('servicios_turnos__id_servicio')
        )
        for turno in turnos:
            if not _estado_finalizado(turno.estado):
                continue
            servicios = [
                item.id_servicio.nombre
                for item in turno.servicios_turnos.all()
                if item.id_servicio_id
            ]
            filas.append({
                'id': f'turno-{turno.pk}',
                'origen': 'turno',
                'fecha': turno.fecha.isoformat(),
                'hora': turno.hora.strftime('%H:%M'),
                'cliente': _nombre_cliente(turno),
                'servicio': ', '.join(servicios) or 'Servicio',
            })

        express = (
            TurnosExpress.objects.filter(id_empleado=empleado)
            .select_related('id_cliente', 'id_servicio')
        )
        for turno in express:
            if not _estado_finalizado(turno.estado):
                continue
            filas.append({
                'id': f'express-{turno.pk}',
                'origen': 'express',
                'fecha': turno.fecha.date().isoformat(),
                'hora': turno.hora.strftime('%H:%M'),
                'cliente': _nombre_cliente(turno),
                'servicio': turno.id_servicio.nombre if turno.id_servicio_id else 'Servicio',
            })

        filas.sort(key=lambda fila: (fila['fecha'], fila['hora']), reverse=True)
        return Response(filas)


class TurnosExpressViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = TurnosExpressSerializer
    permission_classes = [EsBarberoOAdministrador]
    pagination_class = None

    def get_queryset(self):
        usuario = self.request.user
        queryset = TurnosExpress.objects.select_related(
            'id_cliente', 'id_empleado', 'id_servicio',
        )

        if usuario is not None and usuario.groups.filter(name='Barbero').exists():
            empleado = empleado_de_usuario(usuario)
            if empleado is None:
                return queryset.none()
            queryset = queryset.filter(id_empleado=empleado)

        params = self.request.query_params
        empleado = params.get('empleado')
        if empleado:
            queryset = queryset.filter(id_empleado_id=empleado)
        if params.get('fecha'):
            queryset = queryset.filter(fecha__date=params['fecha'])

        return queryset.order_by('fecha', 'hora')

    @action(detail=True, methods=['post'])
    def iniciar(self, request, pk=None):
        with transaction.atomic():
            turno = self.get_object()
            if str(turno.estado or '').strip().casefold() != 'pendiente':
                return Response(
                    {'detail': 'Solo se pueden iniciar turnos pendientes.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            motivo = motivo_para_no_iniciar(
                turno.id_empleado_id,
                requerir_presencia=not usuario_es_administrador(request.user),
            )
            if motivo:
                return Response(
                    {'detail': motivo},
                    status=status.HTTP_409_CONFLICT,
                )
            turno.estado = 'en curso'
            turno.save(update_fields=['estado'])
        return Response(self.get_serializer(turno).data)


class ClientesViewSet(viewsets.ModelViewSet):
    queryset = Clientes.objects.all().order_by('nombre', 'apellido')
    serializer_class = ClientesSerializer
    pagination_class = None

    def get_permissions(self):
        if self.action in ('list', 'retrieve') and self.request.query_params.get('telefono'):
            return [AllowAny()]
        if self.action in ('list', 'retrieve'):
            return [EsAdministradorOCajero()]
        return [EsAdministrador()]

    def get_queryset(self):
        qs = Clientes.objects.all().order_by('nombre', 'apellido')
        telefono = self.request.query_params.get('telefono')
        if telefono:
            cliente = obtener_cliente_por_telefono(telefono)
            return qs.filter(pk=cliente.pk) if cliente else qs.none()
        return qs

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except IntegrityError as exc:
            raise ValidationError('No se puede eliminar el cliente porque tiene turnos o ventas asociadas.') from exc


class TurnosViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = TurnosSerializer
    permission_classes = [EsBarberoOAdministrador]
    pagination_class = None

    def get_permissions(self):
        # El barbero inicia el turno, pero no lo finaliza: eso lo hace
        # el cajero al cobrar el ticket (o el administrador).
        if self.action == 'finalizar':
            return [EsAdministradorOCajero()]
        return super().get_permissions()

    def get_queryset(self):
        usuario = self.request.user
        queryset = (
            Turnos.objects.select_related('id_cliente', 'id_empleado')
            .prefetch_related('servicios_turnos__id_servicio')
        )

        if usuario is not None and usuario.groups.filter(name='Barbero').exists():
            empleado = empleado_de_usuario(usuario)
            if empleado is None:
                return queryset.none()
            queryset = queryset.filter(id_empleado=empleado)

        params = self.request.query_params
        empleado = params.get('empleado')
        if empleado:
            queryset = queryset.filter(id_empleado_id=empleado)
        if params.get('fecha'):
            queryset = queryset.filter(fecha=params['fecha'])
        if params.get('desde'):
            queryset = queryset.filter(fecha__gte=params['desde'])
        if params.get('hasta'):
            queryset = queryset.filter(fecha__lte=params['hasta'])
        if params.get('estado'):
            queryset = queryset.filter(estado__iexact=params['estado'])

        return queryset.order_by('fecha', 'hora')

    @action(detail=True, methods=['post'])
    def iniciar(self, request, pk=None):
        with transaction.atomic():
            turno = Turnos.objects.select_for_update().select_related('id_cliente', 'id_empleado').prefetch_related('servicios_turnos__id_servicio').get(pk=self.get_object().pk)
            if turno.estado.strip().casefold() != 'pendiente':
                return Response({'detail': 'Solo se pueden iniciar turnos pendientes.'}, status=status.HTTP_400_BAD_REQUEST)
            motivo = motivo_para_no_iniciar(
                turno.id_empleado_id,
                requerir_presencia=not usuario_es_administrador(request.user),
            )
            if motivo:
                return Response(
                    {'detail': motivo},
                    status=status.HTTP_409_CONFLICT,
                )
            if not Cajas.objects.filter(fecha_cierre__isnull=True).exists():
                return Response({'detail': 'No hay una caja abierta para generar el ticket.'}, status=status.HTTP_409_CONFLICT)

            venta = Ventas.objects.select_for_update().filter(id_turno=turno, anulada=False).order_by('-id_venta').first()
            if venta is None:
                venta = Ventas.objects.create(
                    id_cliente=turno.id_cliente, id_turno=turno, estado=False, anulada=False,
                    fecha_venta=timezone.now(), fecha_cierre=timezone.now(), subtotal=0, descuento=0,
                )
            if not venta.estado and not venta.anulada:
                existentes = set(DetallesServicios.objects.filter(id_venta=venta).values_list('id_servicio_id', flat=True))
                total = venta.subtotal or 0
                for st in turno.servicios_turnos.all():
                    if st.id_servicio_id and st.id_servicio_id not in existentes:
                        servicio = st.id_servicio
                        if not servicio or not getattr(servicio, 'estado', True):
                            raise ValidationError({'servicios': f'El servicio "{getattr(servicio, "nombre", st.id_servicio_id)}" está inactivo.'})
                        precio = servicio.precio or 0
                        DetallesServicios.objects.create(
                            id_venta=venta, id_servicio_id=st.id_servicio_id, precio_unitario=precio, cantidad=1, importe=precio,
                        )
                        total += precio
                if total != (venta.subtotal or 0):
                    venta.subtotal = total
                    venta.save(update_fields=['subtotal'])

            turno.estado = 'en curso'
            turno.save(update_fields=['estado'])
        data = self.get_serializer(turno).data
        data['id_venta'] = venta.id_venta
        return Response(data)

    @action(detail=True, methods=['post'])
    def finalizar(self, request, pk=None):
        turno = self.get_object()
        if turno.estado.strip().casefold() != 'en curso':
            return Response({'detail': 'Solo se pueden finalizar turnos en curso.'}, status=status.HTTP_400_BAD_REQUEST)
        turno.estado = 'finalizado'
        turno.save(update_fields=['estado'])
        return Response(self.get_serializer(turno).data)
