"""Genera un historial operativo coherente para la barbería."""

import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date

from cajas.models import Cajas, MovimientosCajas
from compras.models import Compras, DetallesCompras
from empleados.models import Empleados, LiquidacionesSemanales, RegistrosAsistencias
from productos.models import Categorias, Descuentos, Marcas, Productos
from servicios.models import EmpleadosServicios, Servicios, ServiciosTurnos
from turnos.models import Clientes, Turnos, TurnosExpress
from ventas.models import DetallesProductos, DetallesServicios, Ventas

BARBEROS_IDS = (4, 13, 14, 15, 16, 17, 18, 19, 20)
SALDO_INICIAL = Decimal('15000.00')
TURNOS_POR_DIA = 13

CLIENTES_NUEVOS = (
    ('Santiago', 'Gómez', '3876000001'),
    ('Martina', 'Ríos', '3876000002'),
    ('Facundo', 'Ledesma', '3876000003'),
    ('Camila', 'Paz', '3876000004'),
    ('Tomás', 'Quiroga', '3876000005'),
    ('Julieta', 'Medina', '3876000006'),
    ('Agustín', 'Castro', '3876000007'),
    ('Valentina', 'Rojas', '3876000008'),
    ('Nicolás', 'Molina', '3876000009'),
    ('Sofía', 'Herrera', '3876000010'),
    ('Mateo', 'Silva', '3876000011'),
    ('Emma', 'Benítez', '3876000012'),
    ('Lucas', 'Aguirre', '3876000013'),
    ('Mía', 'Sosa', '3876000014'),
    ('Benjamín', 'Cáceres', '3876000015'),
    ('Delfina', 'Vera', '3876000016'),
    ('Joaquín', 'Cabrera', '3876000017'),
    ('Catalina', 'Luna', '3876000018'),
    ('Thiago', 'Coronel', '3876000019'),
    ('Antonella', 'Figueroa', '3876000020'),
    ('Bautista', 'Navarro', '3876000021'),
    ('Guadalupe', 'Domínguez', '3876000022'),
    ('Franco', 'Ibarra', '3876000023'),
    ('Renata', 'Acosta', '3876000024'),
    ('Lautaro', 'Peralta', '3876000025'),
    ('Victoria', 'Ferreyra', '3876000026'),
    ('Máximo', 'Ortiz', '3876000027'),
    ('Josefina', 'Salas', '3876000028'),
    ('Ignacio', 'Godoy', '3876000029'),
    ('Emilia', 'Zamora', '3876000030'),
)


def aware(fecha, hora):
    return timezone.make_aware(datetime.combine(fecha, hora))


def calcular_esperado(caja):
    saldo = caja.saldo_inicial or Decimal('0')
    for movimiento in MovimientosCajas.objects.filter(id_caja=caja):
        tipo = (movimiento.tipo_movimiento or '').lower()
        metodo = (movimiento.metodo_pago or 'efectivo').lower()
        if tipo in ('ingreso', 'cobro', 'propina') and metodo == 'efectivo':
            saldo += movimiento.total
        elif tipo == 'anulacion' and metodo == 'efectivo':
            saldo -= movimiento.total
        elif tipo == 'egreso' and metodo == 'efectivo':
            saldo -= movimiento.total
    return saldo


def factor_descuento(producto, cantidad):
    descuento = getattr(producto, 'id_descuento', None)
    if not descuento:
        return Decimal('1')

    valor = Decimal(str(descuento.cantidad or 0))
    if valor <= 0:
        return Decimal('1')

    porcentaje = valor / Decimal('100') if valor > 1 else valor
    porcentaje = min(porcentaje, Decimal('1'))
    nombre = str(descuento.nombre or '').replace(' ', '').lower()
    if '2x1' in nombre:
        if cantidad % 2 != 0:
            return Decimal('1')
        return Decimal('1') - porcentaje
    return Decimal('1') - porcentaje


def redondear_cobro(total):
    entero = int(total)
    resto = entero % 1000
    if resto == 0:
        return Decimal(entero)
    return Decimal(entero + (1000 - resto))


class Command(BaseCommand):
    help = (
        'Reemplaza el historial operativo y genera cajas, turnos, tickets '
        'y liquidaciones coherentes para el rango indicado.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--desde', default='2026-11-09')
        parser.add_argument('--hasta', default='2026-11-30')
        parser.add_argument(
            '--reemplazar',
            action='store_true',
            help='Borra el historial operativo antes de generar los datos.',
        )
        parser.add_argument(
            '--sin-hoy',
            action='store_true',
            help='No crea la caja abierta con turnos pendientes de hoy.',
        )
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--seed', type=int, default=20261109)

    def handle(self, *args, **options):
        desde = parse_date(options['desde'])
        hasta = parse_date(options['hasta'])
        if not desde or not hasta or hasta < desde:
            raise CommandError('El rango de fechas no es válido.')
        if not options['reemplazar']:
            raise CommandError(
                'Para evitar duplicados usá --reemplazar. '
                'Esto borra el historial operativo existente.'
            )
        if options['dry_run']:
            self.stdout.write(
                f'Se generarían datos desde {desde} hasta {hasta}. '
                'No se escribió nada por --dry-run.'
            )
            return

        self.rng = random.Random(options['seed'])
        with transaction.atomic():
            self._borrar_historial()
            barberos, cajero, servicios, asignaciones = self._contexto()
            clientes = self._clientes()
            productos = self._productos()
            stock = {producto.pk: producto.stock_actual for producto in productos}
            compras_por_fecha = self._planificar_compras(
                productos, desde, hasta
            )
            ventas_generadas = []
            cajas_por_fecha = {}

            fecha = desde
            while fecha <= hasta:
                if fecha.weekday() != 6:
                    self._generar_dia(
                        fecha=fecha,
                        barberos=barberos,
                        cajero=cajero,
                        servicios=servicios,
                        asignaciones=asignaciones,
                        clientes=clientes,
                        productos=productos,
                        stock=stock,
                        compras_por_fecha=compras_por_fecha,
                        ventas_generadas=ventas_generadas,
                        cajas_por_fecha=cajas_por_fecha,
                    )
                fecha += timedelta(days=1)

            self._anular_dos_ventas(ventas_generadas, stock)
            self._liquidaciones(barberos, desde, hasta)
            if not options['sin_hoy']:
                self._actividad_de_hoy(
                    barberos=barberos,
                    cajero=cajero,
                    servicios=servicios,
                    asignaciones=asignaciones,
                    clientes=clientes,
                )

            for producto in Productos.objects.filter(pk__in=stock):
                Productos.objects.filter(pk=producto.pk).update(
                    stock_actual=max(int(stock[producto.pk]), 0)
                )

        self.stdout.write(self.style.SUCCESS(self._resumen()))

    def _borrar_historial(self):
        MovimientosCajas.objects.all().delete()
        DetallesProductos.objects.all().delete()
        DetallesServicios.objects.all().delete()
        Ventas.objects.all().delete()
        ServiciosTurnos.objects.all().delete()
        TurnosExpress.objects.all().delete()
        Turnos.objects.all().delete()
        RegistrosAsistencias.objects.all().delete()
        LiquidacionesSemanales.objects.all().delete()
        Cajas.objects.all().delete()
        DetallesCompras.objects.all().delete()
        Compras.objects.all().delete()

    def _contexto(self):
        barberos = list(
            Empleados.objects.filter(
                pk__in=BARBEROS_IDS, estado='activo'
            ).order_by('pk')
        )
        if len(barberos) < 4:
            raise CommandError('No están los barberos esperados en la base.')

        cajero = (
            Empleados.objects.filter(
                id_user__groups__name__iexact='Cajero',
                estado='activo',
            )
            .order_by('pk')
            .first()
        )
        if cajero is None:
            raise CommandError('No hay un empleado con rol Cajero activo.')

        servicios = {
            servicio.pk: servicio
            for servicio in Servicios.objects.filter(estado=True)
        }
        if not servicios:
            raise CommandError('No hay servicios activos.')

        asignaciones = {}
        for asignacion in EmpleadosServicios.objects.filter(
            id_empleado__in=barberos
        ):
            asignaciones.setdefault(asignacion.id_empleado_id, set()).add(
                asignacion.id_servicio_id
            )
        for barbero in barberos:
            disponibles = asignaciones.get(barbero.pk, set()) & set(servicios)
            if not disponibles:
                disponibles = {min(servicios)}
            asignaciones[barbero.pk] = disponibles

        return barberos, cajero, servicios, asignaciones

    def _clientes(self):
        for nombre, apellido, telefono in CLIENTES_NUEVOS:
            Clientes.objects.get_or_create(
                telefono=telefono,
                defaults={'nombre': nombre, 'apellido': apellido},
            )
        return list(Clientes.objects.all().order_by('id_cliente'))

    def _productos(self):
        marca_barber, _ = Marcas.objects.get_or_create(
            nombre='Barber Pro', defaults={'estado': True},
        )
        marca_klin, _ = Marcas.objects.get_or_create(
            nombre='Klin', defaults={'estado': True},
        )
        categoria_accesorios, _ = Categorias.objects.get_or_create(
            nombre='Accesorios', defaults={'estado': True},
        )
        categoria_cuidado, _ = Categorias.objects.get_or_create(
            nombre='Cuidado', defaults={'estado': True},
        )
        categoria_capilar = Categorias.objects.filter(
            nombre__iexact='Capilar'
        ).first() or Categorias.objects.create(
            nombre='Capilar', estado=True,
        )
        categoria_barba = Categorias.objects.filter(
            nombre__iexact='Barba'
        ).first() or Categorias.objects.create(
            nombre='Barba', estado=True,
        )
        marca_roark = Marcas.objects.filter(
            nombre__iexact='Roark'
        ).first() or Marcas.objects.create(
            nombre='Roark', estado=True,
        )
        marca_raff = Marcas.objects.filter(
            nombre__iexact='Raff'
        ).first() or Marcas.objects.create(
            nombre='Raff', estado=True,
        )

        descuento_10, _ = Descuentos.objects.get_or_create(
            nombre='10% OFF',
            defaults={
                'mayorista': False,
                'cantidad': Decimal('0.10'),
                'estado': True,
            },
        )
        sin_descuento = Descuentos.objects.filter(
            nombre__iexact='Sin descuento'
        ).first() or Descuentos.objects.create(
            nombre='Sin descuento',
            mayorista=False,
            cantidad=Decimal('0.00'),
            estado=True,
        )

        definiciones = (
            (
                'Shampoo anticaspa', marca_barber, categoria_cuidado,
                descuento_10, Decimal('8500.00'), 60, 5,
                'Shampoo para cuero cabelludo sensible',
            ),
            (
                'Pomada mate', marca_barber, categoria_capilar,
                sin_descuento, Decimal('9500.00'), 50, 5,
                'Fijación media con acabado mate',
            ),
            (
                'Peine de madera', marca_klin, categoria_accesorios,
                sin_descuento, Decimal('4500.00'), 40, 3,
                'Peine de madera para barba y cabello',
            ),
            (
                'After shave', marca_roark, categoria_barba,
                descuento_10, Decimal('12000.00'), 45, 5,
                'Loción calmante después del afeitado',
            ),
            (
                'Talco barberil', marca_raff, categoria_capilar,
                sin_descuento, Decimal('5500.00'), 50, 5,
                'Talco de acabado para barbería',
            ),
        )
        for (
            nombre, marca, categoria, descuento, precio,
            stock, minimo, descripcion,
        ) in definiciones:
            Productos.objects.update_or_create(
                nombre=nombre,
                defaults={
                    'descripcion': descripcion,
                    'stock_actual': stock,
                    'stock_minimo': minimo,
                    'estado': True,
                    'precio_venta': precio,
                    'id_marca': marca,
                    'id_categoria': categoria,
                    'id_descuento': descuento,
                },
            )

        aceite = Productos.objects.filter(
            nombre__iexact='Aceite para barba'
        ).first()
        if aceite is not None:
            Productos.objects.filter(pk=aceite.pk).update(
                stock_actual=80,
                stock_minimo=5,
                estado=True,
                precio_venta=Decimal('10000.00'),
            )

        cera = Productos.objects.filter(
            nombre__iexact='Cera en Polvo'
        ).first()
        if cera is not None:
            Productos.objects.filter(pk=cera.pk).update(
                stock_actual=25,
                stock_minimo=3,
                estado=True,
                precio_venta=Decimal('7500.00'),
            )

        return list(
            Productos.objects.filter(
                estado=True, precio_venta__isnull=False
            ).select_related('id_descuento').order_by('pk')
        )

    def _planificar_compras(self, productos, desde, hasta):
        fechas = []
        fecha = desde
        while fecha <= hasta and len(fechas) < len(productos):
            if fecha.weekday() != 6:
                fechas.append(fecha)
            fecha += timedelta(days=1)
        if not fechas:
            return {}

        plan = {}
        for indice, producto in enumerate(productos):
            dia = fechas[indice % len(fechas)]
            cantidad = self.rng.randint(10, 18)
            factor = Decimal(str(self.rng.uniform(0.55, 0.65)))
            precio_unitario = (
                producto.precio_venta * factor
            ).quantize(Decimal('0.01'))
            metodo = 'efectivo' if indice % 2 == 0 else 'transferencia'
            plan.setdefault(dia, []).append(
                (producto, cantidad, precio_unitario, metodo)
            )
        return plan

    def _crear_compra(
        self, caja, producto, cantidad, precio_unitario, metodo, fecha, indice,
    ):
        momento = aware(fecha, time(11, 30)) + timedelta(minutes=5 * indice)
        importe = (precio_unitario * cantidad).quantize(Decimal('0.01'))
        compra = Compras.objects.create(fecha=momento, total=importe)
        DetallesCompras.objects.create(
            id_compra=compra,
            id_producto=producto,
            cantidad=cantidad,
            precio_unitario=precio_unitario,
            importe=importe,
            subtotal=importe,
        )
        MovimientosCajas.objects.create(
            id_caja=caja,
            id_compra=compra,
            total=importe,
            fecha=momento,
            tipo_movimiento='egreso',
            concepto=f'Compra de mercadería #{compra.pk}',
            metodo_pago=metodo,
        )
        return cantidad

    def _barberos_del_dia(self, barberos):
        fijos = [b for b in barberos if b.pk in (4, 13, 14)]
        resto = [b for b in barberos if b.pk not in (4, 13, 14)]
        self.rng.shuffle(resto)
        return (fijos + resto)[:6]

    def _asistencia(self, empleado, fecha, entrada, salida):
        RegistrosAsistencias.objects.create(
            id_empleado=empleado,
            fecha=aware(fecha, entrada),
            hora_entrada=entrada,
            hora_salida=salida,
            fecha_modificacion=aware(fecha, entrada),
            estado='presente',
            observacion='',
        )

    def _generar_dia(
        self, fecha, barberos, cajero, servicios, asignaciones,
        clientes, productos, stock, compras_por_fecha,
        ventas_generadas, cajas_por_fecha,
    ):
        apertura = aware(fecha, time(9, 50))
        cierre = aware(fecha, time(22, 5))
        caja = Cajas.objects.create(
            id_empleado=cajero,
            fecha_inicio=apertura,
            saldo_inicial=SALDO_INICIAL,
            saldo_esperado=SALDO_INICIAL,
        )
        MovimientosCajas.objects.create(
            id_caja=caja,
            total=SALDO_INICIAL,
            fecha=apertura,
            tipo_movimiento='apertura',
            concepto='Apertura de caja',
            metodo_pago='efectivo',
        )
        cajas_por_fecha[fecha] = caja
        self._asistencia(cajero, fecha, time(9, 45), time(22, 10))

        barberos_dia = self._barberos_del_dia(barberos)
        for barbero in barberos_dia:
            self._asistencia(barbero, fecha, time(9, 55), time(21, 50))

        for indice, compra in enumerate(compras_por_fecha.get(fecha, [])):
            producto, cantidad, precio_unitario, metodo = compra
            self._crear_compra(
                caja=caja,
                producto=producto,
                cantidad=cantidad,
                precio_unitario=precio_unitario,
                metodo=metodo,
                fecha=fecha,
                indice=indice,
            )
            stock[producto.pk] = stock.get(producto.pk, 0) + cantidad

        cantidades = [2] * len(barberos_dia)
        faltantes = max(TURNOS_POR_DIA - sum(cantidades), 0)
        for indice in range(faltantes):
            cantidades[indice % len(cantidades)] += 1

        clientes_del_dia = set()
        slots = [
            time(10 + (30 * indice) // 60, (30 * indice) % 60)
            for indice in range(23)
        ]

        for barbero, cantidad in zip(barberos_dia, cantidades):
            horas = sorted(self.rng.sample(slots, cantidad))
            for hora in horas:
                cliente = self._cliente_del_dia(clientes, clientes_del_dia)
                servicios_turno = self._servicios_para(
                    barbero, asignaciones, servicios
                )
                turno = Turnos.objects.create(
                    id_empleado=barbero,
                    id_cliente=cliente,
                    fecha=fecha,
                    hora=hora,
                    estado='finalizado',
                )
                for servicio in servicios_turno:
                    ServiciosTurnos.objects.create(
                        id_turno=turno, id_servicio=servicio,
                    )

                lineas_productos = self._productos_para_ticket(
                    productos, stock
                )
                venta = self._crear_venta(
                    caja=caja,
                    cliente=cliente,
                    fecha_hora=aware(fecha, hora),
                    turno=turno,
                    servicios_turno=servicios_turno,
                    lineas_productos=lineas_productos,
                )
                ventas_generadas.append(venta)

        if fecha.weekday() in (2, 5):
            self._turno_express(
                fecha=fecha,
                caja=caja,
                barberos=barberos_dia,
                servicios=servicios,
                asignaciones=asignaciones,
                clientes=clientes,
                ventas_generadas=ventas_generadas,
            )

        esperado = calcular_esperado(caja)
        Cajas.objects.filter(pk=caja.pk).update(
            fecha_cierre=cierre,
            saldo_esperado=esperado,
            saldo_real=esperado,
            diferencia=Decimal('0.00'),
        )

    def _cliente_del_dia(self, clientes, usados):
        disponibles = [c for c in clientes if c.pk not in usados]
        if not disponibles:
            disponibles = clientes
        cliente = self.rng.choice(disponibles)
        usados.add(cliente.pk)
        return cliente

    def _servicios_para(self, barbero, asignaciones, servicios):
        disponibles = sorted(asignaciones[barbero.pk])
        principal = 1 if 1 in disponibles else disponibles[0]
        if 2 in disponibles and self.rng.random() < 0.20:
            principal = 2
        elif 3 in disponibles and self.rng.random() < 0.10:
            principal = 3

        elegidos = [servicios[principal]]
        if self.rng.random() < 0.10:
            otros = [s for s in disponibles if s != principal]
            if otros:
                elegidos.append(servicios[self.rng.choice(otros)])
        return elegidos

    def _productos_para_ticket(self, productos, stock):
        if self.rng.random() > 0.22:
            return []

        lineas = []
        usados = set()
        for _ in range(self.rng.choice([1, 1, 2])):
            disponibles = [
                p for p in productos
                if stock.get(p.pk, 0) > 0 and p.pk not in usados
            ]
            if not disponibles:
                break
            producto = self.rng.choice(disponibles)
            es_2x1 = '2x1' in str(
                getattr(producto.id_descuento, 'nombre', '')
            ).replace(' ', '').lower()
            cantidad = 2 if es_2x1 else self.rng.choice([1, 1, 2])
            if stock[producto.pk] < cantidad:
                continue

            factor = factor_descuento(producto, cantidad)
            importe = (
                producto.precio_venta * cantidad * factor
            ).quantize(Decimal('0.01'))
            lineas.append((producto, cantidad, importe))
            stock[producto.pk] -= cantidad
            usados.add(producto.pk)
        return lineas

    def _crear_venta(
        self, caja, cliente, fecha_hora, turno, servicios_turno,
        lineas_productos, express=None,
    ):
        subtotal = sum(
            (servicio.precio for servicio in servicios_turno),
            Decimal('0.00'),
        )
        subtotal += sum(
            (importe for _, _, importe in lineas_productos),
            Decimal('0.00'),
        )
        metodo = self.rng.choices(
            ['efectivo', 'transferencia'], weights=[0.70, 0.30]
        )[0]
        total = subtotal
        if metodo == 'efectivo':
            monto_recibido = redondear_cobro(total)
            vuelto = monto_recibido - total
        else:
            monto_recibido = None
            vuelto = None

        fecha_cierre = fecha_hora + timedelta(minutes=30)
        venta = Ventas.objects.create(
            id_cliente=cliente,
            id_turno=turno,
            id_express=express,
            estado=True,
            fecha_venta=fecha_hora,
            fecha_cierre=fecha_cierre,
            subtotal=subtotal,
            descuento=Decimal('0.00'),
            metodo_pago=metodo,
            monto_recibido=monto_recibido,
            vuelto=vuelto,
        )
        for servicio in servicios_turno:
            DetallesServicios.objects.create(
                id_venta=venta,
                id_servicio=servicio,
                precio_unitario=servicio.precio,
                cantidad=1,
                importe=servicio.precio,
                id_express=express,
            )
        for producto, cantidad, importe in lineas_productos:
            DetallesProductos.objects.create(
                id_venta=venta,
                id_producto=producto,
                precio_unitario=producto.precio_venta,
                cantidad=cantidad,
                importe=importe,
            )

        MovimientosCajas.objects.create(
            id_caja=caja,
            id_venta=venta,
            total=total,
            fecha=fecha_cierre,
            tipo_movimiento='cobro',
            concepto=f'Venta #{venta.pk}',
            metodo_pago=metodo,
            monto_recibido=monto_recibido,
            vuelto=vuelto,
        )
        return venta

    def _turno_express(
        self, fecha, caja, barberos, servicios, asignaciones,
        clientes, ventas_generadas,
    ):
        if not barberos:
            return
        barbero = self.rng.choice(barberos)
        disponibles = sorted(asignaciones[barbero.pk])
        servicio = servicios[
            1 if 1 in disponibles else disponibles[0]
        ]
        hora = self.rng.choice([time(13, 30), time(17, 30)])
        inicio = aware(fecha, hora)
        fin = inicio + timedelta(minutes=30)
        cliente = self.rng.choice(clientes)
        express = TurnosExpress.objects.create(
            id_cliente=cliente,
            id_servicio=servicio,
            id_empleado=barbero,
            fecha=inicio,
            hora=hora,
            hora_fin=fin.time(),
            estado='finalizado',
        )
        venta = self._crear_venta(
            caja=caja,
            cliente=cliente,
            fecha_hora=inicio,
            turno=None,
            servicios_turno=[servicio],
            lineas_productos=[],
            express=express,
        )
        ventas_generadas.append(venta)

    def _anular_dos_ventas(self, ventas_generadas, stock):
        candidatas = [v for v in ventas_generadas if not v.anulada]
        if not candidatas:
            return

        con_productos = [
            venta for venta in candidatas
            if DetallesProductos.objects.filter(id_venta=venta).exists()
        ]
        seleccion = []
        if con_productos:
            seleccion.append(self.rng.choice(con_productos))
        resto = [v for v in candidatas if v not in seleccion]
        if resto:
            seleccion.append(self.rng.choice(resto))

        admin = (
            Empleados.objects.filter(pk=13)
            .select_related('id_user')
            .first()
        )
        anulada_por = (
            admin.id_user.get_username()
            if admin and admin.id_user
            else 'administrador'
        )

        for venta in seleccion[:2]:
            cobro = MovimientosCajas.objects.filter(
                id_venta=venta, tipo_movimiento__iexact='cobro',
            ).first()
            if cobro is None or cobro.id_caja is None:
                continue
            caja = cobro.id_caja
            fecha_anulacion = cobro.fecha + timedelta(minutes=7)
            if caja.fecha_cierre and fecha_anulacion >= caja.fecha_cierre:
                fecha_anulacion = caja.fecha_cierre - timedelta(minutes=1)

            MovimientosCajas.objects.create(
                id_caja=caja,
                id_venta=venta,
                total=cobro.total,
                fecha=fecha_anulacion,
                tipo_movimiento='anulacion',
                concepto=(
                    f'Anulación venta #{venta.pk}: '
                    'Cliente canceló el servicio'
                ),
                metodo_pago=cobro.metodo_pago or 'efectivo',
            )
            for detalle in DetallesProductos.objects.filter(id_venta=venta):
                stock[detalle.id_producto_id] = (
                    stock.get(detalle.id_producto_id, 0) + detalle.cantidad
                )
            venta.anulada = True
            venta.motivo_anulacion = 'Cliente canceló el servicio'
            venta.anulada_por = anulada_por
            venta.fecha_anulacion = fecha_anulacion
            venta.save(update_fields=[
                'anulada', 'motivo_anulacion', 'anulada_por',
                'fecha_anulacion',
            ])

            esperado = calcular_esperado(caja)
            Cajas.objects.filter(pk=caja.pk).update(
                saldo_esperado=esperado,
                saldo_real=esperado,
                diferencia=Decimal('0.00'),
            )

    def _liquidaciones(self, barberos, desde, hasta):
        semanas = []
        lunes = desde - timedelta(days=desde.weekday())
        while lunes + timedelta(days=6) <= hasta:
            semanas.append((lunes, lunes + timedelta(days=6)))
            lunes += timedelta(days=7)

        for indice, (inicio_dia, fin_dia) in enumerate(semanas):
            inicio = aware(inicio_dia, time(0, 0))
            fin = aware(fin_dia, time(23, 59, 59, 999999))
            generacion = aware(
                fin_dia + timedelta(days=1), time(9, 0)
            )
            pagada = indice < len(semanas) - 1
            for barbero in barberos:
                if barbero.pk == 13:
                    continue
                ventas = Ventas.objects.filter(
                    Q(id_turno__id_empleado=barbero)
                    | Q(id_express__id_empleado=barbero),
                    fecha_venta__gte=inicio,
                    fecha_venta__lte=fin,
                    estado=True,
                    anulada=False,
                )
                base = sum(
                    (
                        (venta.subtotal or Decimal('0'))
                        - (venta.descuento or Decimal('0'))
                    )
                    for venta in ventas
                )
                base = max(Decimal(base), Decimal('0'))
                comision = (
                    base * Decimal(barbero.porcentaje_comision or 0)
                    / Decimal('100')
                ).quantize(Decimal('0.01'))
                LiquidacionesSemanales.objects.create(
                    id_empleado=barbero,
                    fecha_generacion=generacion,
                    fecha_fin=fin,
                    fecha_inicio=inicio,
                    total_comision=comision,
                    total_a_pagar=comision,
                    estado=pagada,
                )

    def _actividad_de_hoy(
        self, barberos, cajero, servicios, asignaciones, clientes,
    ):
        hoy = timezone.localdate()
        if hoy.weekday() == 6:
            return
        if Cajas.objects.filter(
            fecha_inicio__date=hoy, fecha_cierre__isnull=True
        ).exists():
            return

        ahora = timezone.localtime()
        apertura = ahora - timedelta(minutes=15)
        if apertura.time() < time(10, 0):
            apertura = aware(hoy, time(9, 50))

        caja = Cajas.objects.create(
            id_empleado=cajero,
            fecha_inicio=apertura,
            saldo_inicial=Decimal('15000.00'),
            saldo_esperado=Decimal('15000.00'),
        )
        MovimientosCajas.objects.create(
            id_caja=caja,
            total=Decimal('15000.00'),
            fecha=apertura,
            tipo_movimiento='apertura',
            concepto='Apertura de caja',
            metodo_pago='efectivo',
        )

        self._asistencia(cajero, hoy, apertura.time(), None)
        barberos_hoy = barberos[:3]
        for indice, barbero in enumerate(barberos_hoy, start=1):
            self._asistencia(
                barbero,
                hoy,
                (apertura + timedelta(minutes=5 * indice)).time(),
                None,
            )

        base = (ahora + timedelta(minutes=30)).replace(
            second=0, microsecond=0
        )
        minutos = (30 - base.minute % 30) % 30
        base += timedelta(minutes=minutos)
        if base.time() < time(10, 0):
            base = aware(hoy, time(10, 0))

        for indice in range(5):
            momento = base + timedelta(minutes=30 * indice)
            if momento.time() > time(21, 30):
                break
            barbero = barberos_hoy[indice % len(barberos_hoy)]
            disponibles = sorted(asignaciones[barbero.pk])
            servicio = servicios[
                1 if 1 in disponibles else disponibles[0]
            ]
            cliente = self.rng.choice(clientes)
            turno = Turnos.objects.create(
                id_empleado=barbero,
                id_cliente=cliente,
                fecha=hoy,
                hora=momento.time(),
                estado='pendiente',
            )
            ServiciosTurnos.objects.create(
                id_turno=turno, id_servicio=servicio,
            )

    def _resumen(self):
        return (
            f'Historial generado: '
            f'{Cajas.objects.count()} cajas, '
            f'{Turnos.objects.count()} turnos, '
            f'{TurnosExpress.objects.count()} express, '
            f'{Ventas.objects.count()} tickets '
            f'({Ventas.objects.filter(anulada=True).count()} anulados), '
            f'{MovimientosCajas.objects.count()} movimientos, '
            f'{RegistrosAsistencias.objects.count()} asistencias, '
            f'{LiquidacionesSemanales.objects.count()} liquidaciones.'
        )
