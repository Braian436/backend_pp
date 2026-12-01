from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from cajas.models import Cajas, MovimientosCajas
from compras.models import Compras, DetallesCompras
from productos.models import Productos


METODOS_PAGO = (
    ('efectivo', 'Efectivo'),
    ('transferencia', 'Transferencia'),
)


class DetalleCompraSerializer(serializers.ModelSerializer):
    id_producto = serializers.IntegerField(source='id_producto_id', read_only=True)
    producto_nombre = serializers.CharField(source='id_producto.nombre', read_only=True)

    class Meta:
        model = DetallesCompras
        fields = (
            'id_detalle_compra',
            'id_producto',
            'producto_nombre',
            'cantidad',
            'precio_unitario',
            'importe',
            'subtotal',
        )


class CompraSerializer(serializers.ModelSerializer):
    detalles = DetalleCompraSerializer(source='detallescompras_set', many=True, read_only=True)
    metodo_pago = serializers.SerializerMethodField()

    class Meta:
        model = Compras
        fields = ('id_compra', 'fecha', 'total', 'metodo_pago', 'detalles')

    def get_metodo_pago(self, compra):
        movimientos = getattr(compra, 'movimientoscajas_set', None)
        if movimientos is None or not hasattr(movimientos, 'filter'):
            return None
        egreso = movimientos.filter(tipo_movimiento='egreso').first()
        return egreso.metodo_pago if egreso else None


class DetalleCompraCreateSerializer(serializers.Serializer):
    id_producto = serializers.IntegerField(min_value=1)
    cantidad = serializers.IntegerField(min_value=1)
    precio_unitario = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal('0'),
    )


class CompraCreateSerializer(serializers.Serializer):
    detalles = DetalleCompraCreateSerializer(many=True, allow_empty=False)
    metodo_pago = serializers.ChoiceField(
        choices=METODOS_PAGO,
        required=False,
        default='efectivo',
    )

    def validate_detalles(self, detalles):
        ids = [detalle['id_producto'] for detalle in detalles]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError('No repitas un producto en la compra.')
        return detalles

    def create(self, validated_data):
        detalles = validated_data['detalles']
        ids = [detalle['id_producto'] for detalle in detalles]
        metodo_pago = validated_data.get('metodo_pago', 'efectivo')

        with transaction.atomic():
            productos = Productos.objects.select_for_update().in_bulk(ids)
            if len(productos) != len(ids):
                raise serializers.ValidationError('Uno o más productos no existen.')
            inactivos = [p.nombre for p in productos.values() if not p.estado]
            if inactivos:
                raise serializers.ValidationError(
                    f'No se pueden comprar productos inactivos: {", ".join(inactivos)}.'
                )

            caja = (
                Cajas.objects.select_for_update()
                .filter(fecha_cierre__isnull=True)
                .order_by('-id_caja')
                .first()
            )
            if caja is None:
                raise serializers.ValidationError(
                    'No hay una caja abierta; abrí la caja antes de registrar la compra.'
                )

            importes = [
                (detalle, detalle['precio_unitario'] * detalle['cantidad'])
                for detalle in detalles
            ]
            total = sum((importe for _, importe in importes), Decimal('0'))
            compra = Compras.objects.create(
                fecha=timezone.now(),
                total=total,
            )

            for detalle, importe in importes:
                producto = productos[detalle['id_producto']]
                DetallesCompras.objects.create(
                    id_compra=compra,
                    id_producto=producto,
                    cantidad=detalle['cantidad'],
                    precio_unitario=detalle['precio_unitario'],
                    importe=importe,
                    subtotal=importe,
                )
                producto.stock_actual += detalle['cantidad']
                producto.save(update_fields=['stock_actual'])

            MovimientosCajas.objects.create(
                id_caja=caja,
                id_compra=compra,
                total=total,
                fecha=timezone.now(),
                tipo_movimiento='egreso',
                concepto=f'Compra de mercadería #{compra.id_compra}',
                metodo_pago=metodo_pago,
            )

        return compra
