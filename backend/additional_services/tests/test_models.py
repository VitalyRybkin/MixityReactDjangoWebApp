"""Test database constraints and validation for transport requests and items."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from additional_services.models import AdditionalServiceItem, AdditionalServiceRequest
from core.tests.utils import TestLoggerMixin
from logistic.models import Carrier
from order.tests.factories import ConstructionObjectFactory


class TestAdditionalServiceRequestModel(TestCase, TestLoggerMixin):
    """Exercise constraints enforced when saving a service request."""

    def test_database_rejects_missing_provider(self) -> None:
        """Enforce the provider constraint at the database level."""
        self._logger_header("MODEL: AdditionalServiceRequest provider constraint")
        construction_object = ConstructionObjectFactory.create()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                AdditionalServiceRequest.objects.create(
                    direction="site_work",
                    construction_object=construction_object,
                    carrier=None,
                )
        self._logger_success("Request without a provider rejected", "IntegrityError")


class TestAdditionalServiceItemModel(TestCase, TestLoggerMixin):
    request: AdditionalServiceRequest

    @classmethod
    def setUpTestData(cls) -> None:
        cls.request = AdditionalServiceRequest.objects.create(
            direction="delivery",
            construction_object=ConstructionObjectFactory.create(),
            carrier=Carrier.objects.create(name="Перевозчик"),
        )

    def item(self, quantity: Decimal) -> AdditionalServiceItem:
        return AdditionalServiceItem(
            request=self.request,
            name="Перевозка",
            quantity=quantity,
            cost_per_unit=Decimal("1000"),
        )

    def test_quantity_validation_accepts_tenths_and_zero(self) -> None:
        self._logger_header("MODEL: ADDITIONAL SERVICE ITEM ACCEPTS ZERO AND TENTHS")
        for quantity in (Decimal("0"), Decimal("0.5000"), Decimal("12.7")):
            with self.subTest(quantity=quantity):
                item = self.item(quantity)
                item.full_clean()
                item.save()
                item.refresh_from_db()
                self.assertEqual(item.quantity, quantity)
                self.assertEqual(item.category, "transport")
                self._logger_success(
                    "quantity", f"Saved {quantity} on a transport item"
                )

    def test_quantity_validation_rejects_negative_and_off_step_values(self) -> None:
        self._logger_header("MODEL: ADDITIONAL SERVICE ITEM QUANTITY VALIDATION")
        for quantity in (Decimal("-0.1"), Decimal("0.55")):
            with self.subTest(quantity=quantity):
                with self.assertRaises(ValidationError) as raised:
                    self.item(quantity).full_clean()
                self.assertIn("quantity", raised.exception.message_dict)
                self._logger_success(
                    "quantity", f"Model validation rejected {quantity}"
                )

    def test_database_rejects_negative_quantity(self) -> None:
        self._logger_header("MODEL: ADDITIONAL SERVICE ITEM QUANTITY CONSTRAINT")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.item(Decimal("-0.1")).save()
        self._logger_success("quantity", "Database rejected a negative quantity")
