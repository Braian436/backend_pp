from rest_framework import serializers

from api.validators import eliminar_archivo_anterior, validar_archivo_imagen
from productos.models import Categorias, Descuentos, Marcas, Productos

MENSAJES_CATALOGO_INACTIVO = {
    'marca': 'La marca seleccionada está inactiva.',
    'categoría': 'La categoría seleccionada está inactiva.',
    'descuento': 'El descuento seleccionado está inactivo.',
}


def _validar_catalogo_activo(valor, nombre):
    if valor and getattr(valor, 'estado', True) is False:
        raise serializers.ValidationError(MENSAJES_CATALOGO_INACTIVO[nombre])
    return valor


def _validar_nombre_unico(serializer, modelo, nombre, etiqueta):
    articulo = 'el' if etiqueta == 'descuento' else 'la'
    indefinido = 'un' if etiqueta == 'descuento' else 'una'
    texto = str(nombre or '').strip()
    if not texto:
        raise serializers.ValidationError(
            f'El nombre de {articulo} {etiqueta} es obligatorio.'
        )
    repetidos = modelo.objects.filter(nombre__iexact=texto)
    if serializer.instance is not None:
        repetidos = repetidos.exclude(pk=serializer.instance.pk)
    if repetidos.exists():
        raise serializers.ValidationError(
            f'Ya existe {indefinido} {etiqueta} con ese nombre.'
        )
    return texto


def _validar_inactivacion_con_productos(serializer, attrs, campo, etiqueta):
    estado = attrs.get('estado', getattr(serializer.instance, 'estado', True))
    if serializer.instance and estado is False:
        activos = Productos.objects.filter(
            **{campo: serializer.instance, 'estado': True}
        )
        if activos.exists():
            cantidad = activos.count()
            plural = 's' if cantidad != 1 else ''
            raise serializers.ValidationError({
                'estado': (
                    f'No se puede desactivar {etiqueta} '
                    f'"{serializer.instance.nombre}" porque tiene '
                    f'{cantidad} producto{plural} activo{plural}. '
                    'Primero desactivá esos productos.'
                )
            })
    return attrs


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

    def validate_precio_venta(self, valor):
        if valor is not None and valor < 0:
            raise serializers.ValidationError(
                'El precio de venta no puede ser negativo.'
            )
        return valor

    def validate_stock_actual(self, valor):
        if valor is None or valor < 0:
            raise serializers.ValidationError(
                'El stock actual debe ser cero o mayor.'
            )
        return valor

    def validate_stock_minimo(self, valor):
        if valor is not None and valor < 0:
            raise serializers.ValidationError(
                'El stock mínimo debe ser cero o mayor.'
            )
        return valor

    def validate(self, attrs):
        estado = attrs.get('estado', getattr(self.instance, 'estado', True))
        if not estado:
            return attrs
        if self.instance is None or attrs.get('estado') is True:
            for campo, nombre in (
                ('id_marca', 'marca'),
                ('id_categoria', 'categoría'),
                ('id_descuento', 'descuento'),
            ):
                valor = attrs.get(campo, getattr(self.instance, campo, None))
                _validar_catalogo_activo(valor, nombre)
        return attrs


class CatalogoNombreUnicoMixin:
    modelo = None
    etiqueta = 'registro'

    def validate_nombre(self, valor):
        return _validar_nombre_unico(
            self, self.modelo, valor, self.etiqueta
        )


class MarcasSerializer(CatalogoNombreUnicoMixin, serializers.ModelSerializer):
    modelo = Marcas
    etiqueta = 'marca'

    class Meta:
        model = Marcas
        fields = ('id_marca', 'nombre', 'estado')

    def validate(self, attrs):
        return _validar_inactivacion_con_productos(
            self, attrs, 'id_marca', 'la marca'
        )


class CategoriasSerializer(CatalogoNombreUnicoMixin, serializers.ModelSerializer):
    modelo = Categorias
    etiqueta = 'categoría'

    class Meta:
        model = Categorias
        fields = ('id_categoria', 'nombre', 'descripcion', 'estado')

    def validate(self, attrs):
        return _validar_inactivacion_con_productos(
            self, attrs, 'id_categoria', 'la categoría'
        )


class DescuentosSerializer(CatalogoNombreUnicoMixin, serializers.ModelSerializer):
    modelo = Descuentos
    etiqueta = 'descuento'

    class Meta:
        model = Descuentos
        fields = ('id_descuento', 'nombre', 'mayorista', 'cantidad', 'estado')

    def validate_cantidad(self, valor):
        if valor is None:
            raise serializers.ValidationError(
                'El porcentaje de descuento es obligatorio.'
            )
        if valor < 0 or valor > 100:
            raise serializers.ValidationError(
                'El porcentaje de descuento debe estar entre 0 y 100.'
            )
        return valor

    def validate(self, attrs):
        return _validar_inactivacion_con_productos(
            self, attrs, 'id_descuento', 'el descuento'
        )


class PreciosProductosSerializer(serializers.Serializer):
    id_producto = serializers.IntegerField(read_only=True)
    costo_ultima_compra = serializers.DecimalField(
        max_digits=12, decimal_places=2, allow_null=True, read_only=True,
    )
    precio_ultima_venta = serializers.DecimalField(
        max_digits=12, decimal_places=2, allow_null=True, read_only=True,
    )
