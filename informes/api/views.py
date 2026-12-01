from django.http import HttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from api.permissions import EsAdministrador
from informes.api.pdf import generar_pdf
from informes.api.services import construir_informe


class InformeAPIView(APIView):
    permission_classes = [EsAdministrador]

    def get(self, request):
        informe = construir_informe(
            tipo=request.query_params.get('tipo', 'ventas'),
            desde=request.query_params.get('desde'),
            hasta=request.query_params.get('hasta'),
            metodo_pago=request.query_params.get('metodo_pago', 'todos'),
        )
        return Response(informe)


class InformePDFAPIView(APIView):
    permission_classes = [EsAdministrador]

    def get(self, request):
        informe = construir_informe(
            tipo=request.query_params.get('tipo', 'ventas'),
            desde=request.query_params.get('desde'),
            hasta=request.query_params.get('hasta'),
            metodo_pago=request.query_params.get('metodo_pago', 'todos'),
        )
        pdf = generar_pdf(informe)
        respuesta = HttpResponse(pdf, content_type='application/pdf')
        respuesta['Content-Disposition'] = (
            f'attachment; filename="informe-{informe["tipo"]}-'
            f'{informe["desde"]}_{informe["hasta"]}.pdf"'
        )
        return respuesta
