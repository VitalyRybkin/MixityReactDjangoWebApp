from collections import defaultdict
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import cast

from django.core.exceptions import ValidationError
from django.utils.functional import cached_property
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail
from rest_framework.relations import PrimaryKeyRelatedField
from rest_framework.serializers import as_serializer_error

from repairs.models.repair_request import (
    ZERO_REBILL_AMOUNT,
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
            "rebill_amount",
        ]


class RepairSpecificationListSerializer(serializers.ListSerializer):
    @property
    def item_serializer(self) -> "RepairSpecificationWriteSerializer":
        return cast("RepairSpecificationWriteSerializer", self.child)

    @cached_property
    def previous_items(self) -> dict[int, RepairSpecification]:
        existing = getattr(self.parent, "instance", None)
        return (
            {item.pk: item for item in existing.specifications.all()}
            if existing is not None
            else {}
        )

    def run_child_validation(self, data: object) -> dict:
        child = self.item_serializer
        child.instance = None
        if isinstance(data, dict) and "id" in data:
            id_field = child.fields["id"]
            try:
                row_id = id_field.run_validation(id_field.get_value(data))
            except serializers.ValidationError as error:
                raise serializers.ValidationError({"id": error.detail}) from error
            child.instance = self.previous_items.get(row_id)
        row = super().run_child_validation(data)
        if isinstance(data, Mapping) and "is_rebillable" not in data:
            # DRF supplies False for absent HTML checkboxes on a full update.
            row.pop("is_rebillable", None)
        return row

    def _match_idless_rows(self, rows: list[dict]) -> None:
        explicit_ids = {row["id"] for row in rows if "id" in row}
        by_relation = defaultdict(list)
        for item in sorted(self.previous_items.values(), key=lambda item: item.pk):
            if item.pk not in explicit_ids:
                by_relation[(item.service_id, item.part_id)].append(item)

        unmatched = []
        for row in rows:
            if "id" in row:
                continue  # An explicit null creates a new row.
            relation = (
                getattr(row.get("service"), "pk", None),
                getattr(row.get("part"), "pk", None),
            )
            candidates = by_relation[relation]
            supplied = {
                field: row[field]
                for field in ("quantity", "price_per_item")
                if field in row
            }
            matches = [
                item
                for item in candidates
                if supplied
                and all(
                    getattr(item, field) == value for field, value in supplied.items()
                )
            ]
            if not matches:
                unmatched.append((row, candidates))
            else:
                match = next(
                    (
                        item
                        for item in matches
                        if item.is_rebillable == row.get("is_rebillable")
                    ),
                    matches[0],
                )
                candidates.remove(match)
                row["id"] = match.pk

        # Reserve matching duplicate lines before pairing edited rows by ID order.
        for row, candidates in unmatched:
            if candidates:
                row["id"] = candidates.pop(0).pk

    def to_internal_value(self, data: object) -> list[dict]:
        rows = super().to_internal_value(data)
        self._match_idless_rows(rows)

        seen_ids = set()
        errors = []
        for row in rows:
            row_id = row.get("id")
            item = self.previous_items.get(row_id)
            if row_id is not None:
                if item is None or row_id in seen_ids:
                    errors.append(
                        {
                            "id": [
                                ErrorDetail(
                                    "Выберите уникальную позицию этой заявки.",
                                    code="invalid",
                                )
                            ]
                        }
                    )
                    continue
                seen_ids.add(row_id)

            try:
                self.item_serializer.validate_item(row, item)
            except serializers.ValidationError as error:
                errors.append(as_serializer_error(error))
            else:
                errors.append({})

        if any(errors):
            raise serializers.ValidationError(errors)
        return rows


class RepairSpecificationWriteSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        help_text="ID существующей позиции. null добавляет новую позицию.",
    )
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
        required=False,
        min_value=0,
        max_digits=10,
        decimal_places=2,
        help_text="Количество услуги: от 0 с шагом 0,01. Количество детали: от 1.",
        error_messages={
            "null": "Укажите количество.",
            "required": "Укажите количество.",
            "invalid": "Введите корректное число.",
        },
    )
    price_per_item = serializers.DecimalField(
        required=False,
        allow_null=True,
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
            "rebill_amount",
        ]
        list_serializer_class = RepairSpecificationListSerializer

    def to_internal_value(self, data: object) -> dict:
        if (
            isinstance(data, dict)
            and data.get("service", getattr(self.instance, "service_id", None))
            is not None
        ):
            quantity = str(data.get("quantity"))
            if len(quantity) <= serializers.DecimalField.MAX_STRING_LENGTH:
                try:
                    quantity_decimal = Decimal(quantity)
                except InvalidOperation:
                    pass  # The decimal field reports invalid input.
                else:
                    # Report the service step before DRF checks the shared field precision.
                    try:
                        validate_service_quantity(quantity_decimal)
                    except ValidationError as error:
                        raise serializers.ValidationError(
                            {"quantity": error.messages}
                        ) from error
                    normalized = normalize_service_quantity(quantity_decimal)
                    if normalized is not quantity_decimal:
                        data = data.copy()
                        data["quantity"] = normalized
        return super().to_internal_value(data)

    def validate(self, attrs: dict) -> dict:
        if not isinstance(self.parent, RepairSpecificationListSerializer):
            self.validate_item(attrs, self.instance)
        return attrs

    def validate_item(self, attrs: dict, previous: RepairSpecification | None) -> None:
        service_id = (
            getattr(attrs["service"], "pk", None)
            if "service" in attrs
            else getattr(previous, "service_id", None)
        )
        part_id = (
            getattr(attrs["part"], "pk", None)
            if "part" in attrs
            else getattr(previous, "part_id", None)
        )

        if service_id is None and part_id is None:
            raise serializers.ValidationError("Choose one of the options.")

        if service_id is not None and part_id is not None:
            raise serializers.ValidationError("You can choose only one of the options.")

        if "quantity" in attrs:
            quantity = attrs["quantity"]
        elif previous is not None:
            quantity = previous.quantity
        else:
            raise serializers.ValidationError({"quantity": "Укажите количество."})

        if (
            previous is None and not self.root.partial and "price_per_item" not in attrs
        ) or (
            "price_per_item" in attrs
            and attrs["price_per_item"] is None
            and (previous is None or previous.price_per_item is not None)
        ):
            raise serializers.ValidationError(
                {"price_per_item": "Укажите цену за единицу."}
            )

        if previous is None or (service_id, part_id, quantity) != (
            previous.service_id,
            previous.part_id,
            previous.quantity,
        ):
            if service_id is not None:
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

        is_rebillable = attrs.setdefault(
            "is_rebillable", getattr(previous, "is_rebillable", False)
        )
        if not is_rebillable:
            attrs["rebill_amount"] = ZERO_REBILL_AMOUNT
        elif previous is None and "rebill_amount" not in attrs:
            raise serializers.ValidationError(
                {"rebill_amount": "Укажите сумму к перевыставлению."}
            )
