from typing import Any

from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from catalog.constants.footnotes import (
    SPECIFICATION_HEADER_NAMES,
    WEB_SPECIFICATION_FOOTNOTE,
)
from catalog.models import Product, ProductSpecification, SpecificationGroup
from catalog.services.specifications import web_specifications


class ProductSpecificationItemSerializer(serializers.ModelSerializer):
    name = serializers.CharField(
        source="name.title",
        read_only=True,
    )

    unit = serializers.CharField(
        source="unit.title",
        allow_null=True,
        read_only=True,
    )

    unit_display = serializers.CharField(
        source="unit.get_title_display",
        read_only=True,
        allow_null=True,
    )

    to_web = serializers.BooleanField(
        source="name.to_web",
        read_only=True,
    )

    to_passport = serializers.BooleanField(
        source="name.to_passport",
        read_only=True,
    )

    class Meta:
        model = ProductSpecification
        fields = [
            "id",
            "name",
            "value",
            "unit",
            "unit_display",
            "to_web",
            "to_passport",
        ]


class SpecificationGroupSerializer(serializers.ModelSerializer):
    title = serializers.CharField(source="name", read_only=True)

    class Meta:
        model = SpecificationGroup
        fields = ("id", "title", "order")
        read_only_fields = fields


class WebSpecificationItemSerializer(ProductSpecificationItemSerializer):
    group = SpecificationGroupSerializer(source="name.group", read_only=True)
    web_footnote = serializers.BooleanField(source="name.web_footnote", read_only=True)

    class Meta(ProductSpecificationItemSerializer.Meta):
        fields = [
            *ProductSpecificationItemSerializer.Meta.fields,
            "group",
            "web_footnote",
        ]


class ProductSpecificationReadSerializer(serializers.ModelSerializer):
    specs = serializers.SerializerMethodField()
    specification_footnote = serializers.CharField(read_only=True, allow_null=True)

    class Meta:
        model = Product
        fields = ["id", "title", "specs", "specification_footnote"]

    @extend_schema_field(WebSpecificationItemSerializer(many=True))
    def get_specs(self, obj: Product) -> Any:
        rows = getattr(obj, "web_specs", None)
        if rows is None:
            as_of = self.context.get("as_of") or timezone.localdate()
            rows = web_specifications(as_of).filter(product=obj)
        return WebSpecificationItemSerializer(rows, many=True).data

    def to_representation(self, instance: Product) -> dict[str, Any]:
        data = super().to_representation(instance)
        if any(
            row["web_footnote"]
            and row["name"].strip() not in SPECIFICATION_HEADER_NAMES
            for row in data["specs"]
        ):
            data["specification_footnote"] = WEB_SPECIFICATION_FOOTNOTE
        return data
