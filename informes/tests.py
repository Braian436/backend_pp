from datetime import datetime, time

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from cajas.models import Cajas, MovimientosCajas
from compras.models import Compras, DetallesCompras
from empleados.models import Empleados, LiquidacionesSemanales, RegistrosAsistencias
from productos.models import Categorias, Descuentos, Marcas, Productos
from servicios.models import Servicios
from turnos.models import Clientes
from ventas.models import DetallesProductos, DetallesServicios, Ventas

User = get_user_model()


class InformesApiTests(TestCase):
    def setUp(self):
        self.fecha = timezone.make_aware(datetime(2026, 11, 15, 12, 0))
        self.desde = '2026-11-15'
        self.hasta = '2026-11-15'

        grupo_admin, _ = Group.objects.get_or_create(name='Administrador')
        grupo_cajero, _ = Group.objects.get_or_create(name='Cajero')

        self.admin_user = User.objects.create_user(
            username='admin_informes', password='Tmp12345!'
        )
        self.admin_user.groups.add(grupo_admin)
        self.cajero_user = User.objects.create_user(
            username='cajero_informes', password='Tmp12345!'
        )
        self.cajero_user.groups.add(grupo_cajero)

        self.admin = APIClient()
        self.admin.force_authenticate(user=self.admin_user)
        self.cajero = APIClient()
        self.cajero.force_authenticate(user=self.cajero_user)

        self.cliente = Clientes.objects.create(
            nombre='Ada', apellido='Lovelace', telefono='3876000001'
        )
        self.empleado = Empleados.objects.create(
            nombre='Leslie',
            apellido='Chao',
            dni='12345678',
            porcentaje_comision=50,
            estado='activo',
        )
        self.servicio = Servicios.objects.create(
            nombre='Corte', precio=10000, estado=True
        )
        self.caja = Cajas.objects.create(
            id_empleado=self.empleado,
            fecha_inicio=self.fecha,
            saldo_inicial=1000,
        )
        self.venta = Ventas.objects.create(
            id_cliente=self.cliente,
            estado=True,
            fecha_venta=self.fecha,
            fecha_cierre=self.fecha,
            subtotal=15000,
            descuento=0,
            metodo_pago='efectivo',
        )
        DetallesServicios.objects.create(
            id_venta=self.venta,
            id_servicio=self.servicio,
            precio_unitario=10000,
            cantidad=1,
            importe=10000,
        )
        MovimientosCajas.objects.create(
            id_caja=self.caja,
            id_venta=self.venta,
            total=15000,
            fecha=self.fecha,
            tipo_movimiento='cobro',
            concepto='Venta #1',
            metodo_pago='efectivo',
        )

        self.marca = Marcas.objects.create(nombre='Marca Informe', estado=True)
        self.categoria = Categorias.objects.create(
            nombre='Categoria Informe', estado=True
        )
        self.descuento = Descuentos.objects.create(
            nombre='Descuento Informe',
            mayorista=False,
            cantidad=0,
            estado=True,
        )
        self.producto = Productos.objects.create(
            nombre='Producto Informe',
            stock_actual=10,
            estado=True,
            precio_venta=5000,
            id_marca=self.marca,
            id_categoria=self.categoria,
            id_descuento=self.descuento,
        )
        compra = Compras.objects.create(fecha=self.fecha, total=3000)
        DetallesCompras.objects.create(
            id_compra=compra,
            id_producto=self.producto,
            cantidad=2,
            precio_unitario=1500,
            importe=3000,
            subtotal=3000,
        )
        DetallesProductos.objects.create(
            id_venta=self.venta,
            id_producto=self.producto,
            precio_unitario=5000,
            cantidad=1,
            importe=5000,
        )

        RegistrosAsistencias.objects.create(
            id_empleado=self.empleado,
            fecha=self.fecha,
            hora_entrada=time(10, 0),
            hora_salida=time(18, 0),
            fecha_modificacion=self.fecha,
            estado='presente',
            observacion='',
        )
        LiquidacionesSemanales.objects.create(
            id_empleado=self.empleado,
            fecha_generacion=self.fecha,
            fecha_inicio=self.fecha,
            fecha_fin=self.fecha,
            total_comision=5000,
            total_a_pagar=5000,
            estado=False,
        )

    def _params(self, tipo, **extra):
        params = {'tipo': tipo, 'desde': self.desde, 'hasta': self.hasta}
        params.update(extra)
        return params

    def test_solo_administrador_puede_consultar(self):
        response = self.cajero.get('/api/informes/', self._params('ventas'))
        self.assertEqual(response.status_code, 403)

    def test_tipo_invalido_devuelve_400(self):
        response = self.admin.get('/api/informes/', self._params('otro'))
        self.assertEqual(response.status_code, 400)

    def test_rango_invertido_devuelve_400(self):
        response = self.admin.get('/api/informes/', {
            'tipo': 'ventas',
            'desde': '2026-11-16',
            'hasta': '2026-11-15',
        })
        self.assertEqual(response.status_code, 400)

    def test_informe_ventas_y_filtro_por_metodo(self):
        response = self.admin.get(
            '/api/informes/', self._params('ventas', metodo_pago='efectivo')
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['total_filas'], 1)
        self.assertEqual(response.data['filas'][0]['total'], '$15.000,00')
        self.assertEqual(response.data['resumen'][1]['value'], '$15.000,00')

        sin_resultados = self.admin.get(
            '/api/informes/',
            self._params('ventas', metodo_pago='transferencia'),
        )
        self.assertEqual(sin_resultados.status_code, 200)
        self.assertEqual(sin_resultados.data['total_filas'], 0)

    def test_informe_caja(self):
        response = self.admin.get('/api/informes/', self._params('caja'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['total_filas'], 1)
        self.assertEqual(response.data['filas'][0]['monto'], '$15.000,00')

    def test_informe_inventario(self):
        response = self.admin.get('/api/informes/', self._params('inventario'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['total_filas'], 2)
        self.assertEqual(response.data['resumen'][1]['value'], '2')
        self.assertEqual(response.data['resumen'][2]['value'], '1')

    def test_informe_asistencia(self):
        response = self.admin.get('/api/informes/', self._params('asistencia'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['total_filas'], 1)
        self.assertEqual(response.data['filas'][0]['horas'], '8.00')

    def test_informe_liquidaciones(self):
        response = self.admin.get(
            '/api/informes/', self._params('liquidaciones')
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['total_filas'], 1)
        self.assertEqual(response.data['filas'][0]['estado'], 'Pendiente')

    def test_pdf_devuelve_archivo(self):
        response = self.admin.get(
            '/api/informes/pdf/', self._params('ventas')
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))
        self.assertIn(
            'attachment; filename="informe-ventas-',
            response['Content-Disposition'],
        )
