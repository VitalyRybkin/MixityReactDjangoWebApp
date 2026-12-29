from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from django.apps.registry import Apps
from django.db import DEFAULT_DB_ALIAS, connections
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase

PREVIOUS = "0026_object_sales_prices"
SCHEMA = "0027_extend_product_specification_and_units"
POPULATE = "0028_populate_specification_units"
UNITS = {"minute", "hour", "month", "mm/m", "kg/m2/min0.5", "cycle"}


class TestSpecificationMigrations(SimpleTestCase):
    databases = {DEFAULT_DB_ALIAS}

    def setUp(self) -> None:
        original = connections[DEFAULT_DB_ALIAS]
        directory = self.enterContext(TemporaryDirectory())
        self.db = DatabaseWrapper(
            {
                **original.settings_dict,
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": str(Path(directory) / "catalog.sqlite3"),
                "OPTIONS": {},
            },
            alias=DEFAULT_DB_ALIAS,
        )
        self.addCleanup(self.db.close)
        connections[DEFAULT_DB_ALIAS] = self.db
        self.addCleanup(connections.__setitem__, DEFAULT_DB_ALIAS, original)

    def migrate(self, version: str) -> Apps:
        return MigrationExecutor(self.db).migrate([("catalog", version)]).apps

    def test_existing_rows_defaults_reversal_and_reapplication(self) -> None:
        before = self.migrate(PREVIOUS)
        group = before.get_model("catalog", "ProductGroup").objects.create(
            name="G", order=1
        )
        product = before.get_model("catalog", "Product").objects.create(
            name="P", title="P", product_group=group
        )
        spec_group = before.get_model("catalog", "SpecificationGroup").objects.create(
            name="S"
        )
        name = before.get_model("catalog", "ProductSpecName").objects.create(
            group=spec_group,
            order=1,
            title="Показатель",
            to_web=False,
            to_passport=True,
        )
        # Simulate a locally configured unit that predates the new choices.
        minute = before.get_model("catalog", "AppUnit").objects.create(
            title="minute", is_weight_based=True, to_kg_factor=9
        )
        day = date(2026, 1, 1)
        row = before.get_model("catalog", "ProductSpecification").objects.create(
            product=product, name=name, value="0,40", effective_from=day, unit=minute
        )
        passport = before.get_model("catalog", "QualityPassport").objects.create(
            product=product,
            number=123,
            batch_number=Decimal("3.120"),
            issue_date=day,
            production_date=day,
            quantity=Decimal("2.000"),
        )
        order = before.get_model("order", "Order").objects.create(order_date=day)
        assignment = before.get_model("order", "OrderItem").objects.create(
            order=order,
            product=product,
            quality_passport=passport,
            piece_based_quantity=1,
        )
        original = (
            before.get_model("catalog", "QualityPassport")
            .objects.values()
            .get(pk=passport.pk)
        )

        after = self.migrate(POPULATE)
        current = after.get_model("catalog", "ProductSpecification").objects.get(
            pk=row.pk
        )
        assert current.passport_value == ""
        assert (
            current.value,
            current.product_id,
            current.name_id,
            current.unit_id,
            current.effective_from,
        ) == ("0,40", product.pk, name.pk, minute.pk, day)
        assert current.name.to_passport and not current.name.to_web
        assert not current.name.web_footnote
        assert not current.name.passport_footnote
        assert not current.name.passport_full_width
        assert (
            after.get_model("catalog", "QualityPassport")
            .objects.values()
            .get(pk=passport.pk)
            == original
        )

        item = after.get_model("order", "OrderItem").objects.get(pk=assignment.pk)
        assert (item.order_id, item.product_id, item.quality_passport_id) == (
            order.pk,
            product.pk,
            passport.pk,
        )

        def units(apps: Apps) -> list:
            return list(
                apps.get_model("catalog", "AppUnit")
                .objects.filter(title__in=UNITS)
                .order_by("title")
                .values_list("title", "pk", "is_weight_based", "to_kg_factor")
            )

        seeded = units(after)
        assert {title for title, *_ in seeded} == UNITS
        assert ("minute", minute.pk, True, 9) in seeded
        assert all(
            (weight, factor) == (False, 1)
            for title, _, weight, factor in seeded
            if title != "minute"
        )
        assert units(self.migrate(SCHEMA)) == seeded
        assert units(self.migrate(POPULATE)) == seeded
        assert units(self.migrate(PREVIOUS)) == seeded
