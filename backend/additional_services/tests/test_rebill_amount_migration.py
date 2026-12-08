"""Exercise transport-only migrations without losing historical specifications."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from django.apps.registry import Apps
from django.contrib.auth import get_user_model
from django.db import DEFAULT_DB_ALIAS, IntegrityError, connections, transaction
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APISimpleTestCase

from additional_services.routes import AdditionalServicesRoutes
from core.tests.utils import TestLoggerMixin

PRE_TRANSPORT_ONLY = "0006_alter_additionalservicerequest_options"
TRANSPORT_ONLY = "0007_transport_only"


class TestAdditionalServiceRebillAmountMigration(TestLoggerMixin, APISimpleTestCase):
    databases = {DEFAULT_DB_ALIAS}

    def setUp(self) -> None:
        super().setUp()
        # Apply the irreversible migration to an isolated database.
        original_connection = connections[DEFAULT_DB_ALIAS]
        directory = self.enterContext(TemporaryDirectory())
        self.migration_connection = DatabaseWrapper(
            {
                **original_connection.settings_dict,
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": str(Path(directory) / "additional-services.sqlite3"),
                "OPTIONS": {},
            },
            alias=DEFAULT_DB_ALIAS,
        )
        self.addCleanup(self.migration_connection.close)
        connections[DEFAULT_DB_ALIAS] = self.migration_connection
        self.addCleanup(connections.__setitem__, DEFAULT_DB_ALIAS, original_connection)

    def migrate(self, version: str) -> Apps:
        executor = MigrationExecutor(self.migration_connection)
        targets = [
            node
            for node in executor.loader.graph.leaf_nodes()
            if node[0] != "additional_services"
        ] + [("additional_services", version)]
        return executor.migrate(targets).apps

    def test_preserves_historical_totals_and_names_after_upgrade(self) -> None:
        self._logger_header("REBILL MIGRATION: HISTORICAL TOTALS AND NAMES")
        old_apps = self.migrate("0004_transportservice_and_more")

        customer = old_apps.get_model("order", "Customer").objects.create(
            name="Заказчик"
        )
        construction_object = old_apps.get_model(
            "order", "ConstructionObject"
        ).objects.create(customer_id=customer.pk, name="Объект")
        contract = old_apps.get_model("order", "RentalContract").objects.create(
            customer_id=customer.pk,
            contract_date=date(2026, 11, 25),
            contract_number="AS-LEGACY",
        )
        provider = old_apps.get_model("repairs", "RepairCompany").objects.create(
            name="Исполнитель"
        )
        service_request = old_apps.get_model(
            "additional_services", "AdditionalServiceRequest"
        ).objects.create(
            direction="site_work",
            construction_object_id=construction_object.pk,
            rental_contract_id=contract.pk,
            repair_company_id=provider.pk,
        )
        transport_service = old_apps.get_model(
            "additional_services", "TransportService"
        ).objects.create(name="Новое название перевозки", is_active=False)
        specialist_service = old_apps.get_model(
            "repairs", "RepairService"
        ).objects.create(
            name="Новое название монтажа", is_additional=True, is_active=False
        )
        old_item = old_apps.get_model("additional_services", "AdditionalServiceItem")
        old_items = old_item.objects.bulk_create(
            [
                old_item(
                    request_id=service_request.pk,
                    sort_order=0,
                    category="transport",
                    name="Историческая перевозка",
                    transport_service_id=transport_service.pk,
                    quantity="2.005",
                    cost_per_unit="3.00",
                    price_per_unit="1.00",
                    is_rebillable=True,
                ),
                old_item(
                    request_id=service_request.pk,
                    sort_order=1,
                    category="specialist",
                    name="Исторический монтаж",
                    service_id=specialist_service.pk,
                    quantity="3.000",
                    cost_per_unit="25.00",
                    price_per_unit="5000000000.01",
                    is_rebillable=True,
                ),
                old_item(
                    request_id=service_request.pk,
                    sort_order=2,
                    category="transport",
                    name="Подготовка транспорта",
                    quantity="2.500",
                    cost_per_unit="4.00",
                    price_per_unit="99.00",
                    is_rebillable=False,
                ),
                old_item(
                    request_id=service_request.pk,
                    sort_order=3,
                    category="specialist",
                    name="Осмотр",
                    quantity="2.000",
                    cost_per_unit="2.00",
                    price_per_unit="55.00",
                    is_rebillable=False,
                ),
            ]
        )

        apps = self.migrate(TRANSPORT_ONLY)
        saved = apps.get_model(
            "additional_services", "AdditionalServiceRequest"
        ).objects.get(pk=service_request.pk)
        items = list(saved.items.all())
        expected_amounts = [
            Decimal("2.01"),
            Decimal("15000000000.03"),
            Decimal("0.00"),
            Decimal("0.00"),
        ]
        self.assertEqual(saved.repair_company_id, provider.pk)
        self.assertEqual(saved.construction_object_id, construction_object.pk)
        self.assertEqual(saved.rental_contract_id, contract.pk)
        self.assertIsNone(saved.carrier_id)
        self.assertEqual([item.pk for item in items], [item.pk for item in old_items])
        self.assertEqual([item.rebill_amount for item in items], expected_amounts)
        self.assertEqual(
            sum(
                (item.quantity * item.cost_per_unit).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                for item in items
            ),
            Decimal("95.02"),
        )
        self.assertEqual(sum(expected_amounts), Decimal("15000000002.04"))
        self.assertEqual(items[0].name, "Историческая перевозка")
        self.assertEqual(items[0].transport_service_id, transport_service.pk)
        self.assertEqual(items[0].quantity, Decimal("2.005"))
        self.assertEqual(items[1].name, "Исторический монтаж")
        self.assertEqual(items[1].service_id, specialist_service.pk)
        self.assertEqual(items[1].category, "specialist")

        user_model = get_user_model()
        self.client.force_authenticate(
            user=user_model.objects.create_superuser(
                **{user_model.USERNAME_FIELD: "rebill_migration_admin"}, password="test"
            )
        )
        url = reverse(
            f"additional_services:{AdditionalServicesRoutes.DETAIL.name}",
            kwargs={"pk": service_request.pk},
        )
        self.assertEqual(self.client.get(url).status_code, status.HTTP_404_NOT_FOUND)
        self._logger_success(
            "Historical specification verified",
            "Provider, catalog references, quantities and line charges remain stored",
        )

    def test_preserves_carrier_precision_and_guards_reverse_after_zero(self) -> None:
        self._logger_header("REBILL MIGRATION: CARRIER PRECISION AND REVERSAL GUARD")
        old_apps = self.migrate(PRE_TRANSPORT_ONLY)
        customer = old_apps.get_model("order", "Customer").objects.create(name="Клиент")
        construction_object = old_apps.get_model(
            "order", "ConstructionObject"
        ).objects.create(customer_id=customer.pk, name="Объект перевозки")
        contract = old_apps.get_model("order", "RentalContract").objects.create(
            customer_id=customer.pk,
            contract_date=date(2026, 11, 25),
            contract_number="AS-CARRIER",
        )
        carrier = old_apps.get_model("logistic", "Carrier").objects.create(
            name="Перевозчик"
        )
        request = old_apps.get_model(
            "additional_services", "AdditionalServiceRequest"
        ).objects.create(
            direction="return",
            construction_object_id=construction_object.pk,
            rental_contract_id=contract.pk,
            carrier_id=carrier.pk,
        )
        original_item = old_apps.get_model(
            "additional_services", "AdditionalServiceItem"
        ).objects.create(
            request_id=request.pk,
            category="transport",
            name="Перевозка",
            quantity=Decimal("2.005"),
            cost_per_unit=Decimal("3.00"),
            rebill_amount=Decimal("10.00"),
            is_rebillable=True,
        )

        self.migrate(TRANSPORT_ONLY)
        old_apps = self.migrate(PRE_TRANSPORT_ONLY)
        old_item = old_apps.get_model("additional_services", "AdditionalServiceItem")
        self.assertEqual(
            old_item.objects.get(pk=original_item.pk).quantity, Decimal("2.005")
        )

        apps = self.migrate(TRANSPORT_ONLY)
        item = apps.get_model("additional_services", "AdditionalServiceItem")
        saved = item.objects.get(pk=original_item.pk)
        self.assertEqual(saved.request_id, request.pk)
        self.assertEqual(saved.request.carrier_id, carrier.pk)
        self.assertEqual(saved.quantity, Decimal("2.005"))
        self.assertEqual(saved.rebill_amount, Decimal("10.00"))

        values = {
            "request_id": request.pk,
            "name": "Погрузка",
            "cost_per_unit": Decimal("4.00"),
        }
        zero = item.objects.create(**values, quantity=0)
        self.assertGreater(zero.pk, original_item.pk)
        self.assertEqual(zero.category, "transport")
        with self.assertRaises(IntegrityError), transaction.atomic():
            item.objects.create(**values, quantity=Decimal("-0.1"))
        with self.assertRaisesMessage(RuntimeError, "zero-quantity"):
            self.migrate(PRE_TRANSPORT_ONLY)
        self.assertEqual(item.objects.get(pk=zero.pk).quantity, Decimal("0"))
        self._logger_success(
            "quantity",
            "Migration kept carrier precision and refused to reverse with zero",
        )
