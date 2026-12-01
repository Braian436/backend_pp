from django.urls import path
from rest_framework.routers import DefaultRouter

from turnos.api.view import (
    ClientelaAPIView,
    ClientesViewSet,
    DisponibilidadTurnosAPIView,
    ReservarTurnoAPIView,
    TurnosExpressViewSet,
    TurnosViewSet,
)

router = DefaultRouter()
router.register('clientes', ClientesViewSet, basename='clientes')
router.register('turnos', TurnosViewSet, basename='turnos')
router.register('turnos-express', TurnosExpressViewSet, basename='turnos-express')

urlpatterns = [
    path(
        'turnos/disponibilidad/',
        DisponibilidadTurnosAPIView.as_view(),
        name='turnos-disponibilidad',
    ),
    path(
        'turnos/reservas/',
        ReservarTurnoAPIView.as_view(),
        name='turnos-reserva',
    ),
    path(
        'turnos/clientela/',
        ClientelaAPIView.as_view(),
        name='turnos-clientela',
    ),
    *router.urls,
]
