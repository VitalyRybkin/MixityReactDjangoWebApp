from django.urls import path

from .routes import AdditionalServicesRoutes
from .views import (
    AdditionalServiceCarrierOptionsAPIView,
    AdditionalServiceDetailAPIView,
    AdditionalServiceExportView,
    AdditionalServiceListCreateAPIView,
    TransportServiceListCreateAPIView,
)

app_name = "additional_services"

urlpatterns = [
    path(
        AdditionalServicesRoutes.TRANSPORT_SERVICES.path,
        TransportServiceListCreateAPIView.as_view(),
        name=AdditionalServicesRoutes.TRANSPORT_SERVICES.name,
    ),
    path(
        AdditionalServicesRoutes.CARRIERS.path,
        AdditionalServiceCarrierOptionsAPIView.as_view(),
        name=AdditionalServicesRoutes.CARRIERS.name,
    ),
    path(
        AdditionalServicesRoutes.LIST_CREATE.path,
        AdditionalServiceListCreateAPIView.as_view(),
        name=AdditionalServicesRoutes.LIST_CREATE.name,
    ),
    path(
        AdditionalServicesRoutes.DETAIL.path,
        AdditionalServiceDetailAPIView.as_view(),
        name=AdditionalServicesRoutes.DETAIL.name,
    ),
    path(
        AdditionalServicesRoutes.EXPORT.path,
        AdditionalServiceExportView.as_view(),
        name=AdditionalServicesRoutes.EXPORT.name,
    ),
]
