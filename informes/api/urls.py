from django.urls import path

from informes.api.views import InformeAPIView, InformePDFAPIView

urlpatterns = [
    path('informes/pdf/', InformePDFAPIView.as_view(), name='informes-pdf'),
    path('informes/', InformeAPIView.as_view(), name='informes'),
]
