from typing import Any

from django.db import transaction
from django.db.models import Prefetch, QuerySet
from django.http import FileResponse
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer

from catalog.models import Product
from common.services.private_documents import (
    PRIVATE_DOCUMENT_MEDIA_TYPES,
    PrivateDocumentAPIViewMixin,
    private_document_response,
    private_document_write,
)
from core.api.permissions import (
    OrderUpdPermission,
    OrderViewPermission,
)
from core.openapi import (
    ERRORS_DETAIL,
    ERRORS_DETAIL_WRITE,
    ERRORS_FILTERED_DETAIL,
    ERRORS_FILTERED_READ,
)
from core.openapi.base_views import (
    BaseGenericAPIView,
    BaseListAPIView,
    BaseListCreateAPIView,
    BaseRetrieveUpdateDestroyAPIView,
)
from order.filters.order_filter import OrderFilter
from order.models import Client, ConstructionObject, Customer, Order, PackType
from order.permissions import OrderExportPermission, OrderFormAccessPermission
from order.serializers.order_serializers.create_order_serializers import (
    OrderReadSerializer,
    OrderResourcesSerializer,
    OrdersExportReadSerializer,
    OrderWriteSerializer,
)
from order.serializers.order_serializers.order_upd import (
    OrderUpdReadSerializer,
    OrderUpdSerializer,
)
from stock.models import Warehouse


class OrderResourcesAPIView(BaseGenericAPIView):
    """
    API view for fetching order-related resources.
    Provides a way to retrieve various order-related resources, such as clients, customers,

    Attributes:
        resource_name: A string representing the name of this resource.
        schema_tags: A list of strings used to tag the schema for documentation purposes.
        read_serializer_class: The serializer class for reading the data.
        serializer_class: The default serializer class for data manipulation.

    Methods:
        get(request, *args, **kwargs):
            Handles GET requests to provide the specified order-related resources.
    """

    resource_name = "Order resources"
    schema_tags = ["Order"]
    read_serializer_class = OrderResourcesSerializer

    serializer_class = OrderResourcesSerializer
    queryset = Client.objects.none()

    permission_classes = [
        IsAuthenticated,
        OrderFormAccessPermission,
    ]

    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        clients = Client.objects.active()
        customers = Customer.objects.active().prefetch_related(
            Prefetch("customer_objects", queryset=ConstructionObject.objects.active())
        )
        products = Product.objects.prefetch_related(
            "unit_config",
            "product_pallets",
        ).all()
        warehouses = Warehouse.objects.active()
        pack_types = PackType.objects.all()

        serializer = self.get_serializer(
            {
                "clients": clients,
                "customers": customers,
                "products": products,
                "warehouses": warehouses,
                "pack_types": pack_types,
            },
            context={"request": request},
        )

        return Response(serializer.data, status=status.HTTP_200_OK)


class OrderListCreateAPIView(BaseListCreateAPIView):
    """
    Handles the creation and retrieval of Order instances.
    Provides a way to create new orders and retrieve a list of existing orders based on

    Attributes:
        resource_name (str): A string representing the resource name, "Order".
        schema_tags (list): Tags for schema documentation, in this case, ["Order"].
        read_serializer_class: Serializer used for read operations.
        write_serializer_class: Serializer used for write operations.
        schema_read_errors: OpenAPI error responses for read operations.
        errors_write: Error details used for write operations.
        query_parameters: List of query parameters used for filtering the retrieved data.

    Methods:
        get_queryset: Retrieves and filters the query set of orders based on the provided query
        parameters (date range, status, or customer ID). Orders are sorted by delivery date and
        creation time.

        get_serializer_class: Returns the appropriate serializer class depending on the HTTP request
        method.
    """

    resource_name = "Order"
    schema_tags = ["Order"]
    read_serializer_class = OrderReadSerializer
    write_serializer_class = OrderWriteSerializer

    filter_backends = [
        DjangoFilterBackend,
    ]
    filterset_class = OrderFilter

    schema_read_errors = ERRORS_FILTERED_READ
    errors_write = ERRORS_DETAIL_WRITE

    query_parameters = [
        OpenApiParameter("date_from", OpenApiTypes.DATE, OpenApiParameter.QUERY),
        OpenApiParameter("date_to", OpenApiTypes.DATE, OpenApiParameter.QUERY),
        OpenApiParameter("status", OpenApiTypes.STR, OpenApiParameter.QUERY),
        OpenApiParameter("customer_id", OpenApiTypes.INT, OpenApiParameter.QUERY),
        OpenApiParameter(
            "construction_object_id", OpenApiTypes.INT, OpenApiParameter.QUERY
        ),
        OpenApiParameter("warehouse_id", OpenApiTypes.INT, OpenApiParameter.QUERY),
        OpenApiParameter("no_upd", OpenApiTypes.BOOL, OpenApiParameter.QUERY),
        OpenApiParameter("product_id", OpenApiTypes.INT, OpenApiParameter.QUERY),
        OpenApiParameter("samples", OpenApiTypes.BOOL, OpenApiParameter.QUERY),
    ]

    def get_queryset(self) -> QuerySet[Any, Any]:
        return (
            Order.objects.select_related(
                "client",
                "customer",
                "warehouse",
            )
            .prefetch_related("order_products")
            .order_by("-delivery_date", "-created_at")
        )

    def get_serializer_class(self) -> Any:
        if self.request.method == "POST":
            return self.write_serializer_class
        return self.read_serializer_class


class OrderRetrieveUpdateDestroyAPIView(BaseRetrieveUpdateDestroyAPIView):
    """
    Handles retrieval, updating, and deletion of Order objects using HTTP methods.

    Allows read, write, and delete operations on Order objects and ensures
    appropriate serializers are used based on the HTTP method of the request.

    Attributes:
        resource_name: A string representing the name of the resource, in this case, "Order".
        schema_tags: A list of strings used for tagging the API documentation, in this case ["Order"].
        read_serializer_class: The serializer class used for reading Order objects.
        write_serializer_class: The serializer class used for writing or updating Order objects.
        errors_read: The dictionary or constant defining error messages used for read operations.
        errors_write: The dictionary or constant defining error messages used for write operations.
        queryset: The queryset to retrieve Order objects, prefetched with related "delivery" data.

    Methods:
        get_serializer_class: Determines the serializer class to be used, based on the request
            method. If the method is PUT or PATCH, it returns the write_serializer_class,
            otherwise, it returns the read_serializer_class.
    """

    resource_name = "Order"
    schema_tags = ["Order"]
    read_serializer_class = OrderReadSerializer
    write_serializer_class = OrderWriteSerializer
    errors_read = ERRORS_DETAIL
    errors_write = ERRORS_DETAIL_WRITE
    queryset = Order.objects.all().prefetch_related("delivery")

    def get_serializer_class(self) -> type[OrderWriteSerializer | OrderReadSerializer]:
        if self.request.method in ("PUT", "PATCH", "DELETE"):
            return self.write_serializer_class
        return self.read_serializer_class

    def get_queryset(self) -> QuerySet[Order]:
        queryset = super().get_queryset()
        if self.request.method == "DELETE":
            # Coordinate order deletion with UPD replacement so cleanup sees
            # the current document reference.
            return queryset.select_for_update()
        return queryset

    @transaction.atomic
    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        instance = self.get_object()
        serializer = self.write_serializer_class(
            instance, context=self.get_serializer_context()
        )
        serializer.destroy(instance)
        return Response(status=status.HTTP_204_NO_CONTENT)


class OrdersExportAPIView(BaseListAPIView):
    """
    Represents a view that provides a way to download a list of orders.

    Intended to retrieve and display order-related data based on
    specified query parameters such as date range and order status.

    Attributes:
        resource_name: A string representing the name of the resource.
        schema_tags: A list of schema tags for grouping endpoints in API documentation.
        read_serializer_class: A serializer class for reading order data.
        schema_read_errors: OpenAPI error responses for the export.
        errors_write: A detailed dictionary or constant for WRITE error responses.
        schema_parameters: A list of OpenAPI parameters used to define query parameters
            expected in the API schema.
        serializer_class: Serializer class for the data that binds database models to
            API representation.
    """

    resource_name = "Orders export"
    schema_tags = ["Order"]

    read_serializer_class = OrdersExportReadSerializer

    schema_read_errors = ERRORS_FILTERED_DETAIL
    errors_write = ERRORS_DETAIL_WRITE

    permission_classes = [
        IsAuthenticated,
        OrderExportPermission,
    ]

    filter_backends = [
        DjangoFilterBackend,
    ]
    filterset_class = OrderFilter

    pagination_class = None

    schema_parameters = [
        OpenApiParameter("date_from", OpenApiTypes.DATE, OpenApiParameter.QUERY),
        OpenApiParameter("date_to", OpenApiTypes.DATE, OpenApiParameter.QUERY),
        OpenApiParameter("status", OpenApiTypes.STR, OpenApiParameter.QUERY),
        OpenApiParameter("customer_id", OpenApiTypes.INT, OpenApiParameter.QUERY),
        OpenApiParameter(
            "construction_object_id", OpenApiTypes.INT, OpenApiParameter.QUERY
        ),
        OpenApiParameter("warehouse_id", OpenApiTypes.INT, OpenApiParameter.QUERY),
    ]

    serializer_class = OrdersExportReadSerializer

    def get_queryset(self) -> QuerySet[Any, Any]:
        return Order.objects.select_related(
            "client",
            "delivery__driver",
        ).order_by("-delivery_date", "-created_at")


class OrderUpdUploadAPIView(generics.UpdateAPIView):
    queryset = Order.objects.all()
    serializer_class = OrderUpdSerializer

    permission_classes = [
        IsAuthenticated,
        OrderUpdPermission,
    ]

    http_method_names = [
        "patch",
        "options",
    ]

    @extend_schema(
        tags=["Order"],
        summary="Upload, replace, or remove an order UPD PDF",
        description=(
            "Upload PDF content with multipart/form-data. Send "
            '`{"upd_pdf": null}` as JSON to remove the current document.'
        ),
        request={
            "multipart/form-data": OrderUpdSerializer,
            "application/json": {
                "type": "object",
                "properties": {
                    "upd_pdf": {"type": "string", "nullable": True, "enum": [None]}
                },
            },
        },
        responses={200: OrderUpdReadSerializer, **ERRORS_DETAIL_WRITE},
    )
    def patch(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().patch(request, *args, **kwargs)

    def perform_update(self, serializer: BaseSerializer[Any]) -> None:
        # DRF has validated the file before this hook. Reload the current row
        # under lock so cleanup never acts on a stale file reference.
        original = serializer.instance
        assert isinstance(original, Order)
        with private_document_write() as track:
            order = get_object_or_404(
                self.get_queryset().select_for_update(), pk=original.pk
            )
            serializer.instance = order
            track(order, "upd_pdf")
            serializer.save()


class OrderUpdViewAPIView(PrivateDocumentAPIViewMixin, generics.GenericAPIView):
    queryset = Order.objects.all()
    serializer_class = OrderReadSerializer

    http_method_names = ["get", "head", "options"]

    permission_classes = [
        IsAuthenticated,
        OrderViewPermission,
    ]

    @extend_schema(
        tags=["Order"],
        summary="View or download an order UPD",
        description="HEAD returns the same headers without a response body.",
        parameters=[
            OpenApiParameter(
                "download",
                OpenApiTypes.BOOL,
                OpenApiParameter.QUERY,
                description="Download the document as an attachment.",
            ),
            OpenApiParameter(
                "Content-Disposition",
                OpenApiTypes.STR,
                OpenApiParameter.HEADER,
                response=[200],
            ),
        ],
        responses={
            **{
                (200, media_type): OpenApiTypes.BINARY
                for media_type in PRIVATE_DOCUMENT_MEDIA_TYPES
            },
            **{
                (code, "application/json"): error
                for code, error in ERRORS_DETAIL.items()
            },
        },
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> FileResponse:
        order = self.get_object()
        return private_document_response(
            order.upd_pdf,
            download=request.query_params.get("download") in ("1", "true"),
            preview_jpeg=False,
        )

    def head(self, request: Request, *args: Any, **kwargs: Any) -> FileResponse:
        response = self.get(request, *args, **kwargs)
        response.streaming_content = ()
        return response
