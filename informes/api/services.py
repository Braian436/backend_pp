from datetime import datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework.exceptions import ValidationError

from cajas.models import MovimientosCajas
from compras.models import DetallesCompras
from empleados.models import LiquidacionesSemanales, RegistrosAsistencias
from ventas.models import DetallesProductos, Ventas

TIPOS_INFORME = {
    'ventas': 'Ventas',
    'caja': 'Movimientos de caja',
    'inventario': 'Movimientos de inventario',
    'asistencia': 'Asistencia',
    'liquidaciones': 'Liquidaciones',
}

TIPOS_CON_METODO = ('ventas', 'caja')
METODOS_PAGO = (
    ('todos', 'Todos'),
    ('efectivo', 'Efectivo'),
    ('transferencia', 'Transferencia'),
)
MAX_DIAS = 366

COLUMNAS = {
    'ventas': (
        {'key': 'fecha', 'label': 'Fecha'},
        {'key': 'ticket', 'label': 'Ticket'},
        {'key': 'cliente', 'label': 'Cliente'},
        {'key': 'barbero', 'label': 'Barbero'},
        {'key': 'detalle', 'label': 'Detalle'},
        {'key': 'subtotal', 'label': 'Subtotal'},
        {'key': 'descuento', 'label': 'Descuento'},
        {'key': 'total', 'label': 'Total'},
        {'key': 'metodo', 'label': 'Método'},
        {'key': 'estado', 'label': 'Estado'},
    ),
    'caja': (
        {'key': 'fecha', 'label': 'Fecha'},
        {'key': 'caja', 'label': 'Caja'},
        {'key': 'cajero', 'label': 'Cajero'},
        {'key': 'tipo', 'label': 'Tipo'},
        {'key': 'concepto', 'label': 'Concepto'},
        {'key': 'metodo', 'label': 'Método'},
        {'key': 'monto', 'label': 'Monto'},
        {'key': 'referencia', 'label': 'Referencia'},
    ),
    'inventario': (
        {'key': 'fecha', 'label': 'Fecha'},
        {'key': 'tipo', 'label': 'Tipo'},
        {'key': 'producto', 'label': 'Producto'},
        {'key': 'cantidad', 'label': 'Cantidad'},
        {'key': 'unitario', 'label': 'Unitario'},
        {'key': 'importe', 'label': 'Importe'},
        {'key': 'referencia', 'label': 'Referencia'},
    ),
    'asistencia': (
        {'key': 'fecha', 'label': 'Fecha'},
        {'key': 'empleado', 'label': 'Empleado'},
        {'key': 'rol', 'label': 'Rol'},
        {'key': 'entrada', 'label': 'Entrada'},
        {'key': 'salida', 'label': 'Salida'},
        {'key': 'estado', 'label': 'Estado'},
        {'key': 'observacion', 'label': 'Observación'},
        {'key': 'horas', 'label': 'Horas'},
    ),
    'liquidaciones': (
        {'key': 'empleado', 'label': 'Empleado'},
        {'key': 'periodo', 'label': 'Período'},
        {'key': 'comision', 'label': 'Comisión'},
        {'key': 'total', 'label': 'Total a pagar'},
        {'key': 'estado', 'label': 'Estado'},
        {'key': 'generada', 'label': 'Generada'},
    ),
}

ETIQUETAS_METODO = dict(METODOS_PAGO)
ETIQUETAS_MOVIMIENTO = {
    'apertura': 'Apertura',
    'cobro': 'Cobro',
    'ingreso': 'Ingreso',
    'egreso': 'Egreso',
    'anulacion': 'Anulación',
    'propina': 'Propina',
}
ETIQUETAS_ASISTENCIA = {
    'presente': 'Presente',
    'ausente': 'Ausente',
    'justificado': 'Justificado',
}


def _moneda(valor):
    numero = Decimal(str(valor or 0))
    texto = f'{numero:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f'${texto}'


def _fecha(valor):
    if not valor:
        return '—'
    return timezone.localtime(valor).strftime('%d/%m/%Y')


def _fecha_hora(valor):
    if not valor:
        return '—'
    return timezone.localtime(valor).strftime('%d/%m/%Y %H:%M')


def _hora(valor):
    return valor.strftime('%H:%M') if valor else '—'


def _texto(valor, vacio='—'):
    texto = str(valor or '').strip()
    return texto or vacio


def _nombre(objeto):
    if objeto is None:
        return '—'
    return f'{objeto.nombre} {objeto.apellido}'.strip() or '—'


def _rol_empleado(empleado):
    usuario = getattr(empleado, 'id_user', None)
    if usuario is None:
        return ''
    grupo = usuario.groups.first()
    return grupo.name if grupo else ''


def _etiqueta_metodo(valor):
    return ETIQUETAS_METODO.get(str(valor or '').lower(), 'No registrado')


def _etiqueta_asistencia(valor):
    texto = str(valor or '').lower()
    return ETIQUETAS_ASISTENCIA.get(texto, texto.capitalize() or '—')


def _rango(desde, hasta):
    desde_fecha = parse_date(str(desde or ''))
    hasta_fecha = parse_date(str(hasta or ''))
    if desde_fecha is None:
        raise ValidationError({'desde': 'Ingresá una fecha inicial válida.'})
    if hasta_fecha is None:
        raise ValidationError({'hasta': 'Ingresá una fecha final válida.'})
    if hasta_fecha < desde_fecha:
        raise ValidationError({
            'hasta': 'La fecha final no puede ser anterior a la inicial.'
        })
    if (hasta_fecha - desde_fecha).days > MAX_DIAS:
        raise ValidationError({
            'hasta': f'El rango no puede superar {MAX_DIAS} días.'
        })

    inicio = timezone.make_aware(datetime.combine(desde_fecha, time.min))
    fin = timezone.make_aware(
        datetime.combine(hasta_fecha, time(23, 59, 59, 999999))
    )
    return desde_fecha, hasta_fecha, inicio, fin


def _informe_ventas(inicio, fin, metodo_pago):
    ventas = (
        Ventas.objects.filter(
            fecha_venta__gte=inicio,
            fecha_venta__lte=fin,
            estado=True,
        )
        .select_related(
            'id_cliente',
            'id_turno__id_empleado',
            'id_express__id_empleado',
        )
        .prefetch_related(
            'detallesservicios_set__id_servicio',
            'detallesproductos_set__id_producto',
        )
        .order_by('fecha_venta', 'id_venta')
    )
    if metodo_pago != 'todos':
        ventas = ventas.filter(metodo_pago=metodo_pago)

    filas = []
    total_cobrado = Decimal('0')
    total_anulado = Decimal('0')
    total_efectivo = Decimal('0')
    total_transferencia = Decimal('0')
    anuladas = 0

    for venta in ventas:
        servicios = [
            detalle.id_servicio.nombre
            for detalle in venta.detallesservicios_set.all()
            if detalle.id_servicio_id
        ]
        productos = [
            f'{detalle.id_producto.nombre} x{detalle.cantidad}'
            for detalle in venta.detallesproductos_set.all()
            if detalle.id_producto_id
        ]
        detalle = ' | '.join(
            parte for parte in (', '.join(servicios), ', '.join(productos))
            if parte
        ) or 'Sin detalle'

        empleado = None
        if venta.id_turno_id and venta.id_turno:
            empleado = venta.id_turno.id_empleado
        elif venta.id_express_id and venta.id_express:
            empleado = venta.id_express.id_empleado

        total = (
            Decimal(str(venta.subtotal or 0))
            - Decimal(str(venta.descuento or 0))
        )
        if venta.anulada:
            total_anulado += total
            anuladas += 1
        else:
            total_cobrado += total
            if venta.metodo_pago == 'efectivo':
                total_efectivo += total
            elif venta.metodo_pago == 'transferencia':
                total_transferencia += total

        filas.append({
            'fecha': _fecha_hora(venta.fecha_venta),
            'ticket': f'#{venta.pk}',
            'cliente': _nombre(venta.id_cliente),
            'barbero': _nombre(empleado),
            'detalle': detalle,
            'subtotal': _moneda(venta.subtotal),
            'descuento': _moneda(venta.descuento),
            'total': _moneda(total),
            'metodo': _etiqueta_metodo(venta.metodo_pago),
            'estado': 'Anulada' if venta.anulada else 'Cobrada',
        })

    resumen = [
        {'label': 'Tickets', 'value': str(len(filas))},
        {'label': 'Total cobrado', 'value': _moneda(total_cobrado)},
        {'label': 'Efectivo', 'value': _moneda(total_efectivo)},
        {'label': 'Transferencia', 'value': _moneda(total_transferencia)},
        {'label': 'Anuladas', 'value': f'{anuladas} ({_moneda(total_anulado)})'},
    ]
    return filas, resumen


def _informe_caja(inicio, fin, metodo_pago):
    movimientos = (
        MovimientosCajas.objects.filter(fecha__gte=inicio, fecha__lte=fin)
        .select_related('id_caja__id_empleado', 'id_venta', 'id_compra')
        .order_by('fecha', 'id_movimiento_caja')
    )
    if metodo_pago != 'todos':
        movimientos = movimientos.filter(metodo_pago=metodo_pago)

    filas = []
    cobros = Decimal('0')
    ingresos = Decimal('0')
    egresos = Decimal('0')
    anulaciones = Decimal('0')

    for movimiento in movimientos:
        tipo = str(movimiento.tipo_movimiento or '').lower()
        monto = Decimal(str(movimiento.total or 0))
        if tipo == 'cobro':
            cobros += monto
        elif tipo == 'ingreso':
            ingresos += monto
        elif tipo == 'egreso':
            egresos += monto
        elif tipo == 'anulacion':
            anulaciones += monto

        if movimiento.id_venta_id:
            referencia = f'Venta #{movimiento.id_venta_id}'
        elif movimiento.id_compra_id:
            referencia = f'Compra #{movimiento.id_compra_id}'
        elif movimiento.id_express_id:
            referencia = f'Express #{movimiento.id_express_id}'
        else:
            referencia = '—'

        caja = movimiento.id_caja
        filas.append({
            'fecha': _fecha_hora(movimiento.fecha),
            'caja': f'#{caja.pk}' if caja else '—',
            'cajero': _nombre(caja.id_empleado) if caja else '—',
            'tipo': ETIQUETAS_MOVIMIENTO.get(
                tipo, tipo.capitalize() or '—'
            ),
            'concepto': _texto(movimiento.concepto),
            'metodo': _etiqueta_metodo(movimiento.metodo_pago),
            'monto': _moneda(monto),
            'referencia': referencia,
        })

    neto = cobros + ingresos - egresos - anulaciones
    resumen = [
        {'label': 'Movimientos', 'value': str(len(filas))},
        {'label': 'Cobros', 'value': _moneda(cobros)},
        {'label': 'Ingresos', 'value': _moneda(ingresos)},
        {'label': 'Egresos', 'value': _moneda(egresos)},
        {'label': 'Anulaciones', 'value': _moneda(anulaciones)},
        {'label': 'Neto', 'value': _moneda(neto)},
    ]
    return filas, resumen


def _informe_inventario(inicio, fin, tipo_movimiento):
    movimientos = []

    entradas = (
        DetallesCompras.objects.filter(
            id_compra__fecha__gte=inicio,
            id_compra__fecha__lte=fin,
        )
        .select_related('id_compra', 'id_producto')
        .order_by('id_compra__fecha', 'id_detalle_compra')
    )
    for detalle in entradas:
        movimientos.append({
            'fecha_dt': detalle.id_compra.fecha,
            'fecha': _fecha_hora(detalle.id_compra.fecha),
            'tipo_key': 'entrada',
            'tipo': 'Entrada',
            'producto': detalle.id_producto.nombre,
            'cantidad': detalle.cantidad,
            'unitario': _moneda(detalle.precio_unitario),
            'importe': _moneda(detalle.importe),
            'referencia': f'Compra #{detalle.id_compra_id}',
        })

    salidas = (
        DetallesProductos.objects.filter(
            id_venta__fecha_venta__gte=inicio,
            id_venta__fecha_venta__lte=fin,
            id_venta__estado=True,
        )
        .select_related('id_venta', 'id_producto')
        .order_by('id_venta__fecha_venta', 'id_detalle_producto')
    )
    for detalle in salidas:
        es_anulada = detalle.id_venta.anulada
        movimientos.append({
            'fecha_dt': detalle.id_venta.fecha_venta,
            'fecha': _fecha_hora(detalle.id_venta.fecha_venta),
            'tipo_key': 'reingreso' if es_anulada else 'salida',
            'tipo': 'Reingreso' if es_anulada else 'Salida',
            'producto': detalle.id_producto.nombre,
            'cantidad': detalle.cantidad,
            'unitario': _moneda(detalle.precio_unitario),
            'importe': _moneda(detalle.importe),
            'referencia': f'Venta #{detalle.id_venta_id}',
        })

    if tipo_movimiento != 'todos':
        movimientos = [
            movimiento for movimiento in movimientos
            if movimiento['tipo_key'] == tipo_movimiento
        ]

    movimientos.sort(key=lambda fila: (
        fila['fecha_dt'], fila['tipo_key'], fila['producto']
    ))
    for movimiento in movimientos:
        movimiento.pop('fecha_dt', None)
        movimiento.pop('tipo_key', None)

    unidades_entrada = sum(
        movimiento['cantidad'] for movimiento in movimientos
        if movimiento['tipo'] == 'Entrada'
    )
    unidades_salida = sum(
        movimiento['cantidad'] for movimiento in movimientos
        if movimiento['tipo'] == 'Salida'
    )
    unidades_reingreso = sum(
        movimiento['cantidad'] for movimiento in movimientos
        if movimiento['tipo'] == 'Reingreso'
    )
    resumen = [
        {'label': 'Movimientos', 'value': str(len(movimientos))},
        {'label': 'Unidades ingresadas', 'value': str(unidades_entrada)},
        {'label': 'Unidades egresadas', 'value': str(unidades_salida)},
        {'label': 'Reingresos', 'value': str(unidades_reingreso)},
        {
            'label': 'Saldo neto',
            'value': str(
                unidades_entrada - unidades_salida + unidades_reingreso
            ),
        },
    ]
    return movimientos, resumen


def _horas_asistencia(entrada, salida):
    if not entrada or not salida:
        return '—', Decimal('0')
    inicio = datetime.combine(datetime.now().date(), entrada)
    fin = datetime.combine(datetime.now().date(), salida)
    if fin < inicio:
        fin += timedelta(days=1)
    delta = fin - inicio
    horas = Decimal(str(delta.total_seconds() / 3600))
    return f'{horas:.2f}', horas


def _informe_asistencia(inicio, fin):
    registros = (
        RegistrosAsistencias.objects.filter(
            fecha__gte=inicio, fecha__lte=fin
        )
        .select_related('id_empleado__id_user')
        .prefetch_related('id_empleado__id_user__groups')
        .order_by('fecha', 'id_empleado__apellido', 'id_empleado__nombre')
    )

    filas = []
    presentes = ausentes = justificados = 0
    total_horas = Decimal('0')

    for registro in registros:
        estado = str(registro.estado or '').lower()
        if estado == 'presente':
            presentes += 1
        elif estado == 'ausente':
            ausentes += 1
        elif estado == 'justificado':
            justificados += 1

        horas_texto, horas = _horas_asistencia(
            registro.hora_entrada, registro.hora_salida
        )
        total_horas += horas
        filas.append({
            'fecha': _fecha(registro.fecha),
            'empleado': _nombre(registro.id_empleado),
            'rol': _rol_empleado(registro.id_empleado),
            'entrada': _hora(registro.hora_entrada),
            'salida': _hora(registro.hora_salida),
            'estado': _etiqueta_asistencia(registro.estado),
            'observacion': _texto(registro.observacion),
            'horas': horas_texto,
        })

    resumen = [
        {'label': 'Registros', 'value': str(len(filas))},
        {'label': 'Presentes', 'value': str(presentes)},
        {'label': 'Ausentes', 'value': str(ausentes)},
        {'label': 'Justificados', 'value': str(justificados)},
        {'label': 'Horas totales', 'value': f'{total_horas:.2f}'},
    ]
    return filas, resumen


def _informe_liquidaciones(inicio, fin):
    liquidaciones = (
        LiquidacionesSemanales.objects.filter(
            fecha_inicio__lte=fin,
            fecha_fin__gte=inicio,
        )
        .select_related('id_empleado')
        .order_by('fecha_inicio', 'id_empleado__apellido')
    )

    filas = []
    total_comisiones = Decimal('0')
    total_pagado = Decimal('0')
    total_pendiente = Decimal('0')

    for liquidacion in liquidaciones:
        comision = Decimal(str(liquidacion.total_comision or 0))
        total = Decimal(str(liquidacion.total_a_pagar or 0))
        total_comisiones += comision
        if liquidacion.estado:
            total_pagado += total
        else:
            total_pendiente += total

        filas.append({
            'empleado': _nombre(liquidacion.id_empleado),
            'periodo': (
                f'{_fecha(liquidacion.fecha_inicio)} al '
                f'{_fecha(liquidacion.fecha_fin)}'
            ),
            'comision': _moneda(comision),
            'total': _moneda(total),
            'estado': 'Pagada' if liquidacion.estado else 'Pendiente',
            'generada': _fecha(liquidacion.fecha_generacion),
        })

    resumen = [
        {'label': 'Liquidaciones', 'value': str(len(filas))},
        {'label': 'Comisiones', 'value': _moneda(total_comisiones)},
        {'label': 'Pagado', 'value': _moneda(total_pagado)},
        {'label': 'Pendiente', 'value': _moneda(total_pendiente)},
    ]
    return filas, resumen


def construir_informe(tipo, desde, hasta, metodo_pago='todos'):
    tipo = str(tipo or 'ventas').strip().lower()
    if tipo not in TIPOS_INFORME:
        raise ValidationError({
            'tipo': 'El tipo de informe no es válido.'
        })

    metodo_pago = str(metodo_pago or 'todos').strip().lower()
    if tipo in TIPOS_CON_METODO:
        if metodo_pago not in dict(METODOS_PAGO):
            raise ValidationError({
                'metodo_pago': 'El método de pago no es válido.'
            })
    else:
        metodo_pago = 'todos'

    desde_fecha, hasta_fecha, inicio, fin = _rango(desde, hasta)

    if tipo == 'ventas':
        filas, resumen = _informe_ventas(inicio, fin, metodo_pago)
    elif tipo == 'caja':
        filas, resumen = _informe_caja(inicio, fin, metodo_pago)
    elif tipo == 'inventario':
        filas, resumen = _informe_inventario(
            inicio, fin, metodo_pago
        )
    elif tipo == 'asistencia':
        filas, resumen = _informe_asistencia(inicio, fin)
    else:
        filas, resumen = _informe_liquidaciones(inicio, fin)

    metodos = []
    if tipo in TIPOS_CON_METODO:
        metodos = [
            {'value': valor, 'label': etiqueta}
            for valor, etiqueta in METODOS_PAGO
        ]

    return {
        'tipo': tipo,
        'titulo': TIPOS_INFORME[tipo],
        'desde': desde_fecha.isoformat(),
        'hasta': hasta_fecha.isoformat(),
        'metodo_pago': metodo_pago,
        'metodos_pago': metodos,
        'generado_en': timezone.localtime().strftime('%d/%m/%Y %H:%M'),
        'columnas': COLUMNAS[tipo],
        'filas': filas,
        'resumen': resumen,
        'total_filas': len(filas),
    }
