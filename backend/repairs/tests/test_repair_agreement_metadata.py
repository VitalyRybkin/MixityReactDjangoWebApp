from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.db import IntegrityError, connection, connections, transaction
from django.db.models import ProtectedError
from django.test import TestCase, TransactionTestCase
from rest_framework.test import APIClient

from core.tests.utils import TestLoggerMixin
from order.models import Client, ConstructionObject, RentalContract
from order.tests.factories import (
    ClientFactory,
    ConstructionObjectFactory,
    RentalContractFactory,
)
from repairs.models import RepairCompany
from repairs.models.repair_request import (
    RepairRequest,
    RepairService,
    RepairSpecification,
)
from repairs.serializers.repair_request_serializers import RepairRequestWriteSerializer
from repairs.services.agreement_numbering import reserve_agreement_number

AGREEMENT_DATE = date(2026, 12, 1)


class TestRepairAgreementMetadata(TestCase, TestLoggerMixin):
    claimant: Client
    company: RepairCompany
    construction_object: ConstructionObject
    contract: RentalContract
    user: User

    @classmethod
    def setUpTestData(cls) -> None:
        cls.claimant = ClientFactory.create()
        cls.company = RepairCompany.objects.create(name="Repair company")
        cls.construction_object = ConstructionObjectFactory.create()
        cls.contract = RentalContractFactory.create(
            customer=cls.construction_object.customer
        )
        cls.user = get_user_model().objects.create_superuser(
            username="agreement-admin", password="test-password"
        )

    def setUp(self) -> None:
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.list_url = "/api/repair/requests/"
        self.payload = {
            "repair_company": self.company.pk,
            "construction_object": self.construction_object.pk,
            "rental_contract": self.contract.pk,
        }
        self.repair = RepairRequest.objects.create(
            repair_company=self.company,
            construction_object=self.construction_object,
            rental_contract=self.contract,
            created_by=self.user,
        )
        self.detail_url = f"{self.list_url}{self.repair.pk}/"
        self.metadata = {
            "agreement_number": 47,
            "agreement_date": AGREEMENT_DATE.isoformat(),
            "agreement_claimant": self.claimant.pk,
        }

    def assert_metadata(
        self, expected: tuple[int | None, date | None, int | None]
    ) -> None:
        self.repair.refresh_from_db()
        self.assertEqual(
            (
                self.repair.agreement_number,
                self.repair.agreement_date,
                self.repair.agreement_claimant_id,
            ),
            expected,
        )

    def store_agreement_fixture(self) -> tuple[int, date, int]:
        # Seed existing metadata without simulating PDF generation.
        RepairRequest.objects.filter(pk=self.repair.pk).update(
            agreement_number=47,
            agreement_date=AGREEMENT_DATE,
            agreement_claimant=self.claimant,
        )
        return (47, AGREEMENT_DATE, self.claimant.pk)

    def test_existing_request_with_no_metadata_is_valid(self) -> None:
        self._logger_header("REPAIR AGREEMENT: EXISTING REQUEST WITHOUT METADATA")
        self.repair.full_clean()
        self.assert_metadata((None, None, None))
        response = self.api.get(self.detail_url)
        self.assertEqual(response.status_code, 200, response.data)
        for field in (*self.metadata, "agreement_claimant_name"):
            self.assertIsNone(response.data[field])
        self._logger_success("agreement metadata", "Missing metadata is valid")

    def test_new_request_and_multiple_null_numbers(self) -> None:
        self._logger_header("REPAIR AGREEMENT: MULTIPLE REQUESTS WITHOUT NUMBERS")
        response = self.api.post(self.list_url, self.payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(
            RepairRequest.objects.filter(agreement_number__isnull=True).count(), 2
        )
        for field in self.metadata:
            self.assertIsNone(response.data[field])
        self._logger_success("agreement_number", "Multiple null numbers accepted")

    def test_database_enforces_number_uniqueness(self) -> None:
        self._logger_header("REPAIR AGREEMENT: UNIQUE NUMBERS")
        self.store_agreement_fixture()
        with self.assertRaises(IntegrityError), transaction.atomic():
            RepairRequest.objects.create(agreement_number=47)
        self._logger_success("agreement_number", "Duplicate number rejected")

    def test_write_serializer_marks_metadata_read_only(self) -> None:
        self._logger_header("REPAIR AGREEMENT: READ-ONLY METADATA")
        serializer = RepairRequestWriteSerializer(
            data={**self.payload, **self.metadata}
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        for field in self.metadata:
            self.assertTrue(serializer.fields[field].read_only)
            self.assertNotIn(field, serializer.validated_data)
        self._logger_success("agreement metadata", "Write serializer ignores metadata")

    def test_post_cannot_assign_agreement_metadata(self) -> None:
        self._logger_header("REPAIR AGREEMENT: METADATA ON REQUEST CREATION")
        response = self.api.post(
            self.list_url, {**self.payload, **self.metadata}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.repair = RepairRequest.objects.get(pk=response.data["id"])
        self.assert_metadata((None, None, None))
        self._logger_success("agreement metadata", "POST leaves metadata unset")

    def test_patch_and_put_cannot_change_or_clear_metadata(self) -> None:
        self._logger_header("REPAIR AGREEMENT: METADATA ON REQUEST UPDATES")
        expected = self.store_agreement_fixture()
        patch = self.api.patch(
            self.detail_url,
            {**dict.fromkeys(self.metadata), "description": "PATCH description"},
            format="json",
        )
        self.assertEqual(patch.status_code, 200, patch.data)
        self.assert_metadata(expected)
        self.assertEqual(self.repair.description, "PATCH description")

        put = self.api.put(
            self.detail_url,
            {
                **self.payload,
                "description": "PUT description",
                "agreement_number": 48,
                "agreement_date": "2026-12-02",
                "agreement_claimant": ClientFactory.create().pk,
            },
            format="json",
        )
        self.assertEqual(put.status_code, 200, put.data)
        self.assert_metadata(expected)
        self.assertEqual(self.repair.description, "PUT description")
        self._logger_success("agreement metadata", "PATCH and PUT preserve metadata")

    def test_patch_and_put_can_change_operation_after_agreement(self) -> None:
        self._logger_header("REPAIR AGREEMENT: CHANGE OPERATION AFTER ISSUE")
        expected = self.store_agreement_fixture()
        for method in (self.api.patch, self.api.put):
            for logistics_type in (*RepairRequest.LogisticsType.values, None):
                with self.subTest(
                    logistics_type=logistics_type, method=method.__name__
                ):
                    response = method(
                        self.detail_url,
                        {
                            **self.payload,
                            **dict.fromkeys(self.metadata),
                            "logistics_type": logistics_type,
                        },
                        format="json",
                    )
                    self.assertEqual(response.status_code, 200, response.data)
                    self.assert_metadata(expected)
                    self.assertEqual(self.repair.logistics_type, logistics_type)
                    self.repair.full_clean()
        self._logger_success(
            "logistics_type",
            "PATCH and PUT preserve issued metadata after changing operation",
        )

    def test_database_allows_agreement_metadata_for_logistics(self) -> None:
        self._logger_header("REPAIR AGREEMENT: LOGISTICS METADATA IN DATABASE")
        for logistics_type in RepairRequest.LogisticsType.values:
            with self.subTest(logistics_type=logistics_type):
                RepairRequest.objects.filter(pk=self.repair.pk).update(
                    logistics_type=logistics_type,
                    agreement_number=47,
                    agreement_date=AGREEMENT_DATE,
                    agreement_claimant=self.claimant,
                )
                self.assert_metadata((47, AGREEMENT_DATE, self.claimant.pk))
                self.assertEqual(self.repair.logistics_type, logistics_type)
                self.repair.full_clean()
        self._logger_success(
            "agreement metadata", "Logistics may keep issued agreement metadata"
        )

    def test_changing_operation_after_print_still_validates_context(self) -> None:
        self._logger_header("REPAIR AGREEMENT: VALIDATION AFTER PRINT")
        expected = self.store_agreement_fixture()
        response = self.api.patch(
            self.detail_url,
            {"logistics_type": "delivery", "repair_company": self.company.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assert_metadata(expected)

        for new_type in ("pickup", "replacement", None, "delivery"):
            with self.subTest(new_type=new_type):
                response = self.api.patch(
                    self.detail_url,
                    {
                        "logistics_type": new_type,
                        "repair_company": self.company.pk,
                        "description": "Updated after agreement",
                    },
                    format="json",
                )
                self.assertEqual(response.status_code, 200, response.data)
                self.assert_metadata(expected)
                self.assertEqual(self.repair.logistics_type, new_type)
                self.repair.full_clean()

        for invalid, field in (
            ({"location": "workshop"}, "logistics_type"),
            ({"construction_object": None}, "construction_object"),
        ):
            with self.subTest(invalid=invalid):
                response = self.api.patch(self.detail_url, invalid, format="json")
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(field, response.data["errors"])
                self.assert_metadata(expected)
                self.assertEqual(self.repair.logistics_type, "delivery")

        response = self.api.patch(
            self.detail_url, {"rental_contract": None}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assert_metadata(expected)
        self.assertIsNone(self.repair.rental_contract_id)
        self._logger_success(
            "logistics_type", "Normal context checks survive agreement issue"
        )

    def test_stale_ordinary_update_preserves_all_agreement_metadata(self) -> None:
        self._logger_header("REPAIR AGREEMENT: UPDATE FROM A STALE INSTANCE")
        expected = self.store_agreement_fixture()
        serializer = RepairRequestWriteSerializer(
            self.repair, data={"description": "Ordinary update"}, partial=True
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.save().agreement_number, expected[0])
        self.assert_metadata(expected)
        self.assertEqual(self.repair.description, "Ordinary update")
        self._logger_success("agreement metadata", "Stale update preserves metadata")

    def test_unchecking_deleting_and_reenabling_rebilling_preserve_metadata(
        self,
    ) -> None:
        self._logger_header("REPAIR AGREEMENT: METADATA AFTER REBILLING CHANGES")
        expected = self.store_agreement_fixture()
        service = RepairService.objects.create(name="Repair service")
        RepairSpecification.objects.create(
            repair_request=self.repair,
            service=service,
            quantity=1,
            is_rebillable=True,
            rebill_amount=10,
        )

        for specifications, has_rebillable_items in [
            (
                [{"service": service.pk, "quantity": "1.00", "is_rebillable": False}],
                False,
            ),
            (
                [
                    {
                        "service": service.pk,
                        "quantity": "1.00",
                        "is_rebillable": True,
                        "rebill_amount": "10.00",
                    }
                ],
                True,
            ),
            ([], False),
            (
                [
                    {
                        "service": service.pk,
                        "quantity": "1.00",
                        "is_rebillable": True,
                        "rebill_amount": "12.00",
                    }
                ],
                True,
            ),
        ]:
            with self.subTest(specifications=specifications):
                response = self.api.patch(
                    self.detail_url, {"specifications": specifications}, format="json"
                )
                self.assertEqual(response.status_code, 200, response.data)
                self.assert_metadata(expected)
                self.assertEqual(
                    self.repair.specifications.count(), len(specifications)
                )
                response = self.api.get(self.list_url)
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(
                    response.data["results"][0]["has_rebillable_items"],
                    has_rebillable_items,
                )
        self._logger_success("agreement metadata", "Rebilling preserves metadata")

    def test_archived_claimant_is_readable_and_protected(self) -> None:
        self._logger_header("REPAIR AGREEMENT: ARCHIVED CLAIMANT")
        self.store_agreement_fixture()
        self.claimant.is_active = False
        self.claimant.save(update_fields=["is_active"])
        response = self.api.get(self.detail_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["agreement_claimant"], self.claimant.pk)
        self.assertEqual(response.data["agreement_claimant_name"], self.claimant.name)
        with self.assertRaises(ProtectedError):
            self.claimant.delete()
        self._logger_success(
            "agreement_claimant", "Archived claimant is readable and protected"
        )


@skipUnless(
    connection.vendor == "postgresql", "Requires PostgreSQL sequences and row locks"
)
class TestPostgresAgreementNumbering(TransactionTestCase, TestLoggerMixin):
    def store_metadata(
        self, repair: RepairRequest, number: int, claimant: Client
    ) -> None:
        repair.agreement_number = number
        repair.agreement_date = AGREEMENT_DATE
        repair.agreement_claimant = claimant
        repair.save(
            update_fields=["agreement_number", "agreement_date", "agreement_claimant"]
        )

    def test_reservation_requires_an_atomic_block(self) -> None:
        self._logger_header("REPAIR AGREEMENT: ATOMIC NUMBER RESERVATION")
        repair = RepairRequest.objects.create()
        with self.assertRaisesRegex(RuntimeError, "atomic transaction"):
            reserve_agreement_number(repair.pk)
        self._logger_success("agreement_number", "Reservation requires a transaction")

    def test_number_cannot_be_changed_cleared_or_reused_after_deletion(self) -> None:
        self._logger_header("REPAIR AGREEMENT: NUMBER IMMUTABILITY AND DELETION")
        repair = RepairRequest.objects.create()
        claimant = ClientFactory.create()
        with transaction.atomic():
            repair, number = reserve_agreement_number(repair.pk)
            self.store_metadata(repair, number, claimant)
        for replacement in (number + 1, None):
            with self.subTest(replacement=replacement):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    RepairRequest.objects.filter(pk=repair.pk).update(
                        agreement_number=replacement
                    )

        repair.delete()
        another = RepairRequest.objects.create()
        with transaction.atomic():
            _, next_number = reserve_agreement_number(another.pk)
        self.assertGreater(next_number, number)
        self._logger_success(
            "agreement_number", "Issued number is immutable and cannot be reused"
        )

    def test_rollback_discards_metadata_and_consumes_sequence_value(self) -> None:
        self._logger_header("REPAIR AGREEMENT: FIRST RESERVATION ROLLBACK")
        repair = RepairRequest.objects.create()
        claimant = ClientFactory.create()
        with self.assertRaisesRegex(ValueError, "rollback"), transaction.atomic():
            locked, number = reserve_agreement_number(repair.pk)
            self.store_metadata(locked, number, claimant)
            raise ValueError("rollback")

        repair.refresh_from_db()
        self.assertIsNone(repair.agreement_number)
        self.assertIsNone(repair.agreement_date)
        self.assertIsNone(repair.agreement_claimant_id)
        with transaction.atomic():
            _, next_number = reserve_agreement_number(repair.pk)
        self.assertGreater(next_number, number)
        self._logger_success(
            "agreement_number", "Rollback clears metadata and consumes the number"
        )

    def test_concurrent_transactions_reserve_distinct_numbers_for_distinct_repairs(
        self,
    ) -> None:
        self._logger_header("REPAIR AGREEMENT: CONCURRENT RESERVATIONS ACROSS REPAIRS")
        repairs = [RepairRequest.objects.create() for _ in range(4)]
        barrier = Barrier(len(repairs))

        def reserve(pk: int) -> int:
            try:
                with transaction.atomic():
                    barrier.wait(timeout=10)
                    _, number = reserve_agreement_number(pk)
                    barrier.wait(timeout=10)
                    return number
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(repairs)) as executor:
            numbers = list(executor.map(reserve, [repair.pk for repair in repairs]))
        self.assertEqual(len(set(numbers)), len(repairs))
        self._logger_success("agreement_number", "Each repair receives a unique number")

    def test_rollback_of_repeated_reservation_preserves_saved_metadata(self) -> None:
        self._logger_header("REPAIR AGREEMENT: REPEATED RESERVATION ROLLBACK")
        repair = RepairRequest.objects.create()
        claimant = ClientFactory.create()
        with transaction.atomic():
            locked, number = reserve_agreement_number(repair.pk)
            self.store_metadata(locked, number, claimant)

        with self.assertRaisesRegex(ValueError, "rollback"), transaction.atomic():
            locked, repeated_number = reserve_agreement_number(repair.pk)
            self.assertEqual(repeated_number, number)
            locked.agreement_date = date(2026, 12, 2)
            locked.agreement_claimant = ClientFactory.create()
            locked.save(update_fields=["agreement_date", "agreement_claimant"])
            raise ValueError("rollback")

        repair.refresh_from_db()
        self.assertEqual(repair.agreement_number, number)
        self.assertEqual(repair.agreement_date, AGREEMENT_DATE)
        self.assertEqual(repair.agreement_claimant_id, claimant.pk)
        self._logger_success("agreement metadata", "Rollback preserves saved metadata")

    def test_concurrent_transactions_reuse_the_number_for_the_same_repair(self) -> None:
        self._logger_header("REPAIR AGREEMENT: CONCURRENT RESERVATIONS FOR ONE REPAIR")
        repair = RepairRequest.objects.create()
        claimant = ClientFactory.create()
        barrier = Barrier(2)

        def reserve_and_store() -> int:
            try:
                with transaction.atomic():
                    barrier.wait(timeout=10)
                    locked, number = reserve_agreement_number(repair.pk)
                    self.store_metadata(locked, number, claimant)
                    return number
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(reserve_and_store)
            second = executor.submit(reserve_and_store)
            self.assertEqual(first.result(), second.result())
        repair.refresh_from_db()
        self.assertEqual(repair.agreement_number, first.result())
        self._logger_success("agreement_number", "Both transactions use one number")
