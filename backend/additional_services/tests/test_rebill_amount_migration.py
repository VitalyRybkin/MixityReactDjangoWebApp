"""Exercise the rebill amount migration with saved specifications and an API edit."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.db import DEFAULT_DB_ALIAS, connections
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APISimpleTestCase

from additional_services.routes import AdditionalServicesRoutes
from core.tests.utils import TestLoggerMixin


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

    def test_preserves_historical_totals_and_names_when_editing_migrated_items(
        self,
    ) -> None:
        self._logger_header("REBILL MIGRATION: HISTORICAL TOTALS AND NAMES")
        executor = MigrationExecutor(self.migration_connection)
        old_targets = [
            node
            for node in executor.loader.graph.leaf_nodes()
            if node[0] != "additional_services"
        ] + [("additional_services", "0004_transportservice_and_more")]
        old_apps = executor.migrate(old_targets).apps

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
        old_item.objects.bulk_create(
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

        executor = MigrationExecutor(self.migration_connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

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
        record = self.client.get(url)
        self.assertEqual(record.status_code, status.HTTP_200_OK, record.data)
        items = record.data["items"]
        expected_amounts = ["2.01", "15000000000.03", "0.00", "0.00"]
        self.assertEqual([item["rebill_amount"] for item in items], expected_amounts)
        self.assertEqual(record.data["totals"]["cost"], "95.02")
        self.assertEqual(record.data["totals"]["charge"], "15000000002.04")

        items[0].update(quantity="4.000", cost_per_unit="7.00")
        items[1].update(quantity="2.500", cost_per_unit="40.00")
        edited = self.client.patch(url, {"items": items}, format="json")
        self.assertEqual(edited.status_code, status.HTTP_200_OK, edited.data)
        self.assertEqual(
            [item["rebill_amount"] for item in edited.data["items"]], expected_amounts
        )
        self.assertEqual(edited.data["items"][0]["name"], "Историческая перевозка")
        self.assertEqual(
            edited.data["items"][0]["transport_service"], transport_service.pk
        )
        self.assertEqual(edited.data["items"][1]["name"], "Исторический монтаж")
        self.assertEqual(edited.data["items"][1]["service"], specialist_service.pk)
        self.assertEqual(edited.data["totals"]["cost"], "142.00")
        self.assertEqual(edited.data["totals"]["charge"], "15000000002.04")
        self._logger_success(
            "Migrated specification verified",
            "Editing preserves charges and historical item names",
        )
