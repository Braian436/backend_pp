from contextlib import nullcontext
from datetime import time
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIClient


class GruposFalsos:
    def __init__(self, nombres):
        self.nombres = set(nombres)

    def filter(self, **kwargs):
        presente = kwargs.get('name') in self.nombres
        return SimpleNamespace(exists=lambda: presente)


def usuario_con_grupos(*nombres):
    return SimpleNamespace(
        is_authenticated=True,
        is_superuser=False,
        groups=GruposFalsos(nombres),
    )


DATOS_APERTURA = {
    'usuario': 'cajero',
    'contrasena': 'clave',
    'saldo_inicial': Decimal('100.00'),
}


class AbrirCajaAsistenciaTests(SimpleTestCase):
    def _cliente(self, usuario):
        cliente = APIClient()
        cliente.force_authenticate(user=usuario)
        return cliente

    def _abrir(self, usuario, ya_registrada=False):
        cliente = self._cliente(usuario)
        caja = SimpleNamespace(id_caja=10)

        with (
            patch('cajas.api.views.transaction.atomic', nullcontext),
            patch('cajas.api.views.AbrirCajaSerializer') as serializador,
            patch('cajas.api.views.autenticar_cajero') as autenticar,
            patch('cajas.api.views.Cajas.objects') as cajas,
            patch('cajas.api.views.MovimientosCajas.objects') as movimientos,
            patch('cajas.api.views.RegistrosAsistencias.objects') as asistencias,
            patch('cajas.api.views.CajasSerializer') as salida,
        ):
            serializador.return_value.is_valid.return_value = True
            serializador.return_value.validated_data = DATOS_APERTURA
            autenticar.return_value = SimpleNamespace(pk=1)
            cajas.filter.return_value.exists.return_value = False
            cajas.create.return_value = caja
            asistencias.filter.return_value.exists.return_value = ya_registrada
            salida.return_value.data = {'id_caja': 10}

            response = cliente.post(
                '/api/cajas/abrir/', DATOS_APERTURA, format='json'
            )

        return response, asistencias

    def test_abrir_caja_como_cajero_registra_asistencia(self):
        response, asistencias = self._abrir(usuario_con_grupos('Cajero'))

        self.assertEqual(response.status_code, 201)
        asistencias.create.assert_called_once()
        datos = asistencias.create.call_args.kwargs
        self.assertEqual(datos['id_empleado'].pk, 1)
        self.assertEqual(datos['estado'], 'presente')
        self.assertIsInstance(datos['hora_entrada'], time)

    def test_abrir_caja_como_administrador_no_registra_asistencia(self):
        response, asistencias = self._abrir(usuario_con_grupos('Administrador'))

        self.assertEqual(response.status_code, 201)
        asistencias.create.assert_not_called()

    def test_no_duplica_la_asistencia_del_dia(self):
        response, asistencias = self._abrir(
            usuario_con_grupos('Cajero'), ya_registrada=True
        )

        self.assertEqual(response.status_code, 201)
        asistencias.create.assert_not_called()
