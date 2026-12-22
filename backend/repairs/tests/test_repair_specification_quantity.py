from decimal import Decimal

from django.core.exceptions import ValidationError
from django.http import QueryDict
from django.test import TestCase

from core.tests.utils import TestLoggerMixin
from repairs.models import RepairCompany
from repairs.models.repair_request import (
    RepairPart,
    RepairRequest,
    RepairService,
    RepairSpecification,
)
from repairs.serializers.repair_request_serializers import RepairRequestWriteSerializer
from repairs.serializers.repair_specification_serializer import (
    RepairSpecificationWriteSerializer,
)
from repairs.services.specification_items import sync_specification_items


class TestRepairSpecificationQuantity(TestCase, TestLoggerMixin):
    company: RepairCompany
    service: RepairService
    part: RepairPart
    repair: RepairRequest

    @classmethod
    def setUpTestData(cls) -> None:
        cls.company = RepairCompany.objects.create(name="Repair company")
        cls.service = RepairService.objects.create(name="Inspection")
        cls.part = RepairPart.objects.create(name="Replacement part")
        cls.repair = RepairRequest.objects.create(
            location="workshop", repair_company=cls.company
        )

    def test_service_values_are_preserved_by_nested_save(self) -> None:
        self._logger_header("REPAIR SPECIFICATION: SAVE NESTED SERVICE QUANTITIES")
        quantities = [
            0,
            "0.0",
            "0.01",
            "0.05",
            "0.25",
            "0.5",
            "0.5000",
            "0.51",
            "1",
            "1.5",
            "2.75",
            "2.750",
            "2.7500",
            "12.7",
            "99999999.99",
        ]
        serializer = RepairRequestWriteSerializer(
            data={
                "location": "workshop",
                "repair_company": self.company.pk,
                "specifications": [
                    {
                        "service": self.service.pk,
                        "quantity": quantity,
                        "price_per_item": "35.10",
                    }
                    for quantity in quantities
                ],
            }
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        repair = serializer.save()
        self.assertEqual(
            list(
                repair.specifications.order_by("pk").values_list("quantity", flat=True)
            ),
            [Decimal(str(quantity)) for quantity in quantities],
        )
        for item in repair.specifications.all():
            item.full_clean()
        self.assertEqual(
            repair.specifications.filter(quantity=Decimal("0.5")).first().quantity
            * Decimal("35.10"),
            Decimal("17.55"),
        )
        self._logger_success(
            "quantity", "Nested save preserved zero and fractional service quantities"
        )

    def test_invalid_service_values_are_rejected_by_serializer_and_model(self) -> None:
        self._logger_header("REPAIR SPECIFICATION: REJECT INVALID SERVICE QUANTITIES")
        for quantity in (
            "-0.01",
            "0.001",
            "2.751",
            "0.5001",
            "100000000",
            "NaN",
            "Infinity",
        ):
            with self.subTest(quantity=quantity):
                serializer = RepairSpecificationWriteSerializer(
                    data={
                        "service": self.service.pk,
                        "quantity": quantity,
                        "price_per_item": "35.10",
                    }
                )
                self.assertFalse(serializer.is_valid())
                self.assertIn("quantity", serializer.errors)

                item = RepairSpecification(
                    repair_request=self.repair,
                    service=self.service,
                    quantity=Decimal(quantity),
                )
                with self.assertRaises(ValidationError) as error:
                    item.full_clean()
                self.assertIn("quantity", error.exception.message_dict)
                with self.assertRaises(ValidationError) as error:
                    item.save()
                self.assertIn("quantity", error.exception.message_dict)
                self._logger_success(
                    "quantity", f"Serializer and model rejected {quantity}"
                )

    def test_part_quantity_keeps_existing_range_and_precision(self) -> None:
        self._logger_header("REPAIR SPECIFICATION: PART QUANTITY RANGE AND PRECISION")
        for quantity, valid in (
            ("0", False),
            ("0.5", False),
            ("1", True),
            ("1.25", True),
            ("1.250", False),
        ):
            with self.subTest(quantity=quantity):
                serializer = RepairSpecificationWriteSerializer(
                    data={
                        "part": self.part.pk,
                        "quantity": quantity,
                        "price_per_item": "35.10",
                    }
                )
                self.assertEqual(serializer.is_valid(), valid, serializer.errors)
                if not valid:
                    self.assertIn("quantity", serializer.errors)
                outcome = "accepted" if valid else "rejected"
                self._logger_success("quantity", f"{quantity} {outcome}")

    def test_replacing_items_in_patch_requires_quantity(self) -> None:
        self._logger_header("REPAIR SPECIFICATION: REQUIRE QUANTITY ON REPLACEMENT")
        serializer = RepairRequestWriteSerializer(
            self.repair,
            data={"specifications": [{"service": self.service.pk}]},
            partial=True,
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("quantity", serializer.errors["specifications"][0])
        self._logger_success("quantity", "Replacement item without a quantity rejected")

    def test_invalid_bulk_sync_preserves_existing_items(self) -> None:
        self._logger_header("REPAIR SPECIFICATION: INVALID BULK SYNC")
        original = RepairSpecification.objects.create(
            repair_request=self.repair,
            service=self.service,
            quantity=0,
        )
        with self.assertRaises(ValidationError):
            sync_specification_items(
                self.repair, [{"service": self.service, "quantity": Decimal("0.551")}]
            )
        self.assertEqual(list(self.repair.specifications.all()), [original])
        self._logger_success("quantity", "Invalid bulk sync preserved the item")

    def test_service_quantity_accepts_trailing_zeros_from_form_input(self) -> None:
        self._logger_header("REPAIR SPECIFICATION: TRAILING ZEROS IN FORM INPUT")
        serializer = RepairSpecificationWriteSerializer(
            data=QueryDict(
                f"service={self.service.pk}&quantity=0.5000&price_per_item=35.10"
            )
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["quantity"], Decimal("0.5"))
        self._logger_success("quantity", "Form input 0.5000 validated as 0.5")

    def test_type_change_validates_quantity_that_will_be_persisted(self) -> None:
        self._logger_header("REPAIR SPECIFICATION: VALIDATE QUANTITY ON TYPE CHANGE")
        item = RepairSpecification.objects.create(
            repair_request=self.repair,
            part=self.part,
            quantity=Decimal("-1.00"),
        )
        item.service = self.service
        item.part = None
        item.quantity = Decimal("1.5")
        with self.assertRaises(ValidationError) as error:
            item.save(update_fields=["service", "part"])
        self.assertIn("quantity", error.exception.message_dict)
        self._logger_success(
            "quantity", "Type change rejected the invalid stored service quantity"
        )

    def test_unrelated_saves_preserve_historical_quantities(self) -> None:
        self._logger_header("REPAIR SPECIFICATION: PRESERVE HISTORICAL QUANTITIES")
        item = RepairSpecification.objects.create(
            repair_request=self.repair, service=self.service, quantity=1
        )
        specs = RepairSpecification.objects.filter(pk=item.pk)
        specs.update(quantity=Decimal("-1.00"))

        deferred = specs.only("price_per_item").get()
        deferred.price_per_item = Decimal("17.55")
        with self.assertNumQueries(1):
            deferred.save()

        item.refresh_from_db()
        item.price_per_item = Decimal("20.00")
        item.save()
        item.refresh_from_db()
        self.assertEqual(item.quantity, Decimal("-1.00"))
        self.assertEqual(item.price_per_item, Decimal("20.00"))
        self._logger_success("quantity", "Price updates preserved the quantity")
