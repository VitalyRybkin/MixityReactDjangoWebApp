"""Authenticated, permission-checked CRUD and filters for additional services."""

from decimal import Decimal
from typing import Any

from django.db.models import DecimalField, F, OuterRef, QuerySet, Subquery, Sum
from django.db.models.functions import Coalesce
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter
from rest_framework import generics, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import DjangoModelPermissions, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from core.openapi import (
    ERRORS_DETAIL_WRITE,
    ERRORS_FILTERED_DETAIL,
    ERRORS_READ,
    ERRORS_WRITE,
)
from core.openapi.base_views import (
    BaseListAPIView,
    BaseListCreateAPIView,
    BaseRetrieveUpdateDestroyAPIView,
)

from .filters import filter_additional_services
from .models import AdditionalServiceItem, AdditionalServiceRequest
from .permissions import AdditionalServicesExportPermission
from .serializers import (
    AdditionalServiceExportSerializer,
    AdditionalServiceReadSerializer,
    AdditionalServiceWriteSerializer,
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
        "provider_type", OpenApiTypes.STR, description="carrier, repair_company"
    ),
    OpenApiParameter(
        "service_type",
        OpenApiTypes.STR,
        description="Exact pair, e.g. site_work_repair_company",
    ),
    OpenApiParameter(
        "composition",
        OpenApiTypes.STR,
        description="transport_only, specialist_only, both",
    ),
    OpenApiParameter(
        "item_category", OpenApiTypes.STR, description="transport or specialist"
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
    OpenApiParameter("repair_company_id", OpenApiTypes.INT),
    OpenApiParameter("date_from", OpenApiTypes.DATE),
    OpenApiParameter("date_to", OpenApiTypes.DATE),
    OpenApiParameter("status", OpenApiTypes.STR),
]


class FilteredAdditionalServicesView(generics.GenericAPIView[AdditionalServiceRequest]):
    """Load and filter service requests for the REST endpoints."""

    queryset = AdditionalServiceRequest.objects.all()

    def get_queryset(self) -> QuerySet[AdditionalServiceRequest]:
        """Return filtered requests with their related records and items loaded."""
        base = AdditionalServiceRequest.objects.select_related(
            "construction_object",
            "construction_object__customer",
            "rental_contract",
            "carrier",
            "repair_company",
        ).prefetch_related("items")
        return filter_additional_services(base, self.request.query_params).order_by(
            "-service_date", "-id"
        )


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
    return (
        AdditionalServiceRequest.objects.select_related(
            "construction_object",
            "construction_object__customer",
            "rental_contract",
            "carrier",
            "repair_company",
        )
        .prefetch_related("items")
        .get(pk=pk)
    )


class AdditionalServiceExportView(BaseListAPIView):
    """Export additional service requests."""

    resource_name = "additional_service_requests"
    schema_tags = SCHEMA_TAGS
    read_serializer_class = AdditionalServiceExportSerializer

    serializer_class = AdditionalServiceExportSerializer
    schema_parameters = COMMON_PARAMETERS

    errors_read = ERRORS_READ

    permission_classes = [
        IsAuthenticated,
        AdditionalServicesExportPermission,
    ]

    def get_queryset(self) -> QuerySet:
        base_items_qs = AdditionalServiceItem.objects.filter(
            request_id=OuterRef("pk")
        ).values("request_id")

        cost_subquery = base_items_qs.annotate(
            total=Sum(F("quantity") * F("cost_per_unit"))
        ).values("total")

        rebill_subquery = base_items_qs.annotate(total=Sum("rebill_amount")).values(
            "total"
        )

        decimal_field = DecimalField(max_digits=12, decimal_places=2)

        queryset = AdditionalServiceRequest._default_manager.select_related(
            "construction_object",
            "construction_object__customer",
            "carrier",
            "repair_company",
        ).annotate(
            additional_service_sum=Coalesce(
                Subquery(cost_subquery),
                Decimal("0.00"),
                output_field=decimal_field,
            ),
            additional_service_rebill_sum=Coalesce(
                Subquery(rebill_subquery),
                Decimal("0.00"),
                output_field=decimal_field,
            ),
        )

        params = self.request.query_params

        if date_from := params.get("date_from"):
            queryset = queryset.filter(service_date__gte=date_from)

        if date_to := params.get("date_to"):
            queryset = queryset.filter(service_date__lte=date_to)

        if service_status := params.get("status"):
            queryset = queryset.filter(status=service_status)

        if customer_id := params.get("customer_id"):
            queryset = queryset.filter(construction_object__customer_id=customer_id)

        if object_id := params.get("object_id"):
            queryset = queryset.filter(construction_object_id=int(object_id))

        if repair_company_id := params.get("repair_company_id"):
            queryset = queryset.filter(repair_company_id=int(repair_company_id))

        if carrier_id := params.get("carrier_id"):
            queryset = queryset.filter(carrier_id=int(carrier_id))

        if direction := params.get("direction"):
            queryset = queryset.filter(direction=direction)

        return queryset.order_by("-id")
