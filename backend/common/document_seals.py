"""Only serve a fixed print asset for documents the caller can access."""

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.views import APIView

from catalog.models import QualityPassport
from catalog.services.passport_access import readable_passports
from common.services.seals import read_mishenkin_seal
from order.models import Order
from order.permissions import OrderExportPermission


def _seal_response() -> HttpResponse:
    response = HttpResponse(read_mishenkin_seal(), content_type="image/png")
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


class PassportSealView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={(200, "image/png"): OpenApiTypes.BINARY})
    def get(self, request: Request, pk: int) -> HttpResponse:
        visible = readable_passports(QualityPassport.objects.only("pk"), request.user)
        get_object_or_404(visible, pk=pk)
        return _seal_response()


class PowerOfAttorneySealView(APIView):
    permission_classes = [IsAuthenticated, OrderExportPermission]

    @extend_schema(responses={(200, "image/png"): OpenApiTypes.BINARY})
    def get(self, request: Request, pk: int) -> HttpResponse:
        get_object_or_404(Order.objects.only("pk"), pk=pk)
        return _seal_response()
