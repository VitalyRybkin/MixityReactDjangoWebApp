from decimal import Decimal
from typing import Any

from django.db.models import OuterRef, Subquery
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from catalog.api.serializers.prodcut_specification_serializer import (
    ProductSpecificationItemSerializer,
)
from catalog.api.serializers.product_serializers import (
    ProductSerializer,
    ProductUnitSerializer,
)
from catalog.constants.footnotes import (
    PASSPORT_SPECIFICATION_FOOTNOTE,
    SPECIFICATION_HEADER_NAMES,
)
from catalog.models import Product, ProductSpecification, QualityPassport
from catalog.models.quality_passport import MAX_PASSPORT_NUMBER
from order.models import Order


class PassportSpecificationItemSerializer(ProductSpecificationItemSerializer):
    passport_footnote = serializers.BooleanField(
        source="name.passport_footnote", read_only=True
    )
    passport_full_width = serializers.BooleanField(
        source="name.passport_full_width", read_only=True
    )

    class Meta(ProductSpecificationItemSerializer.Meta):
        fields = [
            *ProductSpecificationItemSerializer.Meta.fields,
            "passport_value",
            "passport_footnote",
            "passport_full_width",
        ]
        read_only_fields = ["passport_value"]


class QualityPassportReadSerializer(serializers.ModelSerializer):
    """
    Serialize quality passport records for read-only API responses.

    Provides a representation of a quality passport with its identifying
    information, associated product, issue details, production details, and
    quantity information.
    """

    product = ProductSerializer(read_only=True)
    specifications = serializers.SerializerMethodField()
    specification_footnote = serializers.CharField(read_only=True, allow_null=True)
    number = serializers.IntegerField(
        min_value=1, max_value=MAX_PASSPORT_NUMBER, read_only=True
    )
    batch_number = serializers.DecimalField(
        max_digits=9,
        decimal_places=3,
        coerce_to_string=True,
        read_only=True,
        help_text="Non-negative decimal string with exactly three fractional digits.",
    )

    class Meta:
        model = QualityPassport
        fields = [
            "id",
            "product",
            "number",
            "issue_date",
            "batch_number",
            "production_date",
            "quantity",
            "specifications",
            "specification_footnote",
        ]

    def to_representation(self, instance: QualityPassport) -> dict[str, Any]:
        data = super().to_representation(instance)
        if any(
            row["passport_footnote"]
            and row["name"].strip() not in SPECIFICATION_HEADER_NAMES
            for row in data.get("specifications", ())
        ):
            data["specification_footnote"] = PASSPORT_SPECIFICATION_FOOTNOTE
        return data

    @extend_schema_field(PassportSpecificationItemSerializer(many=True))
    def get_specifications(self, obj: QualityPassport) -> Any:
        latest = (
            ProductSpecification.objects.filter(
                product_id=OuterRef("product_id"),
                name_id=OuterRef("name_id"),
                effective_from__lte=obj.issue_date,
            )
            .order_by("-effective_from", "-pk")
            .values("pk")[:1]
        )

        specifications = (
            ProductSpecification.objects.filter(
                product_id=obj.product_id,
                name__to_passport=True,
                effective_from__lte=obj.issue_date,
                pk=Subquery(latest),
            )
            .select_related("name", "unit")
            .order_by("name__order", "pk")
        )

        return PassportSpecificationItemSerializer(
            specifications,
            many=True,
        ).data


class QualityPassportStateQuerySerializer(serializers.Serializer):
    """Validate the product and optional order projection parameters."""

    # DRF fields also have a source attribute, but here it is the public query field name.
    source = serializers.ChoiceField(  # type: ignore[assignment]
        choices=["order", "catalog"],
        required=False,
        help_text="Use catalog to retrieve the latest passport and product unit configuration.",
    )

    product_id = serializers.IntegerField(min_value=1)
    order_id = serializers.IntegerField(
        min_value=1,
        required=False,
    )
    quantity = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        required=False,
    )
    target_status = serializers.ChoiceField(
        choices=Order.Status.choices,
        required=False,
    )


class CatalogPassportProductSerializer(serializers.ModelSerializer):
    """Expose the unit configuration needed to validate Catalog issuance."""

    product_unit = ProductUnitSerializer(
        source="unit_config", read_only=True, allow_null=True
    )

    class Meta:
        model = Product
        fields = ["is_piece_based", "product_unit"]


class QualityPassportSummarySerializer(QualityPassportReadSerializer):
    class Meta(QualityPassportReadSerializer.Meta):
        fields = [
            "id",
            "number",
            "issue_date",
            "batch_number",
            "production_date",
            "quantity",
        ]


class QualityPassportStateSerializer(serializers.Serializer):
    suggested_next_passport_number = serializers.IntegerField(
        min_value=1,
        max_value=MAX_PASSPORT_NUMBER,
        allow_null=True,
        help_text=(
            "First free number after this product's latest passport, starting "
            "at 1 for a new product. Null if the integer range is exhausted."
        ),
    )
    passport = QualityPassportSummarySerializer(allow_null=True)
    latest_passport_id = serializers.IntegerField(allow_null=True)
    is_latest = serializers.BooleanField()
    used_quantity = serializers.CharField(allow_null=True)
    remaining_quantity = serializers.CharField(allow_null=True)
    projected_used_quantity = serializers.CharField(allow_null=True)
    projected_exceeded_quantity = serializers.CharField(allow_null=True)
    can_issue_new_passport = serializers.BooleanField()
    product = CatalogPassportProductSerializer(required=False)


class QualityPassportIssueSerializer(serializers.Serializer):
    """
    Validate data required to create a new quality passport.

    Ensures that the submitted passport data contains a reference to the expected
    latest passport, identifying numbers, relevant dates, and a positive quantity.
    The validation enforces chronological consistency between the production date
    and the optional issue date.
    """

    expected_latest_passport_id = serializers.IntegerField(min_value=1)
    suggested_next_passport_number = serializers.IntegerField(
        min_value=1,
        max_value=MAX_PASSPORT_NUMBER,
        required=False,
        write_only=True,
        help_text="Original suggestion when submitting that number. Suggestions do not reserve a number.",
    )
    number = serializers.IntegerField(min_value=1, max_value=MAX_PASSPORT_NUMBER)
    batch_number = serializers.DecimalField(
        max_digits=9,
        decimal_places=3,
        min_value=Decimal("0"),
        coerce_to_string=True,
        help_text="Non-negative decimal number or decimal string with up to three fractional digits.",
    )
    issue_date = serializers.DateField(required=False)
    production_date = serializers.DateField()
    quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=3,
        min_value=Decimal("0.001"),
    )

    def validate_batch_number(self, value: Decimal) -> Decimal:
        return value.copy_abs() if value.is_zero() else value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)

        source = self.context.get("issuance_source", "order")

        if source not in {"order", "catalog"}:
            raise serializers.ValidationError(
                {"non_field_errors": "Неизвестный режим выпуска паспорта."}
            )

        issue_date = attrs.get("issue_date")
        production_date = attrs["production_date"]

        if source == "catalog" and issue_date is None:
            raise serializers.ValidationError({"issue_date": "Укажите дату паспорта."})

        if issue_date is not None and production_date > issue_date:
            raise serializers.ValidationError(
                {
                    "production_date": "Дата изготовления не может быть позже даты паспорта."
                }
            )

        if (
            source == "catalog"
            and issue_date is not None
            and issue_date > timezone.localdate()
        ):
            raise serializers.ValidationError(
                {"issue_date": "Дата паспорта не может быть позже сегодняшней даты."}
            )

        return attrs


class CatalogQualityPassportIssueSerializer(QualityPassportIssueSerializer):
    """Catalog issue request: product identity is not taken from an order item."""

    product_id = serializers.IntegerField(min_value=1)
