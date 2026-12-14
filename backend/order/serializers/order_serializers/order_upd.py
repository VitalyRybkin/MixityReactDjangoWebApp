from django.core.files.uploadedfile import UploadedFile
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.reverse import reverse

from core.validators.files import prepare_pdf_upload
from order.models import Order
from order.routes import OrderRoutes


def order_upd_url(order: Order, request: Request | None) -> str | None:
    if not order.upd_pdf:
        return None

    return reverse(
        f"order_orders:{OrderRoutes.VIEW_UPD.name}",
        kwargs={"pk": order.pk},
        request=request,
    )


class OrderUpdReadSerializer(serializers.ModelSerializer):
    upd_pdf = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["upd_pdf"]

    @extend_schema_field(serializers.URLField(allow_null=True))
    def get_upd_pdf(self, obj: Order) -> str | None:
        return order_upd_url(obj, self.context.get("request"))


class OrderUpdSerializer(serializers.ModelSerializer):
    upd_pdf = serializers.FileField(
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Order
        fields = ["upd_pdf"]

    def validate_upd_pdf(
        self,
        file: UploadedFile | None,
    ) -> UploadedFile | None:
        if file is None:
            return None

        return prepare_pdf_upload(file)

    def update(
        self, instance: Order, validated_data: dict[str, UploadedFile | None]
    ) -> Order:
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save(update_fields=[*validated_data, "updated_at"])
        return instance

    def to_representation(self, instance: Order) -> dict:
        return OrderUpdReadSerializer(instance, context=self.context).data
