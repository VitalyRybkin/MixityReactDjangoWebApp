"""Restricted carrier ID and name references for Additional Services."""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from core.openapi import ERRORS_FILTERED_READ
from logistic.models import Carrier


class ProviderOptionSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)


class AdditionalServiceProviderOptionsAPIView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        tags=["Additional Services"],
        operation_id="listAdditionalServiceProviderOptions",
        summary="List carriers for transport requests",
        parameters=[
            OpenApiParameter(
                name="type",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                enum=["carrier"],
                description="Optional compatibility parameter. Defaults to carrier.",
            ),
        ],
        responses={200: ProviderOptionSerializer(many=True), **ERRORS_FILTERED_READ},
    )
    def get(self, request: Request) -> Response:
        user = request.user
        if not (
            user.has_perm("additional_services.view_additionalservicerequest")
            or user.has_perm("additional_services.add_additionalservicerequest")
        ):
            raise PermissionDenied("Нет доступа к дополнительным услугам.")

        if request.query_params.get("type", "carrier") != "carrier":
            raise ValidationError({"type": "Доступны только перевозчики (carrier)."})

        carriers = Carrier.objects.order_by("name", "pk").values("id", "name")
        return Response(list(carriers))
