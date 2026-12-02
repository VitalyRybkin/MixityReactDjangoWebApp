from collections.abc import Mapping
from typing import Any

from django.http import HttpResponse
from django.utils.http import content_disposition_header
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response

from core.openapi import ERRORS_DETAIL_WRITE
from repairs.permissions import RepairAgreementPrintPermission
from repairs.serializers.repair_agreement_serializer import (
    RepairAgreementPrintSerializer,
)
from repairs.services.repair_agreement import generate_repair_agreement


class AgreementPDFRenderer(BaseRenderer):
    media_type = "application/pdf"
    format = "pdf"
    charset = None
    render_style = "binary"

    def render(
        self,
        data: bytes,
        accepted_media_type: str | None = None,
        renderer_context: Mapping[str, Any] | None = None,
    ) -> bytes:
        return data


class RepairAgreementPrintAPIView(GenericAPIView):
    serializer_class = RepairAgreementPrintSerializer
    permission_classes = [IsAuthenticated, RepairAgreementPrintPermission]
    renderer_classes = [JSONRenderer, AgreementPDFRenderer]

    def handle_exception(self, exc: Exception) -> Response:
        self.request.accepted_renderer = JSONRenderer()
        self.request.accepted_media_type = "application/json"
        return super().handle_exception(exc)

    @extend_schema(
        tags=["Repair Request"],
        operation_id="printRepairAgreement",
        summary="Generate a repair expense reimbursement agreement",
        parameters=[
            OpenApiParameter(
                "Content-Disposition",
                OpenApiTypes.STR,
                OpenApiParameter.HEADER,
                response=[200],
            ),
        ],
        responses={
            (200, "application/pdf"): OpenApiTypes.BINARY,
            **{
                (code, "application/json"): error
                for code, error in ERRORS_DETAIL_WRITE.items()
            },
        },
    )
    def post(self, request: Request, pk: int) -> HttpResponse:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        number, document = generate_repair_agreement(
            pk,
            agreement_date=serializer.validated_data["agreement_date"],
            claimant_id=serializer.validated_data["agreement_claimant"],
        )
        return HttpResponse(
            document,
            content_type="application/pdf",
            headers={
                "Content-Disposition": content_disposition_header(
                    True, f"repair-agreement-{number}.pdf"
                ),
                "Cache-Control": "private, no-store",
            },
        )
