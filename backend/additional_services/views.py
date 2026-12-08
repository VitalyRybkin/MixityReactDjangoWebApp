"""Authenticated, permission-checked CRUD and filters for additional services."""

from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q, QuerySet
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter
from rest_framework import generics, serializers, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import DjangoModelPermissions, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from core.openapi import (
    ERRORS_DETAIL_WRITE,
    ERRORS_FILTERED_DETAIL,
    ERRORS_FILTERED_READ,
    ERRORS_WRITE,
)
from core.openapi.base_views import (
    BaseListAPIView,
    BaseListCreateAPIView,
    BaseRetrieveUpdateDestroyAPIView,
)
from logistic.models import Carrier

from .filters import filter_additional_services
from .models import AdditionalServiceItem, AdditionalServiceRequest, TransportService
from .parsers import REQUEST_PARSERS
from .permissions import (
    AdditionalServiceCarrierOptionsPermission,
    AdditionalServicesExportPermission,
    TransportServiceCatalogPermission,
)
from .serializers import (
    AdditionalServiceExportSerializer,
    AdditionalServiceReadSerializer,
    AdditionalServiceWriteSerializer,
    CarrierOptionSerializer,
    TransportServiceCatalogSerializer,
)


class ViewModelPermissions(DjangoModelPermissions):
    """DRF's default DjangoModelPermissions does not check view permissions on GET."""

    perms_map = {
        "GET": ["%(app_label)s.view_%(model_name)s"],
        "OPTIONS": ["%(app_label)s.view_%(model_name)s"],
        "HEAD": ["%(app_label)s.view_%(model_name)s"],
        "POST": ["%(app_label)s.add_%(model_name)s"],
        "PUT": ["%(app_label)s.change_%(model_name)s"],
        "PATCH": ["%(app_label)s.change_%(model_name)s"],
        "DELETE": ["%(app_label)s.delete_%(model_name)s"],
    }


class AdditionalServicesPagination(PageNumberPagination):
    """Paginate service requests with a client-adjustable page size."""

    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


SCHEMA_TAGS = ["Additional Services"]
COMMON_PARAMETERS = [
    OpenApiParameter(
        "direction",
        OpenApiTypes.STR,
        description="delivery, return, site_work; comma-separated or repeated",
    ),
    OpenApiParameter(
        "item_name",
        OpenApiTypes.STR,
        description="Case-insensitive substring of item name",
    ),
    OpenApiParameter("customer_id", OpenApiTypes.INT),
    OpenApiParameter("object_id", OpenApiTypes.INT),
    OpenApiParameter("rental_contract_id", OpenApiTypes.INT),
    OpenApiParameter("carrier_id", OpenApiTypes.INT),
    OpenApiParameter("date_from", OpenApiTypes.DATE),
    OpenApiParameter("date_to", OpenApiTypes.DATE),
    OpenApiParameter("status", OpenApiTypes.STR),
]


def _transport_requests() -> QuerySet[AdditionalServiceRequest]:
    """Keep historical repair-company requests and specialist rows out of transport CRUD."""
    legacy_items = AdditionalServiceItem.objects.filter(
        request_id=OuterRef("pk")
    ).filter(
        ~Q(category=AdditionalServiceItem.Category.TRANSPORT) | Q(service__isnull=False)
    )
    return (
        AdditionalServiceRequest.objects.filter(carrier__isnull=False)
        .filter(~Exists(legacy_items))
        .select_related(
            "construction_object",
            "construction_object__customer",
            "rental_contract",
            "carrier",
        )
        .prefetch_related("items")
    )


class FilteredAdditionalServicesView(generics.GenericAPIView[AdditionalServiceRequest]):
    """Load and filter carrier transport requests for the REST endpoints."""

    queryset = _transport_requests()
    parser_classes = REQUEST_PARSERS

    def get_queryset(self) -> QuerySet[AdditionalServiceRequest]:
        """Return filtered requests with their related records and items loaded."""
        return filter_additional_services(
            super().get_queryset(), self.request.query_params
        ).order_by("-service_date", "-id")


class AdditionalServiceListCreateAPIView(
    FilteredAdditionalServicesView, BaseListCreateAPIView
):
    """List and create additional service requests."""

    permission_classes = (IsAuthenticated, ViewModelPermissions)
    pagination_class = AdditionalServicesPagination

    resource_name = "AdditionalServiceRequest"
    schema_tags = SCHEMA_TAGS
    schema_read_errors = ERRORS_FILTERED_DETAIL
    schema_write_errors = ERRORS_WRITE
    query_parameters = COMMON_PARAMETERS
    read_serializer_class = AdditionalServiceReadSerializer
    write_serializer_class = AdditionalServiceWriteSerializer

    def get_serializer_class(
        self,
    ) -> type[AdditionalServiceReadSerializer] | type[AdditionalServiceWriteSerializer]:
        """Choose the serializer for the current HTTP method."""
        if self.request.method == "POST":
            return self.write_serializer_class
        return self.read_serializer_class

    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Create a request and return its saved specification and totals."""
        write = self.write_serializer_class(
            data=request.data, context=self.get_serializer_context()
        )
        write.is_valid(raise_exception=True)
        instance = write.save()
        instance = _read_instance(instance.pk)
        return Response(
            self.read_serializer_class(
                instance, context=self.get_serializer_context()
            ).data,
            status=status.HTTP_201_CREATED,
        )


class AdditionalServiceDetailAPIView(
    FilteredAdditionalServicesView, BaseRetrieveUpdateDestroyAPIView
):
    """Retrieve, update or delete an additional service request."""

    permission_classes = (IsAuthenticated, ViewModelPermissions)

    resource_name = "AdditionalServiceRequest"
    schema_tags = SCHEMA_TAGS
    schema_read_errors = ERRORS_FILTERED_DETAIL
    schema_write_errors = ERRORS_DETAIL_WRITE
    schema_include_put = True
    schema_hard_delete = True
    read_serializer_class = AdditionalServiceReadSerializer
    write_serializer_class = AdditionalServiceWriteSerializer

    def get_serializer_class(
        self,
    ) -> type[AdditionalServiceReadSerializer] | type[AdditionalServiceWriteSerializer]:
        """Choose the serializer for the current HTTP method."""
        if self.request.method in ("PUT", "PATCH"):
            return self.write_serializer_class
        return self.read_serializer_class

    def put(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Apply a full update and return the saved request."""
        return self._write(request, partial=False)

    def patch(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Apply a partial update and return the saved request."""
        return self._write(request, partial=True)

    def _write(self, request: Request, partial: bool) -> Response:
        """Validate an update and serialize the freshly saved request."""
        instance = self.get_object()
        write = self.write_serializer_class(
            instance,
            data=request.data,
            partial=partial,
            context=self.get_serializer_context(),
        )
        write.is_valid(raise_exception=True)
        instance = write.save()
        instance = _read_instance(instance.pk)
        return Response(
            self.read_serializer_class(
                instance, context=self.get_serializer_context()
            ).data
        )


def _read_instance(pk: int) -> AdditionalServiceRequest:
    """Reload a saved request and its specification by primary key."""
    return _transport_requests().get(pk=pk)


class AdditionalServiceExportView(FilteredAdditionalServicesView, BaseListAPIView):
    """Export all matching additional service requests."""

    resource_name = "AdditionalServiceRequests"
    schema_tags = SCHEMA_TAGS
    schema_parameters = COMMON_PARAMETERS
    schema_read_errors = ERRORS_FILTERED_READ
    read_serializer_class = AdditionalServiceExportSerializer
    serializer_class = read_serializer_class
    pagination_class = None

    permission_classes = (IsAuthenticated, AdditionalServicesExportPermission)

    def get_error_serializer(self) -> AdditionalServiceReadSerializer:
        """Use the list endpoint's field labels for filter validation errors."""
        return AdditionalServiceReadSerializer(context=self.get_serializer_context())

    def get_queryset(self) -> QuerySet[AdditionalServiceRequest]:
        """Retain the export's descending ID order."""
        return super().get_queryset().order_by("-id")


class AdditionalServiceCarrierOptionsAPIView(BaseListAPIView):
    """Return a list of carriers that can be used to deliver additional services."""

    queryset = Carrier.objects.order_by("name", "pk").filter(is_active=True)

    serializer_class = CarrierOptionSerializer
    read_serializer_class = CarrierOptionSerializer

    permission_classes = (
        IsAuthenticated,
        AdditionalServiceCarrierOptionsPermission,
    )

    pagination_class = None

    resource_name = "AdditionalServiceCarrierOptions"
    schema_tags = SCHEMA_TAGS
    schema_read_errors = ERRORS_FILTERED_READ


class TransportServiceListCreateAPIView(BaseListCreateAPIView):
    """List active transport services and create catalog entries."""

    queryset = TransportService.objects.filter(is_active=True).order_by("name", "id")
    serializer_class = TransportServiceCatalogSerializer
    read_serializer_class = TransportServiceCatalogSerializer
    write_serializer_class = TransportServiceCatalogSerializer
    pagination_class = None

    permission_classes = (IsAuthenticated, TransportServiceCatalogPermission)

    resource_name = "TransportService"
    schema_tags = SCHEMA_TAGS
    schema_read_errors = ERRORS_FILTERED_READ
    schema_write_errors = ERRORS_WRITE

    def perform_create(self, serializer: serializers.BaseSerializer) -> None:
        """Convert a concurrent duplicate-name insert into a validation error."""
        try:
            with transaction.atomic():
                serializer.save()
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {
                    "name": ["Такая транспортная услуга уже есть в справочнике."],
                }
            ) from exc
