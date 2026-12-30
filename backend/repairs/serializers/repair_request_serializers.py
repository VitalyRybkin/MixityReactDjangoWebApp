from decimal import Decimal, localcontext

from django.db import transaction
from rest_framework import serializers

from common.services.seals import has_mishenkin_seal
from notifications.services.business_events import notify_request_created
from order.models import ConstructionObject
from order.models.rental_contract import RentalContract
from order.serializers.customer_serializers import BaseCustomerObjectsSerializer
from repairs.models import RepairCompany
from repairs.models.repair_request import (
    RepairRequest,
)
from repairs.serializers.repair_file_serializers import (
    RepairClosingFileReadSerializer,
    RepairRequestFileReadSerializer,
)
from repairs.serializers.repair_specification_serializer import (
    RepairSpecificationReadSerializer,
    RepairSpecificationWriteSerializer,
)
from repairs.services.repair_request_context import (
    is_maintenance,
    repair_context_errors,
)
from repairs.services.specification_items import sync_specification_items

AGREEMENT_METADATA_FIELDS = (
    "agreement_number",
    "agreement_date",
    "agreement_claimant",
)
TOTAL_MAX_DIGITS = (
    38  # A 19-digit amount per line and up to 19 digits in the row count.
)


class RepairConstructionObjectSerializer(BaseCustomerObjectsSerializer):
    """
    Serializer for RepairConstructionObject.
    """

    customer = serializers.PrimaryKeyRelatedField(read_only=True)
    customer_name = serializers.CharField(
        source="customer.name",
        read_only=True,
    )

    class Meta(BaseCustomerObjectsSerializer.Meta):
        fields = BaseCustomerObjectsSerializer.Meta.fields + [
            "customer",
            "customer_name",
        ]


class RepairRequestSerializer(serializers.ModelSerializer):
    """
    Serializer for RepairRequest.
    """

    construction_object = RepairConstructionObjectSerializer(read_only=True)
    logistics_type = serializers.ChoiceField(
        choices=RepairRequest.LogisticsType.choices, read_only=True, allow_null=True
    )
    rental_contract_number = serializers.CharField(
        source="rental_contract.contract_number",
        read_only=True,
    )
    rental_contract_date = serializers.DateField(
        source="rental_contract.contract_date",
        read_only=True,
    )

    class Meta:
        model = RepairRequest
        fields = [
            "id",
            "request_date",
            "closing_date",
            "request_number",
            "repair_company",
            "created_by",
            "location",
            "logistics_type",
            "status",
            "construction_object",
            "rental_contract",
            "rental_contract_number",
            "rental_contract_date",
            "is_after_return",
        ]


class RepairRequestFinancialSerializer(RepairRequestSerializer):
    request_sum = serializers.DecimalField(
        read_only=True, max_digits=TOTAL_MAX_DIGITS, decimal_places=2
    )
    rebillable_sum = serializers.DecimalField(
        read_only=True, max_digits=TOTAL_MAX_DIGITS, decimal_places=2
    )

    class Meta(RepairRequestSerializer.Meta):
        fields = RepairRequestSerializer.Meta.fields + [
            "request_sum",
            "rebillable_sum",
        ]


class RepairRequestListSerializer(RepairRequestFinancialSerializer):
    parts_sum = serializers.DecimalField(
        read_only=True, max_digits=TOTAL_MAX_DIGITS, decimal_places=2
    )
    services_sum = serializers.DecimalField(
        read_only=True, max_digits=TOTAL_MAX_DIGITS, decimal_places=2
    )
    repair_company_name = serializers.CharField(
        source="repair_company.name", read_only=True, allow_null=True
    )
    has_rebillable_items = serializers.BooleanField(read_only=True)
    closing_files = RepairClosingFileReadSerializer(many=True, read_only=True)

    class Meta(RepairRequestFinancialSerializer.Meta):
        fields = RepairRequestFinancialSerializer.Meta.fields + [
            "repair_company_name",
            "parts_sum",
            "services_sum",
            "has_rebillable_items",
            "description",
            "closing_files",
        ]


class RepairRequestReadSerializer(RepairRequestFinancialSerializer):
    """
    Serializer for reading RepairRequest.
    """

    request_files = RepairRequestFileReadSerializer(many=True, read_only=True)
    closing_files = RepairClosingFileReadSerializer(many=True, read_only=True)
    specifications = RepairSpecificationReadSerializer(many=True, read_only=True)
    agreement_claimant_has_seal = serializers.SerializerMethodField()

    def get_agreement_claimant_has_seal(self, obj: RepairRequest) -> bool:
        # A previously selected claimant may no longer be in the active list.
        return bool(
            obj.agreement_claimant
            and has_mishenkin_seal(obj.agreement_claimant.signer_name)
        )

    agreement_claimant_name = serializers.CharField(
        source="agreement_claimant.name",
        read_only=True,
        allow_null=True,
    )

    class Meta(RepairRequestFinancialSerializer.Meta):
        fields = RepairRequestFinancialSerializer.Meta.fields + [
            "description",
            "inspection_description",
            "closing_description",
            "request_files",
            "closing_files",
            "specifications",
            *AGREEMENT_METADATA_FIELDS,
            "agreement_claimant_name",
            "agreement_claimant_has_seal",
        ]
        read_only_fields = AGREEMENT_METADATA_FIELDS

    def to_representation(self, instance: RepairRequest) -> dict:
        data = super().to_representation(instance)
        # Use the same specification snapshot as the rows in this response.
        with localcontext(prec=TOTAL_MAX_DIGITS):
            expenses = reimbursement = Decimal("0.00")
            for row in data["specifications"]:
                if row["price_per_item"] is not None:
                    expenses += Decimal(row["quantity"]) * Decimal(
                        row["price_per_item"]
                    )
                if row["is_rebillable"]:
                    reimbursement += Decimal(row["rebill_amount"])
        data["request_sum"] = self.fields["request_sum"].to_representation(expenses)
        data["rebillable_sum"] = self.fields["rebillable_sum"].to_representation(
            reimbursement
        )
        return data


class RepairRequestWriteSerializer(serializers.ModelSerializer):
    """
    Serializer for writing RepairRequest.
    """

    repair_company = serializers.PrimaryKeyRelatedField(
        queryset=RepairCompany.objects.active(),
        error_messages={
            "does_not_exist": "Выбранная компания не существует.",
        },
    )
    logistics_type = serializers.ChoiceField(
        choices=RepairRequest.LogisticsType.choices,
        required=False,
        allow_null=True,
        help_text="Доставка, вывоз, замена или null для ремонта.",
    )
    construction_object = serializers.PrimaryKeyRelatedField(
        queryset=ConstructionObject.objects.active(),
        required=False,
        allow_null=True,
        error_messages={
            "does_not_exist": "Выбранный объект не существует.",
        },
    )
    # An old (inactive) contract remains valid for its historical rental.
    rental_contract = serializers.PrimaryKeyRelatedField(
        queryset=RentalContract.objects.all(),
        required=False,
        allow_null=True,
        error_messages={
            "does_not_exist": "Выбранный договор аренды не существует.",
        },
    )
    specifications = RepairSpecificationWriteSerializer(
        many=True,
        write_only=True,
        required=False,
    )

    class Meta:
        model = RepairRequest
        fields = [
            "id",
            "created_at",
            "updated_at",
            "request_date",
            "closing_date",
            "request_number",
            "created_by",
            "location",
            "logistics_type",
            "status",
            "repair_company",
            "construction_object",
            "rental_contract",
            "is_after_return",
            "description",
            "inspection_description",
            "closing_description",
            "specifications",
            *AGREEMENT_METADATA_FIELDS,
        ]
        read_only_fields = [
            "id",
            "created_by",
            *AGREEMENT_METADATA_FIELDS,
        ]

    def validate(self, attrs: dict) -> dict:
        """Validate the effective request context, including partial updates."""
        attrs = super().validate(attrs)
        instance = self.instance
        construction_object = attrs.get(
            "construction_object",
            instance.construction_object if instance is not None else None,
        )
        rental_contract = attrs.get(
            "rental_contract",
            instance.rental_contract if instance is not None else None,
        )
        location = attrs.get(
            "location",
            instance.location if instance is not None else RepairRequest.Location.SITE,
        )
        logistics_type = attrs.get(
            "logistics_type",
            instance.logistics_type if instance is not None else None,
        )
        repair_company = None
        if logistics_type is not None:
            repair_company = attrs.get(
                "repair_company",
                instance.repair_company if instance is not None else None,
            )
        is_after_return = attrs.get(
            "is_after_return",
            instance.is_after_return if instance is not None else False,
        )
        construction_object_id = (
            construction_object.pk if construction_object is not None else None
        )
        rental_contract_id = rental_contract.pk if rental_contract is not None else None

        errors = repair_context_errors(
            existing=instance,
            location=location,
            logistics_type=logistics_type,
            is_after_return=is_after_return,
            has_active_repair_company=bool(repair_company and repair_company.is_active),
            has_agreement_metadata=(
                instance is not None and instance.has_agreement_metadata
            ),
            construction_object_id=construction_object_id,
            rental_contract_id=rental_contract_id,
            construction_customer_id=(
                construction_object.customer_id
                if construction_object is not None
                else None
            ),
            contract_customer_id=(
                rental_contract.customer_id if rental_contract is not None else None
            ),
        )

        if is_maintenance(
            location=location,
            logistics_type=logistics_type,
            is_after_return=is_after_return,
            construction_object_id=construction_object_id,
            rental_contract_id=rental_contract_id,
        ):
            specifications_data = attrs.get("specifications")
            if specifications_data is not None:
                has_rebillable_items = any(
                    item.get("is_rebillable", False) for item in specifications_data
                )
            else:
                has_rebillable_items = bool(
                    instance is not None
                    and instance.specifications.filter(is_rebillable=True).exists()
                )
            if has_rebillable_items:
                errors["specifications"] = (
                    "Для регламентного ремонта отключите перевыставление расходов."
                )

        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    @transaction.atomic
    def create(self, validated_data: dict) -> RepairRequest:
        specifications_data = validated_data.pop("specifications", [])

        request = self.context.get("request")

        if request and request.user and request.user.is_authenticated:
            validated_data["created_by"] = request.user

        repair_request = RepairRequest._default_manager.create(**validated_data)

        sync_specification_items(
            repair_request,
            specifications_data,
        )

        notify_request_created(repair_request)
        return repair_request

    @transaction.atomic
    def update(
        self,
        instance: RepairRequest,
        validated_data: dict,
    ) -> RepairRequest:
        specifications_data = validated_data.pop(
            "specifications",
            None,
        )

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        # A concurrent agreement write may have happened since the instance was read.
        instance.save(update_fields=[*validated_data, "updated_at"])

        if specifications_data is not None:
            sync_specification_items(
                instance,
                specifications_data,
            )

        instance.refresh_from_db(fields=AGREEMENT_METADATA_FIELDS)
        return instance

    @transaction.atomic
    def destroy(self, instance: RepairRequest) -> None:
        """
        Deletes the repair request and associated request items.
        """
        instance.delete()


class RepairRequestExportReadSerializer(serializers.ModelSerializer):
    logistics_type = serializers.ChoiceField(
        choices=RepairRequest.LogisticsType.choices, read_only=True, allow_null=True
    )
    customer = serializers.CharField(
        source="construction_object.customer.name",
        read_only=True,
        allow_null=True,
        default=None,
    )
    repair_company = serializers.CharField(
        source="repair_company.name",
        read_only=True,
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
    rental_contract_number = serializers.CharField(
        source="rental_contract.contract_number",
        read_only=True,
    )
    rental_contract_date = serializers.DateField(
        source="rental_contract.contract_date",
        read_only=True,
    )
    request_sum = serializers.DecimalField(
        max_digits=TOTAL_MAX_DIGITS,
        decimal_places=2,
        read_only=True,
    )
    rebillable_sum = serializers.DecimalField(
        max_digits=TOTAL_MAX_DIGITS,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = RepairRequest
        fields = [
            "id",
            "request_date",
            "closing_date",
            "status",
            "location",
            "logistics_type",
            "customer",
            "construction_object",
            "construction_object_address",
            "repair_company",
            "request_sum",
            "rebillable_sum",
            "description",
            "inspection_description",
            "closing_description",
            "rental_contract_number",
            "rental_contract_date",
            "is_after_return",
        ]
