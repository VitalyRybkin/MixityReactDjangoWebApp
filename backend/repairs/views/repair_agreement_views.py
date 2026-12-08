import re
from collections.abc import Mapping
from datetime import date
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


def _safe_filename_part(value: str | None, fallback: str) -> str:
    # Keep Cyrillic and spaces, but strip paths and unsafe/control characters.
    part = re.sub(
        r'[\x00-\x1f\x7f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]',
        "_",
        value or "",
    )
    return " ".join(part.split()).strip(" ._") or fallback


def agreement_download_filename(
    customer_name: str, object_name: str | None, issued: date
) -> str:
    short_customer = _safe_filename_part(customer_name, "Заказчик")
    short_object = _safe_filename_part(object_name, "Без объекта")
    prefix = "Ущерб_"
    suffix = f"_от_{issued:%d.%m.%Y}.pdf"
    # Limit the complete UTF-8 filename, not just its number of characters.
    middle = f"{short_customer}_{short_object}"
    max_middle_bytes = 240 - len((prefix + suffix).encode("utf-8"))
    middle = middle.encode("utf-8")[:max_middle_bytes].decode("utf-8", "ignore")
    return f"{prefix}{middle.rstrip(' ._')}{suffix}"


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
        description=(
            "Available for eligible repair requests. Delivery and pickup requests "
            "return a JSON validation error even when they contain rebillable items."
        ),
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
        _, document, customer_name, object_name = generate_repair_agreement(
            pk,
            agreement_date=serializer.validated_data["agreement_date"],
            claimant_id=serializer.validated_data["agreement_claimant"],
            with_seal=serializer.validated_data["with_seal"],
            include_customer_name=True,
            include_object_name=True,
        )
        return HttpResponse(
            document,
            content_type="application/pdf",
            headers={
                "Content-Disposition": content_disposition_header(
                    True,
                    agreement_download_filename(
                        customer_name,
                        object_name,
                        serializer.validated_data["agreement_date"],
                    ),
                ),
                "Cache-Control": "private, no-store",
                # Browsers hide this non-simple header on cross-origin requests
                # unless the response explicitly exposes it to JavaScript.
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )
