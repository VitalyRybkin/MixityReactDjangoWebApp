from typing import Any

from django.db import transaction
from django.db.models import QuerySet
from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.generics import GenericAPIView, get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer, Serializer

from common.services.private_documents import (
    PRIVATE_DOCUMENT_MEDIA_TYPES,
    PrivateDocumentAPIViewMixin,
    private_document_response,
    private_document_write,
)
from core.openapi import ERRORS_DETAIL, ERRORS_DETAIL_WRITE
from core.openapi.base_views import (
    BaseListAPIView,
    BaseListCreateAPIView,
    BaseRetrieveUpdateDestroyAPIView,
)
from repairs.models.repair_request import (
    ClosingFile,
    RepairRequest,
    RequestFile,
)
from repairs.permissions import RepairClosingFileReadPermission
from repairs.serializers.repair_file_serializers import (
    RepairClosingFileReadSerializer,
    RepairClosingFileWriteSerializer,
    RepairFilesSerializer,
    RepairRequestFileReadSerializer,
    RepairRequestFileWriteSerializer,
)


class RepairFilesListAPIView(BaseListAPIView):
    resource_name = "RepairFiles"
    schema_tags = ["Repair Request"]

    serializer_class = RepairFilesSerializer
    read_serializer_class = RepairFilesSerializer

    def get_queryset(self) -> QuerySet[RepairRequest]:
        return RepairRequest._default_manager.filter(
            pk=self.kwargs["pk"]
        ).prefetch_related(
            "request_files",
            "closing_files",
        )


class RepairRequestFileListCreateAPIView(BaseListCreateAPIView):
    resource_name = "RepairRequestFileList"
    schema_tags = ["Repair Request File"]

    serializer_class = RepairRequestFileReadSerializer
    read_serializer_class = RepairRequestFileReadSerializer
    write_serializer_class = RepairRequestFileWriteSerializer

    def get_queryset(self) -> QuerySet[RequestFile]:
        return RequestFile._default_manager.filter(
            repair_request_id=self.kwargs["pk"],
        )

    def get_serializer(self, *args: Any, **kwargs: Any) -> Serializer:
        if self.request.method == "POST":
            return self.write_serializer_class(*args, **kwargs)

        return self.read_serializer_class(*args, **kwargs)

    def perform_create(self, serializer: BaseSerializer[Any]) -> None:
        serializer.save(
            repair_request_id=self.kwargs["pk"],
        )


class RepairRequestFileRetrieveUpdateDestroyAPIView(
    BaseRetrieveUpdateDestroyAPIView,
):
    resource_name = "RepairRequestFile"
    schema_tags = ["Repair Request File"]

    serializer_class = RepairRequestFileReadSerializer
    read_serializer_class = RepairRequestFileReadSerializer
    write_serializer_class = RepairRequestFileWriteSerializer

    def get_queryset(self) -> QuerySet[RequestFile]:
        return RequestFile._default_manager.filter(
            repair_request_id=self.kwargs["pk"],
        )

    lookup_url_kwarg = "file_pk"


class RepairClosingFileListCreateAPIView(BaseListCreateAPIView):
    resource_name = "RepairClosingFile"
    schema_tags = ["Repair Closing File"]

    serializer_class = RepairClosingFileReadSerializer
    read_serializer_class = RepairClosingFileReadSerializer
    write_serializer_class = RepairClosingFileWriteSerializer
    schema_write_errors = ERRORS_DETAIL_WRITE

    def get_queryset(self) -> QuerySet[ClosingFile]:
        return ClosingFile._default_manager.filter(
            repair_request_id=self.kwargs["pk"],
        )

    def get_serializer_class(
        self,
    ) -> type[RepairClosingFileReadSerializer | RepairClosingFileWriteSerializer]:
        if self.request.method == "POST":
            return self.write_serializer_class
        return self.read_serializer_class

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with private_document_write() as track:
            repair = get_object_or_404(
                RepairRequest.objects.select_for_update(), pk=self.kwargs["pk"]
            )
            attachment = ClosingFile(repair_request=repair, **serializer.validated_data)
            track(attachment, "file")
            attachment.save()
        return Response(
            self.read_serializer_class(
                attachment, context=self.get_serializer_context()
            ).data,
            status=status.HTTP_201_CREATED,
        )


class RepairClosingFileRetrieveUpdateDestroyAPIView(
    BaseRetrieveUpdateDestroyAPIView,
):
    resource_name = "RepairClosingFile"
    schema_tags = ["Repair Closing File"]

    serializer_class = RepairClosingFileReadSerializer
    read_serializer_class = RepairClosingFileReadSerializer
    write_serializer_class = RepairClosingFileWriteSerializer
    schema_include_put = True
    schema_hard_delete = True
    lookup_url_kwarg = "file_pk"

    def get_serializer_class(
        self,
    ) -> type[RepairClosingFileReadSerializer | RepairClosingFileWriteSerializer]:
        if self.request.method in ("PUT", "PATCH"):
            return self.write_serializer_class
        return self.read_serializer_class

    def get_queryset(self) -> QuerySet[ClosingFile]:
        return ClosingFile._default_manager.filter(
            repair_request_id=self.kwargs["pk"],
        )

    def _locked_attachment(self) -> ClosingFile:
        # Lock parent first to serialize with cascading deletion of the repair.
        get_object_or_404(
            RepairRequest.objects.select_for_update(), pk=self.kwargs["pk"]
        )
        attachment = get_object_or_404(
            self.get_queryset().select_for_update(),
            pk=self.kwargs[self.lookup_url_kwarg],
        )
        self.check_object_permissions(self.request, attachment)
        return attachment

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = self.get_serializer(
            self.get_object(), data=request.data, partial=kwargs.pop("partial", False)
        )
        serializer.is_valid(raise_exception=True)
        with private_document_write() as track:
            attachment = self._locked_attachment()
            serializer.instance = attachment
            track(attachment, "file")
            serializer.save()
        return Response(
            self.read_serializer_class(
                attachment, context=self.get_serializer_context()
            ).data
        )

    @transaction.atomic
    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        self.perform_destroy(self._locked_attachment())
        return Response(status=status.HTTP_204_NO_CONTENT)


class RepairClosingFileContentAPIView(PrivateDocumentAPIViewMixin, GenericAPIView):
    permission_classes = [IsAuthenticated, RepairClosingFileReadPermission]
    serializer_class = RepairClosingFileReadSerializer
    http_method_names = ["get", "head", "options"]

    @extend_schema(
        tags=["Repair Closing File"],
        operation_id="viewRepairClosingFile",
        summary="Read the content of a repair closing file",
        description=(
            "Requires permission to view repairs or closing files. "
            "HEAD returns the same headers without a body. "
            "Legacy formats are downloaded as attachments."
        ),
        parameters=[
            OpenApiParameter("download", OpenApiTypes.BOOL),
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
    def get(self, request: Request, pk: int, file_pk: int) -> FileResponse:
        attachment = get_object_or_404(ClosingFile, repair_request_id=pk, pk=file_pk)
        return private_document_response(
            attachment.file,
            filename=attachment.file_name or None,
            download=request.query_params.get("download") in ("1", "true"),
        )

    def head(self, request: Request, pk: int, file_pk: int) -> FileResponse:
        response = self.get(request, pk, file_pk)
        response.streaming_content = ()
        return response
