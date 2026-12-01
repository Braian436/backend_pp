from contextlib import nullcontext
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth.models import Group, User
from django.test import SimpleTestCase
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.test import APIClient

from ventas.api.views import VentasViewSet, autenticar_administrador, es_administrador


class VentasApiBaseTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.user = User(username='cajero_test', is_active=True)
        self.user._group_names = {'Cajero'}
        self.user._groups = SimpleNamespace(filter=lambda **kw: SimpleNamespace(exists=lambda: kw.get('name') in self.user._group_names))
        self.client.force_authenticate(user=self.user)

    @property
    def _auth_user(self):
        return self.user

    def tearDown(self):
        super().tearDown()

# monkeypatch-like: ensure permission checks see groups
_orig_getattribute = User.__getattribute__
def _ua_getattribute(self, name):
    if name == 'groups' and hasattr(self, '_groups'):
        return self._groups
    return _orig_getattribute(self, name)
User.__getattribute__ = _ua_getattribute

DATOS_ANULACION = {
    'motivo': 'Motivo válido de anulación',
    'usuario': 'cajero',
    'contrasena': 'clave',
}


class CrearTicketCajaTests(VentasApiBaseTests):
    @patch('ventas.api.views.Cajas.objects.filter')
    def test_crear_ticket_sin_caja_devuelve_409(self, filtrar):
        filtrar.return_value.exists.return_value = False

        response = self.client.post(
            '/api/ventas/crear-ticket/',
            {},
            format='json',
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['detail'], 'No hay una caja abierta.')


class VentasMetodosTests(VentasApiBaseTests):
    def test_no_permite_eliminar_ventas(self):
        response = self.client.delete('/api/ventas/1/')

        self.assertEqual(response.status_code, 405)
        self.assertNotIn('delete', VentasViewSet.http_method_names)

    def test_no_permite_editar_ventas(self):
        response = self.client.patch(
            '/api/ventas/1/',
            {'subtotal': '1.00'},
            format='json',
        )

        self.assertEqual(response.status_code, 405)
        self.assertNotIn('patch', VentasViewSet.http_method_names)
        self.assertNotIn('put', VentasViewSet.http_method_names)

    def test_no_permite_crear_venta_directa(self):
        response = self.client.post('/api/ventas/', {}, format='json')

        self.assertEqual(response.status_code, 405)


class AnularVentaTests(VentasApiBaseTests):
    def test_anular_exige_motivo_usuario_y_contrasena(self):
        response = self.client.post(
            '/api/ventas/1/anular/',
            {},
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('motivo', response.data)
        self.assertIn('usuario', response.data)
        self.assertIn('contrasena', response.data)

    @patch(
        'ventas.api.views.autenticar_administrador',
        side_effect=PermissionDenied('Usuario o contraseña incorrectos.'),
    )
    def test_anular_con_credenciales_invalidas_devuelve_403(self, _):
        response = self.client.post(
            '/api/ventas/1/anular/',
            DATOS_ANULACION,
            format='json',
        )

        self.assertEqual(response.status_code, 403)

    @patch('ventas.api.views.autenticar_administrador')
    @patch('ventas.api.views.Ventas.objects.select_for_update')
    def test_anular_venta_ya_anulada_devuelve_409(
        self,
        select_for_update,
        autenticar,
    ):
        autenticar.return_value = SimpleNamespace(username='admin')
        select_for_update.return_value.filter.return_value.first.return_value = (
            SimpleNamespace(anulada=True, estado=True)
        )

        with patch('ventas.api.views.transaction.atomic', nullcontext):
            response = self.client.post(
                '/api/ventas/1/anular/',
                DATOS_ANULACION,
                format='json',
            )

        self.assertEqual(response.status_code, 409)

    @patch('ventas.api.views.autenticar_administrador')
    @patch('ventas.api.views.Ventas.objects.select_for_update')
    def test_no_se_anula_un_ticket_pendiente(
        self,
        select_for_update,
        autenticar,
    ):
        autenticar.return_value = SimpleNamespace(username='admin')
        select_for_update.return_value.filter.return_value.first.return_value = (
            SimpleNamespace(anulada=False, estado=False)
        )

        with patch('ventas.api.views.transaction.atomic', nullcontext):
            response = self.client.post(
                '/api/ventas/1/anular/',
                DATOS_ANULACION,
                format='json',
            )

        self.assertEqual(response.status_code, 409)

    @patch('ventas.api.views.VentaSerializer')
    @patch('ventas.api.views.DetallesProductos.objects')
    @patch('ventas.api.views.MovimientosCajas.objects')
    @patch('ventas.api.views.Ventas.objects.select_for_update')
    @patch('ventas.api.views.autenticar_administrador')
    def test_administrador_anula_la_venta_y_queda_registrado(
        self,
        autenticar,
        select_for_update,
        movimientos,
        _detalles,
        serializador,
    ):
        autenticar.return_value = SimpleNamespace(
            get_username=lambda: 'admin'
        )
        venta = SimpleNamespace(
            pk=1,
            anulada=False,
            estado=True,
            save=Mock(),
        )
        select_for_update.return_value.filter.return_value.first.return_value = (
            venta
        )
        movimientos.select_related.return_value.filter.return_value.order_by.return_value.first.return_value = (
            SimpleNamespace(
                total=Decimal('100.00'),
                metodo_pago='efectivo',
                id_caja=SimpleNamespace(fecha_cierre=None),
            )
        )
        serializador.return_value.data = {}

        with patch('ventas.api.views.transaction.atomic', nullcontext):
            response = self.client.post(
                '/api/ventas/1/anular/',
                DATOS_ANULACION,
                format='json',
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(venta.anulada)
        self.assertEqual(venta.anulada_por, 'admin')
        self.assertEqual(
            venta.motivo_anulacion, DATOS_ANULACION['motivo']
        )


class AutenticarAdministradorTests(SimpleTestCase):
    def _usuario(self, *, es_admin=True, superuser=False, clave_valida=True):
        return SimpleNamespace(
            is_superuser=superuser,
            check_password=lambda clave: clave_valida and clave == 'clave',
            groups=SimpleNamespace(
                filter=lambda **kw: SimpleNamespace(exists=lambda: es_admin)
            ),
        )

    def _autenticar(self, usuario, contrasena='clave'):
        with patch('ventas.api.views.get_user_model') as modelo:
            modelo.return_value.objects.filter.return_value.first.return_value = (
                usuario
            )
            return autenticar_administrador('admin', contrasena)

    def test_acepta_credenciales_de_administrador(self):
        usuario = self._usuario()

        self.assertIs(self._autenticar(usuario), usuario)

    def test_acepta_superusuario(self):
        usuario = self._usuario(es_admin=False, superuser=True)

        self.assertIs(self._autenticar(usuario), usuario)

    def test_rechaza_credenciales_de_cajero(self):
        usuario = self._usuario(es_admin=False)

        with self.assertRaises(PermissionDenied):
            self._autenticar(usuario)

    def test_rechaza_contrasena_incorrecta(self):
        usuario = self._usuario(clave_valida=False)

        with self.assertRaises(PermissionDenied):
            self._autenticar(usuario, contrasena='otra')

    def test_rechaza_usuario_inexistente(self):
        with self.assertRaises(PermissionDenied):
            self._autenticar(None)


class CancelarVentaTests(VentasApiBaseTests):
    def test_cancelar_exige_motivo(self):
        response = self.client.post(
            '/api/ventas/1/cancelar/',
            {},
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('motivo', response.data)

    @patch('ventas.api.views.Cajas.objects.select_related')
    @patch('ventas.api.views.Ventas.objects.select_for_update')
    def test_cancelar_sin_caja_abierta_devuelve_409(
        self,
        select_for_update,
        select_related,
    ):
        select_for_update.return_value.filter.return_value.first.return_value = (
            SimpleNamespace(anulada=False, estado=False)
        )
        select_related.return_value.filter.return_value.order_by.return_value.first.return_value = None

        with patch('ventas.api.views.transaction.atomic', nullcontext):
            response = self.client.post(
                '/api/ventas/1/cancelar/',
                {'motivo': 'Ticket duplicado en el mostrador'},
                format='json',
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['detail'], 'No hay una caja abierta.')


class PrecioProductoTests(SimpleTestCase):
    def _producto(self, precio_venta):
        return SimpleNamespace(
            pk=5,
            nombre='Pomada',
            estado=True,
            stock_actual=10,
            precio_venta=precio_venta,
            id_descuento=None,
        )

    def test_cajero_ignora_el_precio_manual_y_usa_el_configurado(self):
        producto = self._producto(Decimal('25.00'))

        with patch(
            'ventas.api.views.Productos.objects.get', return_value=producto
        ):
            lineas = VentasViewSet()._preparar_productos(
                [{
                    'id_producto': 5,
                    'cantidad': 1,
                    'precio_unitario': Decimal('1.00'),
                }],
                permitir_precio_manual=False,
            )

        self.assertEqual(lineas[0][2], Decimal('25.00'))

    def test_administrador_puede_imponer_el_precio_manual(self):
        producto = self._producto(Decimal('25.00'))

        with patch(
            'ventas.api.views.Productos.objects.get', return_value=producto
        ):
            lineas = VentasViewSet()._preparar_productos(
                [{
                    'id_producto': 5,
                    'cantidad': 1,
                    'precio_unitario': Decimal('12.00'),
                }],
                permitir_precio_manual=True,
            )

        self.assertEqual(lineas[0][2], Decimal('12.00'))

    def test_sin_precio_configurado_el_cajero_recibe_mensaje_del_admin(self):
        producto = self._producto(None)
        detalles = SimpleNamespace(
            filter=lambda **kw: SimpleNamespace(
                order_by=lambda *a: SimpleNamespace(
                    values_list=lambda *b, **c: SimpleNamespace(first=lambda: None)
                )
            )
        )

        with (
            patch('ventas.api.views.Productos.objects.get', return_value=producto),
            patch('ventas.api.views.DetallesProductos.objects', detalles),
        ):
            with self.assertRaises(ValidationError) as contexto:
                VentasViewSet()._preparar_productos(
                    [{'id_producto': 5, 'cantidad': 1}],
                    permitir_precio_manual=False,
                )

        self.assertIn(
            'El administrador debe configurarlo',
            str(contexto.exception.detail['productos']),
        )

    def test_es_administrador_detecta_el_grupo(self):
        usuario = SimpleNamespace(
            is_superuser=False,
            groups=SimpleNamespace(
                filter=lambda **kw: SimpleNamespace(
                    exists=lambda: kw.get('name') == 'Administrador'
                )
            ),
        )

        self.assertTrue(es_administrador(usuario))

    def test_es_administrador_es_falso_para_cajero(self):
        usuario = SimpleNamespace(
            is_superuser=False,
            groups=SimpleNamespace(
                filter=lambda **kw: SimpleNamespace(exists=lambda: False)
            ),
        )

        self.assertFalse(es_administrador(usuario))
