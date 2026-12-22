from decimal import Decimal
from typing import Any, Protocol

from django.db import transaction
from django.db.models import (
    DecimalField,
    Exists,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
)
from django.db.models.functions import Coalesce
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from core.openapi import ERRORS_DETAIL, ERRORS_DETAIL_WRITE
from core.openapi.base_views import (
    BaseListAPIView,
    BaseListCreateAPIView,
    BaseRetrieveUpdateDestroyAPIView,
)
from repairs.models.repair_request import (
    RepairPart,
    RepairRequest,
    RepairService,
    RepairSpecification,
)
from repairs.permissions import RepairRequestExportPermission
from repairs.serializers.repair_request_serializers import (
    RepairRequestExportReadSerializer,
    RepairRequestListSerializer,
    RepairRequestReadSerializer,
    RepairRequestWriteSerializer,
)
from repairs.serializers.repair_specification_serializer import (
    PartItemSerializer,
    ServiceItemSerializer,
)


class RepairRequestViewProtocol(Protocol):
    request: Request
    ordering: str
    include_rebillable: bool


def with_specification_totals(
    queryset: QuerySet[RepairRequest], *, breakdown: bool = False
) -> QuerySet[RepairRequest]:
    expense = F("quantity") * F("price_per_item")
    totals = (
        RepairSpecification._default_manager.filter(repair_request_id=OuterRef("pk"))
        .values("repair_request_id")
        .annotate(
            expenses=Sum(expense),
            reimbursement=Sum("rebill_amount", filter=Q(is_rebillable=True)),
        )
    )

    def subtotal(field: str) -> Coalesce:
        return Coalesce(
            Subquery(totals.values(field)),
            Decimal("0.00"),
            output_field=DecimalField(),
        )

    if breakdown:
        totals = totals.annotate(
            parts=Sum(expense, filter=Q(service_id__isnull=True)),
            services=Sum(expense, filter=Q(service_id__isnull=False)),
        )
        queryset = queryset.annotate(
            parts_sum=subtotal("parts"), services_sum=subtotal("services")
        )
    return queryset.annotate(
        request_sum=subtotal("expenses"),
        rebillable_sum=subtotal("reimbursement"),
    )


class RepairRequestQuerySetMixin:
    ordering = "-id"
    include_rebillable = False

    filter_parameters = [
        OpenApiParameter("date_from", OpenApiTypes.DATE, OpenApiParameter.QUERY),
        OpenApiParameter("date_to", OpenApiTypes.DATE, OpenApiParameter.QUERY),
        OpenApiParameter("status", OpenApiTypes.STR, OpenApiParameter.QUERY),
        OpenApiParameter("location", OpenApiTypes.STR, OpenApiParameter.QUERY),
        OpenApiParameter(
            "logistics_type",
            OpenApiTypes.STR,
            OpenApiParameter.QUERY,
            enum=[*RepairRequest.LogisticsType.values, "null"],
            description=(
                "Filter by delivery, pickup, or replacement. Use the literal 'null' for regular "
                "repairs at the site or workshop. Omit to include all request types."
            ),
        ),
        OpenApiParameter("customer_id", OpenApiTypes.INT, OpenApiParameter.QUERY),
        OpenApiParameter("object_id", OpenApiTypes.INT, OpenApiParameter.QUERY),
        OpenApiParameter(
            "repair_company_id",
            OpenApiTypes.INT,
            OpenApiParameter.QUERY,
        ),
    ]

    def get_queryset(self: RepairRequestViewProtocol) -> QuerySet[RepairRequest]:
        queryset = with_specification_totals(
            RepairRequest._default_manager.select_related(
                "repair_company",
                "construction_object",
                "construction_object__customer",
                "rental_contract",
            ),
            breakdown=self.include_rebillable,
        )

        if self.include_rebillable:
            queryset = queryset.annotate(
                has_rebillable_items=Exists(
                    RepairSpecification._default_manager.filter(
                        repair_request_id=OuterRef("pk"),
                        is_rebillable=True,
                    )
                )
            )

        params = self.request.query_params

        if date_from := params.get("date_from"):
            queryset = queryset.filter(request_date__gte=date_from)

        if date_to := params.get("date_to"):
            queryset = queryset.filter(request_date__lte=date_to)

        if request_status := params.get("status"):
            queryset = queryset.filter(status=request_status)

        if location := params.get("location"):
            queryset = queryset.filter(location=location)

        if logistics_type := params.get("logistics_type"):
            queryset = queryset.filter(
                logistics_type=None if logistics_type == "null" else logistics_type
            )

        if customer_id := params.get("customer_id"):
            queryset = queryset.filter(construction_object__customer_id=customer_id)

        if object_id := params.get("object_id"):
            queryset = queryset.filter(construction_object_id=int(object_id))

        if repair_company_id := params.get("repair_company_id"):
            queryset = queryset.filter(repair_company_id=int(repair_company_id))

        return queryset.order_by(self.ordering, "-id")


class CustomPagination(PageNumberPagination):
    """
    Custom pagination class for RepairRequestListAPIView.
    """

    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


class RepairRequestListAPIView(RepairRequestQuerySetMixin, BaseListCreateAPIView):
    """
    API view for listing and creating RepairRequests.
    """

    resource_name = "RepairRequests"
    schema_tags = ["Repair Request"]

    read_serializer_class = RepairRequestListSerializer
    write_serializer_class = RepairRequestWriteSerializer
    pagination_class = CustomPagination

    ordering = "-request_date"
    include_rebillable = True

    query_parameters = RepairRequestQuerySetMixin.filter_parameters
    queryset = RepairRequest._default_manager.all()

    schema_read_errors = ERRORS_DETAIL
    errors_write = ERRORS_DETAIL_WRITE

    def get_serializer_class(self) -> Any:
        if self.request.method == "POST":
            return self.write_serializer_class
        return self.read_serializer_class

    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        paginator = self.pagination_class()
        result_page = paginator.paginate_queryset(
            self.get_queryset().prefetch_related("closing_files"),
            request,
            view=self,
        )
        serializer = self.read_serializer_class(
            result_page, many=True, context={"request": request}
        )
        return paginator.get_paginated_response(serializer.data)


class RepairRequestRetrieveUpdateDestroyAPIView(
    BaseRetrieveUpdateDestroyAPIView,
):
    """
    API view for retrieving, updating, and deleting a RepairRequest.
    """

    resource_name = "RepairRequest"
    schema_tags = ["Repair Request"]

    read_serializer_class = RepairRequestReadSerializer
    write_serializer_class = RepairRequestWriteSerializer
    schema_include_put = True

    serializer_class = RepairRequestWriteSerializer

    errors_read = ERRORS_DETAIL
    errors_write = ERRORS_DETAIL_WRITE

    queryset = RepairRequest._default_manager.select_related(
        "construction_object",
        "construction_object__customer",
        "rental_contract",
        "created_by",
        "repair_company",
        "agreement_claimant",
    ).prefetch_related(
        "closing_files",
        "request_files",
        "specifications__service",
        "specifications__part",
    )

    def get_serializer_class(
        self,
    ) -> type[RepairRequestWriteSerializer | RepairRequestReadSerializer]:
        if self.request.method in ("PUT", "PATCH", "DELETE"):
            return self.write_serializer_class
        return self.read_serializer_class

    def get_queryset(self) -> QuerySet[RepairRequest]:
        queryset = super().get_queryset()
        if self.request.method in ("PUT", "PATCH", "DELETE"):
            return queryset.select_for_update(of=("self",))
        return queryset

    @transaction.atomic
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # Validate against the same locked row that agreement generation uses.
        return super().update(request, *args, **kwargs)

    @transaction.atomic
    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        instance = self.get_object()
        serializer = self.write_serializer_class(
            instance, context=self.get_serializer_context()
        )
        serializer.destroy(instance)
        return Response(status=status.HTTP_204_NO_CONTENT)


class RepairPartsListAPIView(BaseListCreateAPIView):
    """
    API view for listing and creating RepairParts.
    """

    resource_name = "RepairParts"
    schema_tags = ["Repair Specification"]

    queryset = RepairPart._default_manager.all()
    read_serializer_class = PartItemSerializer
    write_serializer_class = PartItemSerializer

    serializer_class = PartItemSerializer


class RepairPartsRetrieveUpdateDestroyAPIView(BaseRetrieveUpdateDestroyAPIView):
    """
    API view for retrieving, updating, and deleting a RepairPart.
    """

    resource_name = "RepairPart"
    schema_tags = ["Repair Specification"]

    queryset = RepairPart._default_manager.all()
    read_serializer_class = PartItemSerializer
    write_serializer_class = PartItemSerializer

    serializer_class = PartItemSerializer


class RepairServicesListAPIView(BaseListCreateAPIView):
    """
    API view for listing and creating RepairServices.
    """

    resource_name = "RepairServices"
    schema_tags = ["Repair Specification"]

    queryset = RepairService._default_manager.filter(is_additional=False)
    read_serializer_class = ServiceItemSerializer
    write_serializer_class = ServiceItemSerializer

    serializer_class = ServiceItemSerializer


class RepairServicesRetrieveUpdateDestroyAPIView(BaseRetrieveUpdateDestroyAPIView):
    """
    API view for retrieving, updating, and deleting a RepairService.
    """

    resource_name = "RepairService"
    schema_tags = ["Repair Specification"]

    queryset = RepairService._default_manager.all()
    read_serializer_class = ServiceItemSerializer
    write_serializer_class = ServiceItemSerializer

    serializer_class = ServiceItemSerializer


class RepairRequestsExportAPIView(RepairRequestQuerySetMixin, BaseListAPIView):
    """
    API view for exporting RepairRequests.
    """

    resource_name = "RepairRequests"
    schema_tags = ["Requests Export"]

    read_serializer_class = RepairRequestExportReadSerializer
    ordering = "-request_date"

    schema_parameters = RepairRequestQuerySetMixin.filter_parameters

    errors_read = ERRORS_DETAIL
    errors_write = ERRORS_DETAIL_WRITE

    serializer_class = RepairRequestExportReadSerializer

    permission_classes = [
        IsAuthenticated,
        RepairRequestExportPermission,
    ]
