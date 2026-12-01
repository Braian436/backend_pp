from rest_framework import viewsets
from rest_framework.exceptions import ValidationError

from api.permissions import AdministradorOLectura, EsAdministrador
from servicios.api.serializer import EmpleadosServiciosSerializer, ServiciosSerializer
from servicios.models import EmpleadosServicios, Servicios


def _incluir_inactivos(request):
    valor = str(request.query_params.get('include_inactive', '')).lower()
    return valor in ('1', 'true', 'yes') and EsAdministrador().has_permission(request, None)


class ServiciosViewSet(viewsets.ModelViewSet):
    queryset = Servicios.objects.all().order_by('nombre')
    serializer_class = ServiciosSerializer
    permission_classes = [AdministradorOLectura]
    pagination_class = None

    def get_queryset(self):
        queryset = super().get_queryset()
        if not _incluir_inactivos(self.request):
            es_admin = EsAdministrador().has_permission(self.request, self)
            accion_detalle = getattr(self, 'action', None) in (
                'retrieve', 'update', 'partial_update', 'destroy',
            )
            if not (es_admin and accion_detalle):
                queryset = queryset.filter(estado=True)
        id_empleado = self.request.query_params.get('id_empleado')
        if id_empleado:
            queryset = queryset.filter(
                id_servicio__in=EmpleadosServicios.objects.filter(
                    id_empleado_id=id_empleado
                ).values('id_servicio')
            )
        return queryset

    def perform_destroy(self, instance):
        raise ValidationError('Usá el estado para desactivar este servicio.')


class EmpleadosServiciosViewSet(viewsets.ModelViewSet):
    queryset = EmpleadosServicios.objects.all()
    serializer_class = EmpleadosServiciosSerializer
    permission_classes = [AdministradorOLectura]
    pagination_class = None

    def get_queryset(self):
        queryset = super().get_queryset()
        id_servicio = self.request.query_params.get('id_servicio')
        if id_servicio:
            queryset = queryset.filter(id_servicio=id_servicio)
        id_empleado = self.request.query_params.get('id_empleado')
        if id_empleado:
            queryset = queryset.filter(id_empleado_id=id_empleado)
        return queryset
