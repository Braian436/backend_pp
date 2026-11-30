from rest_framework import serializers

from api.validators import eliminar_archivo_anterior, validar_archivo_imagen
from productos.models import Categorias, Descuentos, Marcas, Productos


def _validar_catalogo_activo(valor, nombre):
    if valor and getattr(valor, 'estado', True) is False:
        raise serializers.ValidationError(f'La {nombre} seleccionada está inactiva.')
    return valor


class ProductosSerializer(serializers.ModelSerializer):
    marca_nombre = serializers.CharField(source='id_marca.nombre', read_only=True)
    categoria_nombre = serializers.CharField(source='id_categoria.nombre', read_only=True)
    categoria_descripcion = serializers.CharField(
        source='id_categoria.descripcion', read_only=True, allow_null=True,
    )
    descuento_nombre = serializers.CharField(source='id_descuento.nombre', read_only=True)
    descuento_mayorista = serializers.BooleanField(
        source='id_descuento.mayorista', read_only=True, allow_null=True,
    )
    descuento_cantidad = serializers.DecimalField(
        source='id_descuento.cantidad',
        max_digits=10,
        decimal_places=2,
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = Productos
        fields = (
            'id_producto',
            'nombre',
            'descripcion',
            'stock_actual',
            'stock_minimo',
            'estado',
            'foto',
            'precio_venta',
            'id_marca',
            'marca_nombre',
            'id_categoria',
            'categoria_nombre',
            'categoria_descripcion',
            'id_descuento',
            'descuento_nombre',
            'descuento_mayorista',
            'descuento_cantidad',
        )

    def validate_foto(self, archivo):
        return validar_archivo_imagen(archivo)

    def update(self, instance, validated_data):
        if 'foto' in validated_data:
            eliminar_archivo_anterior(instance, 'foto', validated_data['foto'])
        return super().update(instance, validated_data)

    def validate_id_marca(self, valor):
        return _validar_catalogo_activo(valor, 'marca')

    def validate_id_categoria(self, valor):
        return _validar_catalogo_activo(valor, 'categoría')

    def validate_id_descuento(self, valor):
        return _validar_catalogo_activo(valor, 'descuento')

    def validate(self, attrs):
        estado = attrs.get('estado', getattr(self.instance, 'estado', True))
        if estado:
            for campo, nombre in (
                ('id_marca', 'marca'),
                ('id_categoria', 'categoría'),
                ('id_descuento', 'descuento'),
            ):
                valor = attrs.get(campo, getattr(self.instance, campo, None))
                _validar_catalogo_activo(valor, nombre)
        return attrs


class MarcasSerializer(serializers.ModelSerializer):
    class Meta:
        model = Marcas
        fields = ('id_marca', 'nombre', 'estado')

    def validate(self, attrs):
        estado = attrs.get('estado', getattr(self.instance, 'estado', True))
        if self.instance and estado is False:
            activos = Productos.objects.filter(id_marca=self.instance, estado=True)
            if activos.exists():
                cantidad = activos.count()
                plural = 's' if cantidad != 1 else ''
                raise serializers.ValidationError({
                    'estado': (
                        f'No se puede desactivar la marca "{self.instance.nombre}" porque '
                        f'tiene {cantidad} producto{plural} activo{plural}. '
                        'Primero desactivá esos productos.'
                    )
                })
        return attrs


class CategoriasSerializer(serializers.ModelSerializer):
    class Meta:
        model = Categorias
        fields = ('id_categoria', 'nombre', 'descripcion', 'estado')

    def validate(self, attrs):
        estado = attrs.get('estado', getattr(self.instance, 'estado', True))
        if self.instance and estado is False:
            activos = Productos.objects.filter(id_categoria=self.instance, estado=True)
            if activos.exists():
                cantidad = activos.count()
                plural = 's' if cantidad != 1 else ''
                raise serializers.ValidationError({
                    'estado': (
                        f'No se puede desactivar la categoría "{self.instance.nombre}" porque '
                        f'tiene {cantidad} producto{plural} activo{plural}. '
                        'Primero desactivá esos productos.'
                    )
                })
        return attrs


class DescuentosSerializer(serializers.ModelSerializer):
    class Meta:
        model = Descuentos
        fields = ('id_descuento', 'nombre', 'mayorista', 'cantidad', 'estado')


class PreciosProductosSerializer(serializers.Serializer):
    id_producto = serializers.IntegerField(read_only=True)
    costo_ultima_compra = serializers.DecimalField(
        max_digits=12, decimal_places=2, allow_null=True, read_only=True,
    )
    precio_ultima_venta = serializers.DecimalField(
        max_digits=12, decimal_places=2, allow_null=True, read_only=True,
    )
