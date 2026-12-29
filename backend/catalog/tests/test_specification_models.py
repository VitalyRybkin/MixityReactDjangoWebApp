from datetime import date
from decimal import Decimal
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import Client, RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from catalog.admin.product_admin import ProductSpecificationInline
from catalog.models import AppUnit, Product, ProductSpecification, ProductUnit
from catalog.tests.api.factories import (
    ProductFactory,
    ProductSpecificationFactory,
    ProductSpecNameFactory,
    ProductUnitFactory,
    SpecificationGroupFactory,
)

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "actual", ["0,40", "0", "170±20", "Fкз25", "Отсутствие трещин"]
)
def test_edit_actual_result_on_existing_version(actual: str) -> None:
    row = ProductSpecificationFactory.create(unit=None, value="Не более 0,5")
    assert row.passport_value == ""
    row.passport_value = actual
    row.full_clean()
    row.save(update_fields=["passport_value"])
    saved = ProductSpecification.objects.get(product=row.product, name=row.name)
    assert (saved.pk, saved.effective_from) == (row.pk, row.effective_from)
    assert (saved.value, saved.passport_value) == ("Не более 0,5", actual)


def test_version_and_length_constraints() -> None:
    row = ProductSpecificationFactory.create(
        unit=None, effective_from=date(2027, 1, 1), passport_value="x" * 128
    )
    row.full_clean()
    row.passport_value += "x"
    with pytest.raises(ValidationError) as error:
        row.full_clean()
    assert "passport_value" in error.value.message_dict
    with pytest.raises(IntegrityError), transaction.atomic():
        ProductSpecification.objects.create(
            product=row.product,
            name=row.name,
            effective_from=row.effective_from,
            value="0",
        )
    next_version = ProductSpecification.objects.create(
        product=row.product, name=row.name, effective_from=date(2027, 2, 1), value="0"
    )
    assert next_version.passport_value == ""


def test_independent_formatting_defaults() -> None:
    name = ProductSpecNameFactory.create()
    assert not (name.web_footnote or name.passport_footnote or name.passport_full_width)
    name.to_web = False
    name.web_footnote = True
    name.passport_full_width = True
    name.full_clean()
    name.save()
    name.refresh_from_db()
    assert name.web_footnote and name.passport_full_width
    assert not (name.to_web or name.to_passport or name.passport_footnote)


def test_admin_new_version_only_prefills_confirmed_fields() -> None:
    row = ProductSpecificationFactory.create(
        unit=AppUnit.objects.create(title="%"),
        value="Не менее 95",
        passport_value="96,6",
    )
    inline = ProductSpecificationInline(Product, admin.site)
    assert inline.fields == (
        "name",
        "value",
        "passport_value",
        "unit",
        "effective_from",
        "new_version",
    )
    url = unescape(inline.new_version(row).split('"')[1])
    assert parse_qs(urlsplit(url).query) == {
        "product": [str(row.product_id)],
        "name": [str(row.name_id)],
        "value": [row.value],
        "unit": [str(row.unit_id)],
    }


@pytest.mark.parametrize(
    ("code", "label"),
    [
        ("minute", "мин"),
        ("hour", "ч"),
        ("month", "мес."),
        ("mm/m", "мм/м"),
        ("kg/m2/min0.5", "кг/(м²·мин⁰·⁵)"),
        ("cycle", "цикл"),
        ("kg/m3", "кг/м³"),
        ("kg/m2", "кг/м²"),
    ],
)
def test_technical_unit(code: str, label: str) -> None:
    # Exercise creation even if the data migration already seeded this title.
    AppUnit.objects.filter(title=code).delete()
    unit = AppUnit.objects.create(title=code)
    assert unit.get_title_display() == label
    assert not unit.is_weight_based and unit.to_kg_factor == 1
    for field, invalid in [("is_weight_based", True), ("to_kg_factor", 2)]:
        setattr(unit, field, invalid)
        with pytest.raises(ValidationError) as error:
            unit.save()
        assert field in error.value.message_dict
        unit.refresh_from_db()

    product = ProductFactory.create()
    assert unit not in product.allowed_order_units()
    assert unit not in ProductFactory.create(is_piece_based=False).allowed_order_units()
    with pytest.raises(ValidationError):
        ProductUnit.objects.create(product=product, unit=unit, value=25)
    kg = AppUnit(title="kilogram", is_weight_based=True)
    with pytest.raises(ValidationError):
        product.convert(1, unit, kg)
    with pytest.raises(ValidationError):
        product.convert(1, kg, unit)
    pack = ProductUnitFactory.create(product=product)
    pack.unit = unit
    with pytest.raises(ValidationError):
        pack.save()


@pytest.mark.parametrize(("code", "factor"), [("kilogram", 1), ("ton", 1000)])
def test_weight_validation_and_package_conversion(code: str, factor: int) -> None:
    weight = AppUnit.objects.create(
        title=code, is_weight_based=True, to_kg_factor=factor
    )
    pack = ProductUnitFactory.create(value=25)
    assert pack.product.convert(2, pack.unit, weight) == Decimal(50) / factor
    assert pack.product.convert(1, weight, pack.unit) == (factor + 24) // 25
    weight.is_weight_based = False
    with pytest.raises(ValidationError):
        weight.full_clean()
    weight.is_weight_based = True
    weight.to_kg_factor = factor + 1
    with pytest.raises(ValidationError):
        weight.full_clean()


def test_admin_changelist_query_counts(admin_client: Client) -> None:
    names = reverse("admin:catalog_productspecname_changelist")
    rows = reverse("admin:catalog_productspecification_changelist")

    def count(url: str) -> int:
        with CaptureQueriesContext(connection) as queries:
            response = admin_client.get(url)
            assert response.status_code == 200
        return len(queries)

    ProductSpecificationFactory.create(unit=None)
    count(names)
    count(rows)
    before = (count(names), count(rows))
    ProductSpecificationFactory.create_batch(9, unit=None)
    assert (count(names), count(rows)) == before


def test_admin_edit_group_and_inline_result(
    admin_client: Client, admin_user: User
) -> None:
    row = ProductSpecificationFactory.create(unit=None, value="0,40")
    group = SpecificationGroupFactory.create()
    url = reverse("admin:catalog_productspecname_changelist")
    result = admin_client.post(
        url,
        {
            "form-TOTAL_FORMS": 1,
            "form-INITIAL_FORMS": 1,
            "form-0-id": row.name_id,
            "form-0-group": group.pk,
            "form-0-order": 9,
            "form-0-to_passport": "on",
            "form-0-web_footnote": "on",
            "form-0-passport_footnote": "on",
            "form-0-passport_full_width": "on",
            "_save": "Save",
        },
    )
    assert result.status_code == 302
    row.name.refresh_from_db()
    assert row.name.group == group and row.name.order == 9
    assert row.name.to_passport and not row.name.to_web
    assert (
        row.name.web_footnote
        and row.name.passport_footnote
        and row.name.passport_full_width
    )
    request = RequestFactory().get("/")
    request.user = admin_user
    inline = ProductSpecificationInline(Product, admin.site)
    formset = inline.get_formset(request, row.product)
    forms = formset(
        instance=row.product,
        data={
            "specs-TOTAL_FORMS": 1,
            "specs-INITIAL_FORMS": 1,
            "specs-0-id": row.pk,
            "specs-0-name": row.name_id,
            "specs-0-value": row.value,
            "specs-0-passport_value": "0,30",
            "specs-0-effective_from": row.effective_from.isoformat(),
        },
    )
    assert forms.is_valid(), forms.errors
    forms.save()
    saved = row.product.specs.get()
    assert (saved.pk, saved.value, saved.passport_value) == (row.pk, "0,40", "0,30")
    link = unescape(inline.new_version(saved).split('"')[1])
    add = admin_client.get(link)
    assert add.status_code == 200
    assert add.context["adminform"].form["value"].value() == "0,40"
    assert not add.context["adminform"].form["passport_value"].value()


def test_legacy_technical_unit_cannot_convert_weight() -> None:
    # The migration intentionally preserves existing configurations, including
    # legacy rows that were not validated under the new choices.
    unit, _ = AppUnit.objects.get_or_create(title="minute")
    AppUnit.objects.filter(pk=unit.pk).update(is_weight_based=True, to_kg_factor=9)
    unit.refresh_from_db()
    product = ProductFactory.create()
    kg = AppUnit(title="kilogram", is_weight_based=True)
    with pytest.raises(ValidationError):
        product.convert(1, unit, kg)
    with pytest.raises(ValidationError):
        product.convert(1, kg, unit)
