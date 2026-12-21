"""Read and write additional service requests and their specification."""

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from logistic.models import Carrier
from notifications.services.business_events import notify_request_created
from order.models import ConstructionObject
from order.models.rental_contract import RentalContract

from .catalog_validation import catalog_name_exists
from .models import AdditionalServiceItem, AdditionalServiceRequest, TransportService
from .quantities import normalize_transport_quantity, validate_transport_quantity
from .totals import (
    ZERO,
    FormattedFinancialTotals,
    calculate_totals,
    formatted_totals,
)


class AdditionalServiceItemReadSerializer(serializers.ModelSerializer):
    """Expose saved specification rows with their IDs and display order."""

    class Meta:
        model = AdditionalServiceItem
        fields = (
            "id",
            "name",
            "transport_service",
            "quantity",
            "cost_per_unit",
            "rebill_amount",
            "is_rebillable",
            "sort_order",
        )
        read_only_fields = ("rebill_amount",)


class TransportQuantityField(serializers.DecimalField):
    def validate_precision(self, value: Decimal) -> Decimal:
        return super().validate_precision(normalize_transport_quantity(value))


class AdditionalServiceItemWriteSerializer(serializers.ModelSerializer):
    """Validate a transport line and store a snapshot of its display name."""

    name = serializers.CharField(
        required=False, max_length=255, label="Наименование работы"
    )
    quantity = TransportQuantityField(
        min_value=Decimal("0"),
        max_digits=10,
        decimal_places=3,
        validators=[validate_transport_quantity],
        help_text="Неотрицательное количество с шагом 0,1.",
    )

    transport_service = serializers.PrimaryKeyRelatedField(
        queryset=TransportService.objects.all(),
        required=False,
        allow_null=True,
        error_messages={
            "does_not_exist": "Транспортная услуга не найдена в справочнике.",
        },
    )

    class Meta:
        model = AdditionalServiceItem
        fields = (
            "name",
            "transport_service",
            "quantity",
            "cost_per_unit",
            "rebill_amount",
            "is_rebillable",
        )

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        if isinstance(data, Mapping):
            if data.get("service") is not None:
                raise serializers.ValidationError(
                    {"service": "Здесь доступны только транспортные услуги."}
                )
            if data.get("category") not in (
                None,
                AdditionalServiceItem.Category.TRANSPORT,
            ):
                raise serializers.ValidationError(
                    {"category": "Здесь доступны только транспортные позиции."}
                )
        return super().to_internal_value(data)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        # A supplied item list replaces the whole specification, including on PATCH.
        required = {
            field: "Обязательное поле."
            for field in ("quantity", "cost_per_unit")
            if field not in attrs
        }
        if required:
            raise serializers.ValidationError(required)
        if not attrs.get("is_rebillable", False):
            attrs["rebill_amount"] = ZERO
        elif "rebill_amount" not in attrs:
            raise serializers.ValidationError(
                {"rebill_amount": "Укажите сумму к перевыставлению."}
            )

        transport_service = attrs.get("transport_service")
        historical_name = attrs.get("name")
        if transport_service is None:
            if not historical_name:
                raise serializers.ValidationError(
                    {"name": "Укажите наименование работы."}
                )
            return attrs

        request_instance = getattr(self.root, "instance", None)
        is_existing_snapshot = (
            isinstance(request_instance, AdditionalServiceRequest)
            and historical_name is not None
            and request_instance.items.filter(
                transport_service=transport_service, name=historical_name
            ).exists()
        )
        if not is_existing_snapshot:
            attrs["name"] = transport_service.name
        return attrs


class AdditionalServiceReadSerializer(serializers.ModelSerializer):
    """Expose a request with its specification and computed financial totals."""

    items = AdditionalServiceItemReadSerializer(many=True, read_only=True)
    customer = serializers.IntegerField(
        source="construction_object.customer_id", read_only=True
    )
    customer_name = serializers.CharField(
        source="construction_object.customer.name", read_only=True
    )
    object_name = serializers.CharField(
        source="construction_object.name", read_only=True
    )
    carrier = serializers.PrimaryKeyRelatedField(read_only=True)
    carrier_name = serializers.CharField(source="carrier.name", read_only=True)
    totals = serializers.SerializerMethodField()

    class Meta:
        model = AdditionalServiceRequest
        fields = (
            "id",
            "created_at",
            "updated_at",
            "service_date",
            "closing_date",
            "direction",
            "status",
            "construction_object",
            "customer",
            "customer_name",
            "object_name",
            "carrier_name",
            "rental_contract",
            "carrier",
            "description",
            "created_by",
            "items",
            "totals",
        )

    def get_totals(self, obj: AdditionalServiceRequest) -> FormattedFinancialTotals:
        """Calculate and format the request’s financial totals."""
        return formatted_totals(calculate_totals(obj.items.all()))


class AdditionalServiceWriteSerializer(serializers.ModelSerializer):
    """Validate and save requests together with their nested specification."""

    items = AdditionalServiceItemWriteSerializer(many=True, required=False)
    construction_object = serializers.PrimaryKeyRelatedField(
        queryset=ConstructionObject.objects.all(),
    )
    rental_contract = serializers.PrimaryKeyRelatedField(
        queryset=RentalContract.objects.all(),
        allow_null=True,
        required=False,
    )
    carrier = serializers.PrimaryKeyRelatedField(queryset=Carrier.objects.all())

    class Meta:
        model = AdditionalServiceRequest
        fields = (
            "id",
            "service_date",
            "closing_date",
            "direction",
            "status",
            "construction_object",
            "rental_contract",
            "carrier",
            "description",
            "items",
        )
        read_only_fields = ("id",)

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        if isinstance(data, Mapping) and data.get("repair_company") is not None:
            raise serializers.ValidationError(
                {
                    "repair_company": "Выберите перевозчика. Для ремонтных компаний используйте заявки на ремонт."
                }
            )
        return super().to_internal_value(data)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Validate final state for PATCH even when items are not in the payload."""
        attrs = super().validate(attrs)
        obj = self.instance
        carrier = attrs.get("carrier", obj.carrier if obj else None)
        construction_object = attrs.get(
            "construction_object", obj.construction_object if obj else None
        )
        contract = attrs.get("rental_contract", obj.rental_contract if obj else None)

        # When closing, automatically record today's local date unless the
        # caller explicitly supplied one. Reopening releases the closing date.
        # Do not invent dates for historical closed rows during unrelated PATCHes.
        current_status = obj.status if obj else None
        next_status = attrs.get(
            "status", current_status or AdditionalServiceRequest.Status.OPEN
        )
        date_explicit = "closing_date" in attrs
        explicit_status = "status" in attrs
        closing_date = attrs.get("closing_date", obj.closing_date if obj else None)
        date_errors = {}
        if next_status == AdditionalServiceRequest.Status.OPEN:
            if date_explicit and closing_date is not None:
                date_errors["closing_date"] = (
                    "Дата закрытия допустима только для закрытой заявки."
                )
            elif obj and current_status == AdditionalServiceRequest.Status.CLOSED:
                attrs["closing_date"] = None
        elif next_status == AdditionalServiceRequest.Status.CLOSED:
            if date_explicit and closing_date is None:
                date_errors["closing_date"] = (
                    "Для закрытой заявки укажите дату закрытия."
                )
            elif not closing_date and (
                not obj or (explicit_status and current_status != next_status)
            ):
                attrs["closing_date"] = timezone.localdate()
        if date_errors:
            raise serializers.ValidationError(date_errors)

        items = attrs.get("items")
        if items is None:
            items = obj.items.all() if obj else []

        errors = {}
        if carrier is None:
            errors["carrier"] = "Выберите перевозчика."
        if contract is None:
            errors["rental_contract"] = "Выберите договор аренды."
        if (
            contract
            and construction_object
            and contract.customer_id != construction_object.customer_id
        ):
            errors["rental_contract"] = (
                "Договор не принадлежит заказчику выбранного объекта."
            )
        if not items:
            errors["items"] = "Добавьте хотя бы одну позицию спецификации."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    @transaction.atomic
    def create(self, validated_data: dict[str, Any]) -> AdditionalServiceRequest:
        """Save the request and its ordered specification in one transaction."""
        items_data = validated_data.pop("items", [])
        request = self.context.get("request")
        if request and request.user and request.user.is_authenticated:
            validated_data["created_by"] = request.user
        instance = AdditionalServiceRequest.objects.create(**validated_data)
        AdditionalServiceItem.objects.bulk_create(
            [
                AdditionalServiceItem(request=instance, sort_order=index, **item)
                for index, item in enumerate(items_data)
            ]
        )
        notify_request_created(instance)
        return instance

    @transaction.atomic
    def update(
        self, instance: AdditionalServiceRequest, validated_data: dict[str, Any]
    ) -> AdditionalServiceRequest:
        """Update request fields and replace the specification when supplied."""
        items_data = validated_data.pop("items", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        if items_data is not None:
            instance.items.all().delete()
            AdditionalServiceItem.objects.bulk_create(
                [
                    AdditionalServiceItem(request=instance, sort_order=index, **item)
                    for index, item in enumerate(items_data)
                ]
            )
        return instance


class AdditionalServiceExportSerializer(serializers.ModelSerializer):
    customer = serializers.CharField(
        source="construction_object.customer.name",
        read_only=True,
        allow_null=True,
        default=None,
    )
    carrier = serializers.CharField(
        source="carrier.name",
        read_only=True,
        allow_null=True,
        default=None,
    )
    construction_object = serializers.CharField(
        source="construction_object.name",
        read_only=True,
        allow_null=True,
        default=None,
    )
    construction_object_address = serializers.CharField(
        source="construction_object.address",
        read_only=True,
        allow_null=True,
        default=None,
    )
    additional_service_sum = serializers.RegexField(r"^-?\d+\.\d{2}$", read_only=True)
    additional_service_rebill_sum = serializers.RegexField(
        r"^-?\d+\.\d{2}$", read_only=True
    )

    def to_representation(self, instance: AdditionalServiceRequest) -> dict[str, Any]:
        """Serialize the same monetary totals as the request detail endpoint."""
        data = super().to_representation(instance)
        totals = formatted_totals(calculate_totals(instance.items.all()))
        data["additional_service_sum"] = totals["cost"]
        data["additional_service_rebill_sum"] = totals["charge"]
        return data

    class Meta:
        model = AdditionalServiceRequest
        fields = (
            "id",
            "service_date",
            "closing_date",
            "direction",
            "status",
            "customer",
            "carrier",
            "construction_object",
            "construction_object_address",
            "additional_service_sum",
            "additional_service_rebill_sum",
        )


class CarrierOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Carrier
        fields = ("id", "name")


class TransportServiceCatalogSerializer(serializers.ModelSerializer):
    """List and create transport catalog entries."""

    class Meta:
        model = TransportService
        fields = ("id", "name", "is_active")
        read_only_fields = ("id", "is_active")

    def validate_name(self, value: str) -> str:
        name = value.strip()
        if not name:
            raise serializers.ValidationError(
                "Укажите наименование транспортной услуги."
            )
        if catalog_name_exists(
            TransportService.objects.all(),
            name,
            exclude_pk=self.instance.pk if self.instance is not None else None,
        ):
            raise serializers.ValidationError(
                "Такая транспортная услуга уже есть в справочнике."
            )
        return name
