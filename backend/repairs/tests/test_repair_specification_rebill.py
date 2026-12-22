from collections.abc import Callable
from decimal import Decimal
from typing import Any
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from core.tests.utils import TestLoggerMixin
from order.models import ConstructionObject, RentalContract
from order.tests.factories import ConstructionObjectFactory, RentalContractFactory
from repairs.models import RepairCompany
from repairs.models.repair_request import (
    RepairPart,
    RepairRequest,
    RepairService,
    RepairSpecification,
)
from repairs.services.specification_items import sync_specification_items


class TestRepairSpecificationRebill(TestCase, TestLoggerMixin):
    user: User
    company: RepairCompany
    site: ConstructionObject
    contract: RentalContract
    service: RepairService
    part: RepairPart

    list_url = "/api/repair/requests/"

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = get_user_model().objects.create_superuser(username="repairs-admin")
        cls.company = RepairCompany.objects.create(name="Repair company")
        cls.site = ConstructionObjectFactory.create()
        cls.contract = RentalContractFactory.create(customer=cls.site.customer)
        cls.service = RepairService.objects.create(name="Diagnostic")
        cls.part = RepairPart.objects.create(name="Replacement part")

    def setUp(self) -> None:
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.context = {
            "repair_company": self.company.pk,
            "construction_object": self.site.pk,
            "rental_contract": self.contract.pk,
        }
        self.service_data = {
            "service": self.service.pk,
            "quantity": "3.00",
            "price_per_item": "100.00",
            "is_rebillable": True,
            "rebill_amount": "200.00",
        }
        self.part_data = {
            "part": self.part.pk,
            "quantity": "2.00",
            "price_per_item": "12.55",
            "is_rebillable": True,
            "rebill_amount": "40.05",
        }

    def create_repair(self, *rows: dict) -> RepairRequest:
        response = self.api.post(
            self.list_url, {**self.context, "specifications": rows}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        return RepairRequest.objects.get(pk=response.data["id"])

    def test_create_and_read_independent_amounts_and_totals(self) -> None:
        self._logger_header(
            "REPAIR REIMBURSEMENT: SEPARATE EXPENSE AND REIMBURSEMENT TOTALS"
        )
        disabled = {
            **self.service_data,
            "is_rebillable": False,
            "rebill_amount": "500.00",
        }
        zero = {**self.service_data, "quantity": "0.00", "rebill_amount": "0.00"}
        repair = self.create_repair(self.service_data, self.part_data, disabled, zero)
        rows = list(repair.specifications.order_by("pk"))
        self.assertEqual(
            [row.rebill_amount for row in rows],
            [Decimal("200.00"), Decimal("40.05"), Decimal("0.00"), Decimal("0.00")],
        )

        detail = self.api.get(f"{self.list_url}{repair.pk}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        by_id = {row["id"]: row for row in detail.data["specifications"]}
        self.assertEqual(by_id[rows[0].pk]["rebill_amount"], "200.00")
        self.assertEqual(by_id[rows[2].pk]["rebill_amount"], "0.00")
        summary = self.api.get(self.list_url).data["results"][0]
        self.assertEqual(summary["parts_sum"], "25.10")
        self.assertEqual(summary["services_sum"], "600.00")
        for data in (detail.data, summary):
            self.assertEqual(data["request_sum"], "625.10")
            self.assertEqual(data["rebillable_sum"], "240.05")
        self._logger_success(
            "Reimbursement",
            "Detail and list returned separate totals for the saved rows",
        )

    def test_detail_totals_reflect_the_same_rows_as_the_response(self) -> None:
        self._logger_header("REPAIR REIMBURSEMENT: CONSISTENT DETAIL TOTALS")
        repair = self.create_repair(self.service_data)
        specifications = repair.specifications.all()
        updated = False

        def update_before_prefetch(
            execute: Callable[[str, Any, bool, dict[str, Any]], Any],
            sql: str,
            params: Any,
            many: bool,
            context: dict[str, Any],
        ) -> Any:
            nonlocal updated
            if not updated and sql.startswith(
                'SELECT "repairs_repairspecification"."id"'
            ):
                updated = True
                specifications.update(
                    price_per_item=Decimal("50.00"), rebill_amount=Decimal("30.00")
                )
            return execute(sql, params, many, context)

        with connection.execute_wrapper(update_before_prefetch):
            detail = self.api.get(f"{self.list_url}{repair.pk}/")
        self.assertTrue(updated)
        self.assertEqual(detail.status_code, 200, detail.data)
        [row] = detail.data["specifications"]
        self.assertEqual(row["price_per_item"], "50.00")
        self.assertEqual(row["rebill_amount"], "30.00")
        self.assertEqual(detail.data["request_sum"], "150.00")
        self.assertEqual(detail.data["rebillable_sum"], "30.00")
        self._logger_success(
            "Reimbursement",
            "Detail totals matched the specification fetched after the edit",
        )

    @skipUnless(
        connection.vendor == "postgresql", "Requires PostgreSQL numeric precision"
    )
    def test_postgres_preserves_full_amount_precision_in_rows_and_totals(self) -> None:
        self._logger_header("REPAIR REIMBURSEMENT: POSTGRESQL AMOUNT PRECISION")
        amount = "99999999999999999.99"
        row = {**self.service_data, "rebill_amount": amount}
        repair = self.create_repair(row, row)
        detail = self.api.get(f"{self.list_url}{repair.pk}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual(
            [row["rebill_amount"] for row in detail.data["specifications"]],
            [amount, amount],
        )
        self.assertEqual(detail.data["rebillable_sum"], "199999999999999999.98")
        export = self.api.get(f"{self.list_url}export/")
        self.assertEqual(export.status_code, 200, export.data)
        self.assertEqual(export.data[0]["rebillable_sum"], "199999999999999999.98")
        self._logger_success(
            "Reimbursement",
            "Detail and export preserved every digit at the maximum line amount",
        )

    @skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL numeric NaN")
    def test_postgres_rejects_nonfinite_reimbursement_at_database_boundary(
        self,
    ) -> None:
        self._logger_header("REPAIR REIMBURSEMENT: REJECT NONFINITE REIMBURSEMENT")
        repair = self.create_repair(self.service_data)
        row = repair.specifications.get()

        with self.assertRaises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE repairs_repairspecification "
                    "SET rebill_amount = 'NaN'::numeric WHERE id = %s",
                    [row.pk],
                )

        row.refresh_from_db()
        self.assertEqual(row.rebill_amount, Decimal("200.00"))
        self._logger_success(
            "Reimbursement",
            "PostgreSQL rejected a nonfinite amount and retained the saved value",
        )

    def test_patch_preserves_ids_amounts_and_archived_context(self) -> None:
        self._logger_header(
            "REPAIR REIMBURSEMENT: PRESERVE SPECIFICATION AND ARCHIVED CONTEXT ON PATCH"
        )
        repair = self.create_repair(self.service_data, self.part_data)
        service = repair.specifications.get(service=self.service)
        part = repair.specifications.get(part=self.part)
        type(self.site).objects.filter(pk=self.site.pk).update(is_active=False)
        RentalContractFactory.create(customer=self.site.customer)
        detail_url = f"{self.list_url}{repair.pk}/"

        for patch in (
            {"description": "Unrelated edit"},
            {
                "specifications": [
                    {"id": service.pk, "quantity": "4.00"},
                    {"id": part.pk},
                ],
            },
            {
                "specifications": [
                    {"part": self.part.pk, "quantity": "3.00"},
                    {"id": service.pk, "price_per_item": "90.00"},
                ],
            },
        ):
            response = self.api.patch(detail_url, patch, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(
                set(repair.specifications.values_list("pk", flat=True)),
                {service.pk, part.pk},
            )
            service.refresh_from_db()
            part.refresh_from_db()
            self.assertEqual(service.rebill_amount, Decimal("200.00"))
            self.assertEqual(part.rebill_amount, Decimal("40.05"))
        repair.refresh_from_db()
        self.assertEqual(repair.construction_object_id, self.site.pk)
        self.assertEqual(repair.rental_contract_id, self.contract.pk)
        self.assertEqual(service.quantity, Decimal("4.00"))
        self.assertEqual(service.price_per_item, Decimal("90.00"))
        self.assertEqual(part.quantity, Decimal("3.00"))

        updated = self.api.patch(
            detail_url,
            {
                "specifications": [
                    {"id": service.pk},
                    {"id": part.pk, "rebill_amount": "5.25"},
                ]
            },
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        part.refresh_from_db()
        self.assertEqual(part.rebill_amount, Decimal("5.25"))
        self.assertEqual(part.part_id, self.part.pk)
        self.assertEqual(part.quantity, Decimal("3.00"))

        disabled = self.api.patch(
            detail_url,
            {
                "specifications": [
                    {"id": service.pk, "is_rebillable": False},
                    {"id": part.pk},
                ]
            },
            format="json",
        )
        self.assertEqual(disabled.status_code, 200, disabled.data)
        service.refresh_from_db()
        self.assertEqual(service.rebill_amount, Decimal("0.00"))
        self.assertFalse(service.is_rebillable)
        self._logger_success(
            "Reimbursement",
            "PATCH retained row identity, saved amounts, and archived relations",
        )

    def test_patch_rejects_foreign_and_duplicate_ids(self) -> None:
        self._logger_header(
            "REPAIR REIMBURSEMENT: REJECT FOREIGN AND DUPLICATE SPECIFICATION IDS"
        )
        repair = self.create_repair(self.service_data)
        other = self.create_repair(self.service_data)
        row = repair.specifications.get()
        for ids in ([other.specifications.get().pk], [row.pk, row.pk]):
            with self.subTest(ids=ids):
                response = self.api.patch(
                    f"{self.list_url}{repair.pk}/",
                    {
                        "specifications": [
                            {"id": pk, "rebill_amount": "1.00"} for pk in ids
                        ]
                    },
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn("id", response.data["errors"]["specifications"][-1])
                row.refresh_from_db()
                self.assertEqual(row.rebill_amount, Decimal("200.00"))
        self._logger_success(
            "Reimbursement",
            "Invalid IDs returned HTTP 400 and left the saved amount intact",
        )

    def test_put_preserves_omitted_fields_on_existing_and_historical_rows(self) -> None:
        self._logger_header("REPAIR REIMBURSEMENT: PRESERVE HISTORICAL FIELDS ON PUT")
        repair = self.create_repair(self.service_data, self.part_data)
        service = repair.specifications.get(service=self.service)
        part = repair.specifications.get(part=self.part)
        repair.specifications.filter(pk=service.pk).update(
            quantity=Decimal("1.25"), price_per_item=None
        )
        url = f"{self.list_url}{repair.pk}/"
        for historical_price in ({}, {"price_per_item": None}):
            with self.subTest(historical_price=historical_price):
                response = self.api.put(
                    url,
                    {
                        "repair_company": self.company.pk,
                        "specifications": [
                            {"id": service.pk, **historical_price},
                            {"id": part.pk, "price_per_item": "13.25"},
                        ],
                    },
                    format="json",
                )
                self.assertEqual(response.status_code, 200, response.data)
                service.refresh_from_db()
                part.refresh_from_db()
                self.assertEqual(service.service_id, self.service.pk)
                self.assertEqual(service.quantity, Decimal("1.25"))
                self.assertIsNone(service.price_per_item)
                self.assertTrue(service.is_rebillable)
                self.assertEqual(service.rebill_amount, Decimal("200.00"))
                self.assertEqual(part.part_id, self.part.pk)
                self.assertEqual(part.quantity, Decimal("2.00"))
                self.assertEqual(part.price_per_item, Decimal("13.25"))
                self.assertTrue(part.is_rebillable)
                self.assertEqual(part.rebill_amount, Decimal("40.05"))
        self._logger_success(
            "Reimbursement",
            "PUT retained omitted quantities, prices, flags, and amounts",
        )

    def test_multipart_put_keeps_omitted_rebill_flag_and_amount(self) -> None:
        self._logger_header("REPAIR REIMBURSEMENT: PRESERVE REBILLING ON MULTIPART PUT")
        repair = self.create_repair(self.service_data)
        row = repair.specifications.get()
        response = self.api.put(
            f"{self.list_url}{repair.pk}/",
            {
                "repair_company": self.company.pk,
                "specifications[0]id": row.pk,
                "specifications[0]service": self.service.pk,
                "specifications[0]quantity": "2.75",
                "specifications[0]price_per_item": "120.00",
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 200, response.data)
        row.refresh_from_db()
        self.assertTrue(row.is_rebillable)
        self.assertEqual(row.rebill_amount, Decimal("200.00"))
        self.assertEqual(row.quantity, Decimal("2.75"))
        self.assertEqual(row.price_per_item, Decimal("120.00"))
        self._logger_success(
            "Reimbursement",
            "Multipart PUT changed the unit price and kept the rebilling fields",
        )

    def test_service_hundredths_in_detail_list_and_export_totals(self) -> None:
        repair = self.create_repair(
            {**self.service_data, "quantity": "2.75", "price_per_item": "1000.00"},
            self.part_data,
        )
        url = f"{self.list_url}{repair.pk}/"
        detail = self.api.get(url).data
        service = next(row for row in detail["specifications"] if row["service"])
        self.assertEqual(service["quantity"], "2.75")
        summary = self.api.get(self.list_url).data["results"][0]
        exported = self.api.get(f"{self.list_url}export/").data[0]
        for data in (detail, summary, exported):
            self.assertEqual(data["request_sum"], "2775.10")
            self.assertEqual(data["rebillable_sum"], "240.05")

    def test_list_expense_breakdown_uses_constant_queries(self) -> None:
        fractional = {**self.service_data, "quantity": "2.75", "price_per_item": "0.06"}
        expected = {
            self.create_repair().pk: ("0.00", "0.00"),
            self.create_repair(self.part_data).pk: ("25.10", "0.00"),
            self.create_repair(fractional).pk: ("0.00", "0.16"),
            self.create_repair(fractional, fractional).pk: ("0.00", "0.33"),
        }
        with self.assertNumQueries(3):
            response = self.api.get(self.list_url)
        self.assertEqual(response.status_code, 200, response.data)
        rows = response.data["results"]
        self.assertEqual(
            {row["id"]: (row["parts_sum"], row["services_sum"]) for row in rows},
            expected,
        )
        for row in rows:
            self.assertNotIn("specifications", row)
            detail = self.api.get(f"{self.list_url}{row['id']}/").data
            self.assertEqual(
                Decimal(row["parts_sum"]) + Decimal(row["services_sum"]),
                Decimal(detail["request_sum"]),
            )

    def test_service_expenses_round_half_even(self) -> None:
        repair = self.create_repair(
            {**self.service_data, "quantity": "2.75", "price_per_item": "0.06"}
        )
        detail = self.api.get(f"{self.list_url}{repair.pk}/").data
        self.assertEqual(detail["request_sum"], "0.16")

    def test_invalid_service_quantity_returns_bad_request(self) -> None:
        repair = self.create_repair(self.service_data)
        row = repair.specifications.get()
        for value in ("", "0.001", "2.751", "-0.01", "100000000", "NaN", "Infinity"):
            with self.subTest(value=value):
                response = self.api.patch(
                    f"{self.list_url}{repair.pk}/",
                    {"specifications": [{"id": row.pk, "quantity": value}]},
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.data)
                errors = response.data["errors"]["specifications"][0]["quantity"]
                if value == "2.751":
                    self.assertIn("Укажите количество услуги с шагом 0,01.", errors)
        row.refresh_from_db()
        self.assertEqual(row.quantity, Decimal("3.00"))

    def test_patch_normalizes_service_quantity_when_relation_is_omitted(self) -> None:
        self._logger_header("REPAIR REIMBURSEMENT: NORMALIZE QUANTITY ON ID-ONLY PATCH")
        repair = self.create_repair(self.service_data)
        row = repair.specifications.get()
        response = self.api.patch(
            f"{self.list_url}{repair.pk}/",
            {"specifications": [{"id": row.pk, "quantity": "2.7500"}]},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        row.refresh_from_db()
        self.assertEqual(row.quantity, Decimal("2.75"))
        self.assertEqual(row.rebill_amount, Decimal("200.00"))
        self._logger_success(
            "Reimbursement",
            "PATCH accepted trailing zeros and retained the reimbursement",
        )

    def test_idless_update_keeps_the_matching_duplicate_catalog_line(self) -> None:
        self._logger_header(
            "REPAIR REIMBURSEMENT: MATCH THE RETAINED CATALOG LINE WITHOUT AN ID"
        )
        repair = self.create_repair(
            self.service_data,
            {**self.service_data, "quantity": "2.00", "rebill_amount": "125.00"},
        )
        kept = repair.specifications.get(quantity=Decimal("2.00"))
        response = self.api.patch(
            f"{self.list_url}{repair.pk}/",
            {
                "specifications": [
                    {
                        "service": self.service.pk,
                        "quantity": "2.00",
                        "price_per_item": "100.00",
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        saved = repair.specifications.get()
        self.assertEqual(saved.pk, kept.pk)
        self.assertEqual(saved.rebill_amount, Decimal("125.00"))
        self._logger_success(
            "Reimbursement", "The matching duplicate kept its ID and reimbursement"
        )

    def test_idless_reorder_keeps_reimbursement_on_matching_duplicate(self) -> None:
        self._logger_header(
            "REPAIR REIMBURSEMENT: PRESERVE REIMBURSEMENT WHEN DUPLICATE LINES ARE REORDERED"
        )
        disabled = {**self.service_data, "is_rebillable": False}
        repair = self.create_repair(self.service_data, disabled)
        enabled_id = repair.specifications.get(is_rebillable=True).pk
        rows = [
            {key: value for key, value in row.items() if key != "rebill_amount"}
            for row in (disabled, self.service_data)
        ]
        response = self.api.put(
            f"{self.list_url}{repair.pk}/",
            {"repair_company": self.company.pk, "specifications": rows},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        enabled = repair.specifications.get(is_rebillable=True)
        self.assertEqual(enabled.pk, enabled_id)
        self.assertEqual(enabled.rebill_amount, Decimal("200.00"))
        self._logger_success(
            "Reimbursement", "Reordering retained the reimbursable row and its amount"
        )

    def test_explicit_null_id_creates_a_new_line_for_the_same_catalog_item(
        self,
    ) -> None:
        self._logger_header(
            "REPAIR REIMBURSEMENT: CREATE A NEW LINE WITH AN EXPLICIT NULL ID"
        )
        repair = self.create_repair(self.service_data)
        old_id = repair.specifications.get().pk
        response = self.api.patch(
            f"{self.list_url}{repair.pk}/",
            {
                "specifications": [
                    {
                        "id": None,
                        "service": self.service.pk,
                        "quantity": "3.00",
                        "price_per_item": "100.00",
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        row = repair.specifications.get()
        self.assertNotEqual(row.pk, old_id)
        self.assertFalse(row.is_rebillable)
        self.assertEqual(row.rebill_amount, Decimal("0.00"))
        self._logger_success(
            "Reimbursement",
            "The new catalog line received its own ID and a zero reimbursement",
        )

    def test_put_still_requires_quantity_and_price_for_new_rows(self) -> None:
        self._logger_header(
            "REPAIR REIMBURSEMENT: REQUIRE QUANTITY AND PRICE ON NEW PUT ROWS"
        )
        repair = self.create_repair(self.service_data)
        old_id = repair.specifications.get().pk
        for field in ("quantity", "price_per_item"):
            with self.subTest(field=field):
                row = {**self.part_data, "id": None}
                del row[field]
                response = self.api.put(
                    f"{self.list_url}{repair.pk}/",
                    {"repair_company": self.company.pk, "specifications": [row]},
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(field, response.data["errors"]["specifications"][0])
                self.assertEqual(repair.specifications.get().pk, old_id)
        self._logger_success(
            "Reimbursement",
            "PUT rejected incomplete new rows and retained the existing line",
        )

    def test_rejects_invalid_amounts_and_requires_new_rebillable_amount(self) -> None:
        self._logger_header("REPAIR REIMBURSEMENT: VALIDATE REIMBURSEMENT AMOUNTS")
        for amount in ("-0.01", "1.001", "100000000000000000.00", None):
            with self.subTest(amount=amount):
                response = self.api.post(
                    self.list_url,
                    {
                        **self.context,
                        "specifications": [
                            {**self.service_data, "rebill_amount": amount}
                        ],
                    },
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(
                    "rebill_amount", response.data["errors"]["specifications"][0]
                )
        row = {
            key: value
            for key, value in self.service_data.items()
            if key != "rebill_amount"
        }
        response = self.api.post(
            self.list_url, {**self.context, "specifications": [row]}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("rebill_amount", response.data["errors"]["specifications"][0])
        self._logger_success(
            "Reimbursement",
            "The API rejected invalid amounts and missing amounts on new rebillable rows",
        )

    def test_model_normalizes_using_fields_actually_written(self) -> None:
        self._logger_header("REPAIR REIMBURSEMENT: NORMALIZE AMOUNTS ON MODEL UPDATES")
        repair = self.create_repair(self.service_data)
        row = repair.specifications.get()
        row.is_rebillable = False
        row.rebill_amount = Decimal("10.00")
        row.save(update_fields=["rebill_amount"])
        row.refresh_from_db()
        self.assertTrue(row.is_rebillable)
        self.assertEqual(row.rebill_amount, Decimal("10.00"))

        row.is_rebillable = False
        row.save(update_fields=["is_rebillable"])
        row.refresh_from_db()
        self.assertEqual(row.rebill_amount, Decimal("0.00"))

        row.rebill_amount = Decimal("10.00")
        row.full_clean()
        self.assertEqual(row.rebill_amount, Decimal("0.00"))
        self._logger_success(
            "Reimbursement",
            "Model validation and saves used the effective rebilling flag",
        )

    def test_model_and_sync_validate_and_database_rejects_negative_amount(self) -> None:
        self._logger_header("REPAIR REIMBURSEMENT: REJECT INVALID REIMBURSEMENT WRITES")
        repair = self.create_repair(self.service_data)
        row = repair.specifications.get()
        for amount in (Decimal("-1.00"), Decimal("1.234")):
            with self.subTest(amount=amount):
                row.rebill_amount = amount
                with self.assertRaises(ValidationError):
                    row.save(update_fields=["rebill_amount"])
                with self.assertRaises(ValidationError):
                    sync_specification_items(
                        repair,
                        [
                            {
                                "service": self.service,
                                "quantity": Decimal("1.00"),
                                "is_rebillable": True,
                                "rebill_amount": amount,
                            }
                        ],
                    )

        with self.assertRaises(IntegrityError), transaction.atomic():
            RepairSpecification.objects.filter(pk=row.pk).update(
                rebill_amount=Decimal("-1.00")
            )
        row.refresh_from_db()
        self.assertEqual(row.rebill_amount, Decimal("200.00"))
        self._logger_success(
            "Reimbursement",
            "The model and sync rejected invalid amounts and the database blocked a negative write",
        )
