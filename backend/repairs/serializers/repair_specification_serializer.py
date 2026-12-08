from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from rest_framework import serializers
from rest_framework.relations import PrimaryKeyRelatedField

from repairs.models.repair_request import (
    RepairPart,
    RepairService,
    RepairSpecification,
)
from repairs.services.specification_quantity import (
    normalize_service_quantity,
    validate_service_quantity,
)


class ServiceItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = RepairService
        fields = [
            "id",
            "name",
        ]


class PartItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = RepairPart
        fields = [
            "id",
            "name",
        ]


class RepairSpecificationReadSerializer(serializers.ModelSerializer):
    service = ServiceItemSerializer(read_only=True)
    part = PartItemSerializer(read_only=True)

    class Meta:
        model = RepairSpecification
        fields = [
            "id",
            "service",
            "part",
            "quantity",
            "price_per_item",
            "is_rebillable",
        ]


class RepairSpecificationWriteSerializer(serializers.ModelSerializer):
    service = PrimaryKeyRelatedField(
        required=False,
        allow_null=True,
        queryset=RepairService._default_manager.all(),
        error_messages={
            "null": "Выберите услугу.",
            "required": "Выберите услугу.",
            "does_not_exist": "Выбранная услуга не существует.",
        },
    )
    part = PrimaryKeyRelatedField(
        required=False,
        allow_null=True,
        queryset=RepairPart._default_manager.all(),
        error_messages={
            "null": "Выберите деталь.",
            "required": "Выберите деталь.",
            "does_not_exist": "Выбранная деталь не существует.",
        },
    )
    quantity = serializers.DecimalField(
        min_value=0,
        max_digits=10,
        decimal_places=2,
        help_text="Количество услуги: от 0 с шагом 0,1. Количество детали: от 1.",
        error_messages={
            "null": "Укажите количество.",
            "required": "Укажите количество.",
            "invalid": "Введите корректное число.",
        },
    )
    price_per_item = serializers.DecimalField(
        min_value=0,
        max_digits=10,
        decimal_places=2,
        error_messages={
            "null": "Укажите цену за единицу.",
            "required": "Укажите цену за единицу.",
            "invalid": "Введите корректную цену.",
        },
    )

    class Meta:
        model = RepairSpecification
        fields = [
            "id",
            "service",
            "part",
            "quantity",
            "price_per_item",
            "is_rebillable",
        ]
        read_only_fields = ["id"]

    def to_internal_value(self, data: object) -> dict:
        if isinstance(data, dict) and data.get("service") is not None:
            quantity = str(data.get("quantity"))
            if len(quantity) <= serializers.DecimalField.MAX_STRING_LENGTH:
                try:
                    quantity_decimal = Decimal(quantity)
                except InvalidOperation:
                    pass  # The decimal field reports invalid input.
                else:
                    normalized = normalize_service_quantity(quantity_decimal)
                    if normalized is not quantity_decimal:
                        data = data.copy()
                        data["quantity"] = normalized
        return super().to_internal_value(data)

    def validate(self, attrs: dict) -> dict:
        service = attrs.get("service")
        part = attrs.get("part")

        if service is None and part is None:
            raise serializers.ValidationError("Choose one of the options.")

        if service is not None and part is not None:
            raise serializers.ValidationError("You can choose only one of the options.")

        # A supplied specification list replaces the existing items, even on PATCH.
        if "quantity" not in attrs:
            raise serializers.ValidationError({"quantity": "Укажите количество."})

        quantity = attrs["quantity"]
        if service is not None:
            try:
                validate_service_quantity(quantity)
            except ValidationError as error:
                raise serializers.ValidationError(
                    {"quantity": error.messages}
                ) from error
        elif quantity < 1:
            raise serializers.ValidationError(
                {"quantity": "Количество детали должно быть не меньше 1."}
            )

        return attrs
