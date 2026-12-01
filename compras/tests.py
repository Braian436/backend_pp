from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase
from django.urls import resolve
from rest_framework import serializers

from compras.api.serializer import CompraCreateSerializer, CompraSerializer


class ComprasApiTests(SimpleTestCase):
    def test_publica_ruta_de_listado_y_creacion(self):
        self.assertEqual(resolve('/api/compras/').url_name, 'compras-list')

    def test_rechaza_cantidades_invalidas(self):
        serializer = CompraCreateSerializer(data={
            'detalles': [
                {'id_producto': 7, 'cantidad': 0, 'precio_unitario': '15.50'},
            ],
        })

        self.assertFalse(serializer.is_valid())

    def test_rechaza_productos_repetidos(self):
        serializer = CompraCreateSerializer(data={
            'detalles': [
                {'id_producto': 7, 'cantidad': 1, 'precio_unitario': '15.50'},
                {'id_producto': 7, 'cantidad': 2, 'precio_unitario': '20.00'},
            ],
        })

        self.assertFalse(serializer.is_valid())

    def test_serializa_compra_con_detalle_y_nombre_del_producto(self):
        producto = SimpleNamespace(nombre='Cera')
        detalle = SimpleNamespace(
            id_detalle_compra=4,
            id_producto_id=7,
            id_producto=producto,
            cantidad=2,
            precio_unitario=Decimal('15.50'),
            importe=Decimal('31.00'),
            subtotal=Decimal('31.00'),
        )
        compra = SimpleNamespace(
            id_compra=2,
            fecha=datetime(2026, 11, 23, 12, tzinfo=timezone.utc),
            total=Decimal('31.00'),
            detallescompras_set=[detalle],
        )

        self.assertEqual(CompraSerializer(compra).data, {
            'id_compra': 2,
            'fecha': '2026-11-23T09:00:00-03:00',
            'total': '31.00',
            'metodo_pago': None,
            'detalles': [{
                'id_detalle_compra': 4,
                'id_producto': 7,
                'producto_nombre': 'Cera',
                'cantidad': 2,
                'precio_unitario': '15.50',
                'importe': '31.00',
                'subtotal': '31.00',
            }],
        })

    def _contexto_creacion(self, con_caja=True):
        producto = SimpleNamespace(
            id_producto=7, stock_actual=3, estado=True, save=Mock()
        )
        productos = Mock()
        productos.in_bulk.return_value = {7: producto}
        compra = Mock(id_compra=11)
        caja = SimpleNamespace(pk=8)
        consulta_caja = Mock()
        consulta_caja.filter.return_value.order_by.return_value.first.return_value = (
            caja if con_caja else None
        )
        return producto, productos, compra, caja, consulta_caja

    def test_crea_detalle_calcula_importe_y_actualiza_stock_en_transaccion(self):
        producto, productos, compra, caja, consulta_caja = self._contexto_creacion()

        with (
            patch('compras.api.serializer.transaction.atomic'),
            patch(
                'compras.api.serializer.Productos.objects.select_for_update',
                return_value=productos,
            ),
            patch(
                'compras.api.serializer.Compras.objects.create',
                return_value=compra,
            ) as crear_compra,
            patch(
                'compras.api.serializer.DetallesCompras.objects.create'
            ) as crear_detalle,
            patch(
                'compras.api.serializer.Cajas.objects.select_for_update',
                return_value=consulta_caja,
            ),
            patch(
                'compras.api.serializer.MovimientosCajas.objects.create'
            ) as crear_movimiento,
        ):
            CompraCreateSerializer().create({
                'detalles': [{
                    'id_producto': 7,
                    'cantidad': 2,
                    'precio_unitario': Decimal('15.50'),
                }],
            })

        crear_compra.assert_called_once()
        self.assertEqual(crear_compra.call_args.kwargs['total'], Decimal('31.00'))
        self.assertEqual(crear_detalle.call_args.kwargs['importe'], Decimal('31.00'))
        self.assertEqual(crear_detalle.call_args.kwargs['subtotal'], Decimal('31.00'))
        self.assertEqual(producto.stock_actual, 5)
        producto.save.assert_called_once_with(update_fields=['stock_actual'])

        movimiento = crear_movimiento.call_args.kwargs
        self.assertEqual(movimiento['id_caja'], caja)
        self.assertEqual(movimiento['id_compra'], compra)
        self.assertEqual(movimiento['total'], Decimal('31.00'))
        self.assertEqual(movimiento['tipo_movimiento'], 'egreso')
        self.assertEqual(movimiento['metodo_pago'], 'efectivo')
        self.assertIn('#11', movimiento['concepto'])

    def test_registra_egreso_con_el_metodo_elegido(self):
        _, productos, compra, _, consulta_caja = self._contexto_creacion()

        with (
            patch('compras.api.serializer.transaction.atomic'),
            patch(
                'compras.api.serializer.Productos.objects.select_for_update',
                return_value=productos,
            ),
            patch(
                'compras.api.serializer.Compras.objects.create',
                return_value=compra,
            ),
            patch('compras.api.serializer.DetallesCompras.objects.create'),
            patch(
                'compras.api.serializer.Cajas.objects.select_for_update',
                return_value=consulta_caja,
            ),
            patch(
                'compras.api.serializer.MovimientosCajas.objects.create'
            ) as crear_movimiento,
        ):
            CompraCreateSerializer().create({
                'detalles': [{
                    'id_producto': 7,
                    'cantidad': 2,
                    'precio_unitario': Decimal('15.50'),
                }],
                'metodo_pago': 'transferencia',
            })

        self.assertEqual(
            crear_movimiento.call_args.kwargs['metodo_pago'], 'transferencia'
        )

    def test_rechaza_tarjeta_como_metodo_de_pago(self):
        serializer = CompraCreateSerializer(data={
            'metodo_pago': 'tarjeta',
            'detalles': [{
                'id_producto': 7,
                'cantidad': 1,
                'precio_unitario': '15.50',
            }],
        })

        self.assertFalse(serializer.is_valid())
        self.assertIn('metodo_pago', serializer.errors)

    def test_sin_caja_abierta_no_graba_compra_ni_modifica_stock(self):
        producto, productos, compra, _, consulta_caja = self._contexto_creacion(
            con_caja=False
        )

        with (
            patch('compras.api.serializer.transaction.atomic'),
            patch(
                'compras.api.serializer.Productos.objects.select_for_update',
                return_value=productos,
            ),
            patch(
                'compras.api.serializer.Compras.objects.create',
                return_value=compra,
            ) as crear_compra,
            patch('compras.api.serializer.DetallesCompras.objects.create'),
            patch(
                'compras.api.serializer.Cajas.objects.select_for_update',
                return_value=consulta_caja,
            ),
            patch(
                'compras.api.serializer.MovimientosCajas.objects.create'
            ) as crear_movimiento,
        ):
            with self.assertRaises(serializers.ValidationError):
                CompraCreateSerializer().create({
                    'detalles': [{
                        'id_producto': 7,
                        'cantidad': 2,
                        'precio_unitario': Decimal('15.50'),
                    }],
                })

        crear_compra.assert_not_called()
        crear_movimiento.assert_not_called()
        self.assertEqual(producto.stock_actual, 3)
        producto.save.assert_not_called()
