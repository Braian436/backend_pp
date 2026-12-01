from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.urls import resolve

from productos.api.serializer import (
    CategoriasSerializer,
    DescuentosSerializer,
    MarcasSerializer,
    PreciosProductosSerializer,
    ProductosSerializer,
)
from productos.models import Categorias, Descuentos, Marcas, Productos


class ProductosSerializerTests(SimpleTestCase):
    def test_incluye_datos_del_producto_y_nombres_de_relaciones(self):
        producto = Productos(
            id_producto=7,
            nombre="Cera",
            descripcion="Fijación mate",
            stock_actual=12,
            stock_minimo=3,
            estado=True,
            id_marca=Marcas(id_marca=2, nombre="Barber"),
            id_categoria=Categorias(id_categoria=4, nombre="Cabello"),
            id_descuento=Descuentos(
                id_descuento=5,
                nombre="Mayorista",
                mayorista=True,
                cantidad="10.00",
            ),
        )

        data = ProductosSerializer(producto).data

        self.assertEqual(data["id_producto"], 7)
        self.assertEqual(data["stock_actual"], 12)
        self.assertEqual(data["id_marca"], 2)
        self.assertEqual(data["marca_nombre"], "Barber")
        self.assertEqual(data["categoria_nombre"], "Cabello")
        self.assertIsNone(data["categoria_descripcion"])
        self.assertEqual(data["descuento_nombre"], "Mayorista")
        self.assertTrue(data["descuento_mayorista"])
        self.assertEqual(data["descuento_cantidad"], "10.00")

    def test_precios_historicos_aceptan_valores_ausentes(self):
        data = PreciosProductosSerializer({
            "id_producto": 7,
            "costo_ultima_compra": None,
            "precio_ultima_venta": "2500.00",
        }).data

        self.assertEqual(data, {
            "id_producto": 7,
            "costo_ultima_compra": None,
            "precio_ultima_venta": "2500.00",
        })


class ProductosApiRoutesTests(SimpleTestCase):
    def test_expone_crud_y_listas_de_referencias(self):
        rutas = {
            "/api/productos/": "productos-list",
            "/api/productos/7/": "productos-detail",
            "/api/productos/precios/": "productos-precios",
            "/api/marcas/": "marcas-list",
            "/api/categorias/": "categorias-list",
            "/api/descuentos/": "descuentos-list",
        }

        for ruta, nombre in rutas.items():
            with self.subTest(ruta=ruta):
                self.assertEqual(resolve(ruta).url_name, nombre)


class CatalogoNombreUnicoTests(TestCase):
    def assert_duplicado(self, serializer_class, modelo, nombre):
        modelo.objects.create(nombre=nombre, **self.extras(modelo))
        serializer = serializer_class(data=self.datos(modelo, nombre.upper()))
        self.assertFalse(serializer.is_valid())
        self.assertIn('nombre', serializer.errors)
        self.assertIn('Ya existe', str(serializer.errors['nombre']))

    def extras(self, modelo):
        if modelo is Categorias:
            return {'estado': True}
        if modelo is Descuentos:
            return {'mayorista': False, 'cantidad': '10.00', 'estado': True}
        return {'estado': True}

    def datos(self, modelo, nombre):
        base = {'nombre': nombre, 'estado': True}
        if modelo is Categorias:
            base['descripcion'] = ''
        if modelo is Descuentos:
            base.update({'mayorista': False, 'cantidad': '10.00'})
        return base

    def test_no_permite_marcas_duplicadas_ignorando_mayusculas(self):
        self.assert_duplicado(MarcasSerializer, Marcas, 'Barber')

    def test_no_permite_categorias_duplicadas_ignorando_mayusculas(self):
        self.assert_duplicado(CategoriasSerializer, Categorias, 'Cabello')

    def test_no_permite_descuentos_duplicados_ignorando_mayusculas(self):
        self.assert_duplicado(DescuentosSerializer, Descuentos, 'Mayorista')

    def test_editar_conservando_el_propio_nombre_es_valido(self):
        marca = Marcas.objects.create(nombre='Barber', estado=True)
        serializer = MarcasSerializer(
            marca, data={'nombre': 'barber', 'estado': True}
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_editar_hacia_un_nombre_existente_falla(self):
        Marcas.objects.create(nombre='Barber', estado=True)
        marca = Marcas.objects.create(nombre='Clásica', estado=True)
        serializer = MarcasSerializer(
            marca, data={'nombre': 'BARBER', 'estado': True}
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn('nombre', serializer.errors)

    def test_la_base_tambien_rechaza_duplicados(self):
        Marcas.objects.create(nombre='Barber', estado=True)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Marcas.objects.create(nombre='barber', estado=True)


class DescuentosValidacionTests(TestCase):
    def test_cantidad_mayor_a_cien_es_invalida(self):
        serializer = DescuentosSerializer(data={
            'nombre': 'Excesivo', 'mayorista': False,
            'cantidad': '500.00', 'estado': True,
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn('cantidad', serializer.errors)

    def test_cantidad_negativa_es_invalida(self):
        serializer = DescuentosSerializer(data={
            'nombre': 'Negativo', 'mayorista': False,
            'cantidad': '-1.00', 'estado': True,
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn('cantidad', serializer.errors)

    def test_no_se_puede_desactivar_un_descuento_con_productos_activos(self):
        marca = Marcas.objects.create(nombre='M', estado=True)
        categoria = Categorias.objects.create(nombre='C', estado=True)
        descuento = Descuentos.objects.create(
            nombre='D', mayorista=False, cantidad='10.00', estado=True,
        )
        Productos.objects.create(
            nombre='P', stock_actual=1, estado=True,
            id_marca=marca, id_categoria=categoria, id_descuento=descuento,
        )
        serializer = DescuentosSerializer(
            descuento, data={'estado': False}, partial=True,
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn('estado', serializer.errors)
        self.assertIn('producto', str(serializer.errors['estado']))

    def test_se_puede_desactivar_si_solo_lo_usan_productos_inactivos(self):
        marca = Marcas.objects.create(nombre='M', estado=True)
        categoria = Categorias.objects.create(nombre='C', estado=True)
        descuento = Descuentos.objects.create(
            nombre='D', mayorista=False, cantidad='10.00', estado=True,
        )
        Productos.objects.create(
            nombre='P', stock_actual=1, estado=False,
            id_marca=marca, id_categoria=categoria, id_descuento=descuento,
        )
        serializer = DescuentosSerializer(
            descuento, data={'estado': False}, partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)


class ProductosValidacionTests(TestCase):
    def _datos(self, **extra):
        base = {'nombre': 'P', 'stock_actual': 1, 'estado': True}
        base.update(extra)
        return base

    def test_precio_negativo_es_invalido(self):
        serializer = ProductosSerializer(data=self._datos(precio_venta='-5.00'))
        self.assertFalse(serializer.is_valid())
        self.assertIn('precio_venta', serializer.errors)

    def test_stock_actual_negativo_es_invalido(self):
        serializer = ProductosSerializer(data=self._datos(stock_actual=-3))
        self.assertFalse(serializer.is_valid())
        self.assertIn('stock_actual', serializer.errors)

    def test_stock_minimo_negativo_es_invalido(self):
        serializer = ProductosSerializer(data=self._datos(stock_minimo=-1))
        self.assertFalse(serializer.is_valid())
        self.assertIn('stock_minimo', serializer.errors)

    def test_mensaje_de_descuento_inactivo_usa_el_genero_correcto(self):
        descuento = Descuentos.objects.create(
            nombre='D', mayorista=False, cantidad='10.00', estado=False,
        )
        serializer = ProductosSerializer(
            data=self._datos(id_descuento=descuento.pk)
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn(
            'El descuento seleccionado está inactivo.',
            str(serializer.errors['id_descuento']),
        )

    def test_editar_stock_con_referencias_inactivas_no_se_bloquea(self):
        marca = Marcas.objects.create(nombre='M', estado=True)
        categoria = Categorias.objects.create(nombre='C', estado=True)
        descuento = Descuentos.objects.create(
            nombre='D', mayorista=False, cantidad='10.00', estado=True,
        )
        producto = Productos.objects.create(
            nombre='P', stock_actual=1, estado=True,
            id_marca=marca, id_categoria=categoria, id_descuento=descuento,
        )
        Descuentos.objects.filter(pk=descuento.pk).update(estado=False)

        serializer = ProductosSerializer(
            producto, data={'stock_actual': 5}, partial=True,
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)

