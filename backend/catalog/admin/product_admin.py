from typing import Any
from urllib.parse import urlencode

from django import forms
from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest
from django.urls import reverse
from django.utils.html import format_html

from catalog.models import (
    DescriptionItem,
    Product,
    ProductDescription,
    ProductGroup,
    ProductPallet,
    ProductSpecification,
    ProductSpecName,
    ProductUnit,
    PurchasePriceHistory,
    SalesPriceHistory,
    SpecificationGroup,
)
from common.admin import BaseAdmin
from order.models import ConstructionObject


@admin.register(ProductGroup)
class ProductGroupAdmin(BaseAdmin):
    list_display = ("name",)


@admin.register(SpecificationGroup)
class SpecificationGroupAdmin(BaseAdmin):
    list_display = ("order", "name")
    ordering = ("order", "name")
    list_display_links = ("name",)
    list_editable = ("order",)


@admin.register(ProductSpecName)
class ProductSpecNameAdmin(BaseAdmin):
    list_display = (
        "title",
        "group",
        "order",
        "to_web",
        "to_passport",
        "web_footnote",
        "passport_footnote",
        "passport_full_width",
    )

    list_display_links = ("title",)

    list_editable = (
        "group",
        "order",
        "to_web",
        "to_passport",
        "web_footnote",
        "passport_footnote",
        "passport_full_width",
    )

    list_filter = (
        "group",
        "to_web",
        "to_passport",
        "web_footnote",
        "passport_footnote",
        "passport_full_width",
    )

    search_fields = ("title",)

    ordering = (
        "group__order",
        "order",
    )

    def get_changelist_formset(
        self, request: HttpRequest, **kwargs: Any
    ) -> type[forms.BaseModelFormSet]:
        formset = super().get_changelist_formset(request, **kwargs)
        # Reuse the group options across rows of this request only.
        group = formset.form.base_fields["group"]
        if isinstance(group, forms.ModelChoiceField):
            group.choices = [choice for choice in group.iterator(group)]
        return formset


@admin.register(ProductSpecification)
class ProductSpecificationAdmin(BaseAdmin):
    list_display = (
        "product",
        "name",
        "value",
        "passport_value",
        "unit",
        "effective_from",
    )

    list_filter = (
        "product",
        "name",
    )

    list_select_related = (
        "product",
        "name",
        "unit",
    )

    ordering = (
        "product_id",
        "name_id",
        "-effective_from",
    )


class ProductSpecificationInline(admin.TabularInline):
    model = ProductSpecification
    fk_name = "product"
    extra = 0

    fields = (
        "name",
        "value",
        "passport_value",
        "unit",
        "effective_from",
        "new_version",
    )

    readonly_fields = ("new_version",)

    can_delete = True
    show_change_link = True

    # Показываем все версии: старые даты тоже можно редактировать и удалять.
    ordering = ("name__group__order", "name__order", "-effective_from", "-pk")

    @admin.display(description="Новая версия")
    def new_version(
        self,
        obj: ProductSpecification,
    ) -> str:
        if not obj.pk:
            return "—"

        url = reverse(
            "admin:catalog_productspecification_add",
            current_app=self.admin_site.name,
        )

        params: dict[str, str | int] = {
            "product": obj.product_id,
            "name": obj.name_id,
            "value": obj.value,
        }

        if obj.unit_id is not None:
            params["unit"] = obj.unit_id

        return format_html(
            '<a href="{}">➕ Новая версия</a>',
            f"{url}?{urlencode(params)}",
        )


@admin.register(DescriptionItem)
class DescriptionItemAdmin(BaseAdmin):
    list_display = ("order", "title")
    ordering = ("order", "title")
    list_display_links = ("title",)
    list_editable = ("order",)


class ProductDescriptionInline(admin.TabularInline):
    model = ProductDescription
    extra = 0


class ProductUnitInline(admin.TabularInline):
    model = ProductUnit
    fk_name = "product"
    extra = 0


class ProductPalletInline(admin.TabularInline):
    model = ProductPallet
    fk_name = "product"
    extra = 0


class PurchasePriceHistoryInline(admin.TabularInline):
    model = PurchasePriceHistory
    fk_name = "product"
    extra = 0


class SalesObjectChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj: ConstructionObject) -> str:
        return f"{obj.customer.name} — {obj.name} (#{obj.pk})"


class SalesPriceInlineForm(forms.ModelForm):
    construction_object = SalesObjectChoiceField(
        label="Объект",
        queryset=ConstructionObject.objects.select_related("customer").order_by(
            "customer__name", "name", "pk"
        ),
    )


class SalePriceHistoryInline(admin.TabularInline):
    form = SalesPriceInlineForm
    model = SalesPriceHistory
    fk_name = "product"
    extra = 0

    def get_queryset(self, request: HttpRequest) -> QuerySet[SalesPriceHistory]:
        return (
            super()
            .get_queryset(request)
            .select_related("product", "construction_object")
        )


@admin.register(Product)
class ProductAdmin(BaseAdmin):
    list_display = (
        "name",
        "for_web",
    )
    inlines = [
        SalePriceHistoryInline,
        PurchasePriceHistoryInline,
        ProductUnitInline,
        ProductPalletInline,
        ProductDescriptionInline,
        ProductSpecificationInline,
    ]
    list_editable = ("for_web",)
