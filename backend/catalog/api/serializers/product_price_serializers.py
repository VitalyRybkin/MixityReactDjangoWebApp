from rest_framework import serializers

from catalog.models import (
    Product,
    PurchasePriceHistory,
    SalesPriceHistory,
)
from order.serializers.customer_serializers import (
    BaseCustomerObjectsSerializer,
    BaseCustomerSerializer,
)
from stock.warehouse_serializers import BaseWarehouseSerializer


class ProductListAPISerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "title",
        ]


class PurchasePriceHistoryReadSerializer(serializers.ModelSerializer):
    warehouse = BaseWarehouseSerializer(read_only=True)

    class Meta:
        model = PurchasePriceHistory
        fields = [
            "id",
            "date",
            "warehouse",
            "purchase_price",
        ]


class SalesPriceHistoryReadSerializer(serializers.ModelSerializer):
    construction_object = BaseCustomerObjectsSerializer(read_only=True)
    customer = BaseCustomerSerializer(
        source="construction_object.customer", read_only=True
    )

    class Meta:
        model = SalesPriceHistory
        fields = [
            "id",
            "date",
            "construction_object",
            "customer",
            "sale_price",
        ]


class SalesPriceHistoryWriteSerializer(serializers.ModelSerializer):
    date = serializers.DateField(required=True)

    class Meta:
        model = SalesPriceHistory
        fields = ["id", "date", "construction_object", "sale_price"]

    def validate(self, attrs: dict) -> dict:
        if self.instance is None:
            product_id = self.context["view"].kwargs["pk"]
            object_id = attrs["construction_object"].pk
            date = attrs["date"]
        else:
            product_id = self.instance.product_id
            object_id = self.instance.construction_object_id
            date = attrs.get("date", self.instance.date)

        prices = SalesPriceHistory.objects.filter(
            product_id=product_id, construction_object_id=object_id, date=date
        )
        if self.instance is not None:
            prices = prices.exclude(pk=self.instance.pk)
        if prices.exists():
            raise serializers.ValidationError(
                {
                    "date": "Цена продажи для этого объекта на указанную дату уже существует."
                }
            )
        return attrs

    def to_representation(self, instance: SalesPriceHistory) -> dict:
        return SalesPriceHistoryReadSerializer(instance, context=self.context).data


class SalesPriceHistoryUpdateSerializer(SalesPriceHistoryWriteSerializer):
    class Meta(SalesPriceHistoryWriteSerializer.Meta):
        fields = ["date", "sale_price"]


class PurchasePriceHistoryWriteSerializer(serializers.ModelSerializer):
    date = serializers.DateField(required=True)

    class Meta:
        model = PurchasePriceHistory
        fields = [
            "id",
            "date",
            "warehouse",
            "purchase_price",
        ]

    def validate(self, attrs: dict) -> dict:
        product_id = self.context["view"].kwargs["pk"]

        date = attrs.get("date")
        warehouse = attrs.get("warehouse")

        if (
            date is not None
            and warehouse is not None
            and PurchasePriceHistory.objects.filter(
                product_id=product_id,
                warehouse=warehouse,
                date=date,
            ).exists()
        ):
            raise serializers.ValidationError(
                {
                    "date": (
                        "Закупочная цена для этого склада "
                        "на указанную дату уже существует."
                    ),
                }
            )

        return attrs


class PurchasePriceHistoryUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalesPriceHistory
        fields = [
            "date",
            "sale_price",
        ]

    def validate(self, attrs: dict) -> dict:
        instance = self.instance

        if instance is None:
            return attrs

        date = attrs.get("date", instance.date)

        if (
            PurchasePriceHistory.objects.filter(
                product_id=instance.product_id,
                warehouse_id=instance.warehouse_id,
                date=date,
            )
            .exclude(pk=instance.pk)
            .exists()
        ):
            raise serializers.ValidationError(
                {
                    "date": (
                        "Цена закупки для этого склада "
                        "на указанную дату уже существует."
                    ),
                }
            )

        return attrs
