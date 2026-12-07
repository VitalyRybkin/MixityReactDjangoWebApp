"""Exercise additional service validation, filtering and permissions."""

import json
from datetime import date
from decimal import Decimal
from typing import cast
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.reverse import reverse
from rest_framework.test import APITestCase

from additional_services.models import AdditionalServiceItem, AdditionalServiceRequest
from additional_services.routes import AdditionalServicesRoutes
from core.tests.authentication_tests import AuthenticationContractMixin
from core.tests.permission_tests import PermissionContractMixin
from core.tests.utils import TestLoggerMixin
from logistic.models import Carrier
from order.models import ConstructionObject, RentalContract
from order.tests.factories import ConstructionObjectFactory


class TestAdditionalServicesAPI(
    PermissionContractMixin,
    AuthenticationContractMixin,
    TestLoggerMixin,
    APITestCase,
):
    """Exercise the REST API with authenticated requests and saved fixtures."""

    permission_model = AdditionalServiceRequest

    def setUp(self) -> None:
        """Create an authorized client and related records for each test."""
        super().setUp()
        user_model = get_user_model()
        # Works with custom USERNAME_FIELD as well as Django's default auth.User.
        user = user_model.objects.create(
            **{user_model.USERNAME_FIELD: "additional_services_admin"}
        )
        user.is_active = True
        user.is_staff = True
        user.is_superuser = True
        user.save()
        self.client.force_authenticate(user=user)
        self.url = reverse(
            f"additional_services:{AdditionalServicesRoutes.LIST_CREATE.name}"
        )
        self.export_url = reverse(
            f"additional_services:{AdditionalServicesRoutes.EXPORT.name}"
        )
        self.obj = cast(ConstructionObject, ConstructionObjectFactory())
        self.other_obj = cast(ConstructionObject, ConstructionObjectFactory())
        self.carrier = Carrier.objects.create(name="Перевозчик А")
        self.contract = RentalContract.objects.create(
            customer=self.obj.customer,
            contract_date=date(2026, 11, 25),
            contract_number="TEST-AS-1",
            is_active=True,
        )
        self.other_contract = RentalContract.objects.create(
            customer=self.other_obj.customer,
            contract_date=date(2026, 11, 25),
            contract_number="TEST-AS-2",
            is_active=True,
        )

    def item(
        self,
        name: str = "Работа манипулятора",
        quantity: str = "2.000",
        cost: str = "1000.00",
        amount: str = "1500.00",
        rebill: bool = True,
    ) -> dict[str, str | bool]:
        """Build a specification row in the API’s expected format."""
        return dict(
            name=name,
            quantity=quantity,
            cost_per_unit=cost,
            rebill_amount=amount,
            is_rebillable=rebill,
        )

    def payload(self, **changes: object) -> dict[str, object]:
        """Build a valid request payload with optional field overrides."""
        data: dict[str, object] = dict(
            direction="site_work",
            status="open",
            service_date="2026-11-25",
            construction_object=self.obj.pk,
            rental_contract=self.contract.pk,
            carrier=self.carrier.pk,
            description="Перестановка силосов",
            items=[self.item()],
        )
        data.update(changes)
        return data

    def create(self, **changes: object) -> Response:
        """Submit a request creation payload to the API."""
        return cast(
            Response,
            self.client.post(self.url, self.payload(**changes), format="json"),
        )

    def detail_url(self, pk: int) -> str:
        return reverse(
            f"additional_services:{AdditionalServicesRoutes.DETAIL.name}",
            kwargs={"pk": pk},
        )

    def test_create_carrier_only_transport(self) -> None:
        """Create a transport request and verify its totals and customer."""
        self._logger_header(f"ENDPOINT POST: {self.url}")
        response = self.create()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["carrier"], self.carrier.pk)
        self.assertEqual(response.data["carrier_name"], self.carrier.name)
        self.assertEqual(response.data["construction_object"], self.obj.pk)
        self.assertEqual(response.data["rental_contract"], self.contract.pk)
        self.assertFalse(
            {
                "provider_name",
                "provider_type",
                "service_type",
                "composition",
                "repair_company",
            }
            & response.data.keys()
        )
        self.assertFalse({"category", "service"} & response.data["items"][0].keys())
        self.assertEqual(response.data["totals"]["cost"], "2000.00")
        self.assertEqual(response.data["totals"]["charge"], "1500.00")
        self.assertEqual(response.data["totals"]["margin"], "-500.00")
        self.assertEqual(response.data["items"][0]["rebill_amount"], "1500.00")
        self.assertNotIn("price_per_unit", response.data["items"][0])
        self.assertEqual(response.data["customer"], self.obj.customer_id)
        self._logger_success(
            "Carrier transport request created",
            "HTTP 201, customer and totals verified",
        )

    def test_delivery_and_return_require_items(self) -> None:
        self._logger_header("TRANSPORT ITEMS: DELIVERY AND RETURN")
        for direction in ("delivery", "return"):
            with self.subTest(direction=direction):
                response = self.create(direction=direction, items=[])
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("items", response.data["errors"])
                self._logger_success(direction, "HTTP 400, items required")

    def test_carrier_is_required_and_must_exist(self) -> None:
        self._logger_header("TRANSPORT CARRIER: REQUIRED AND EXISTING")
        missing = self.payload()
        del missing["carrier"]
        for payload in (
            missing,
            self.payload(carrier=None),
            self.payload(carrier=999999),
        ):
            with self.subTest(carrier=payload.get("carrier")):
                response = self.client.post(self.url, payload, format="json")
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("carrier", response.data["errors"])
                self._logger_success(
                    "carrier", f"HTTP 400 for {payload.get('carrier', 'missing')!r}"
                )

    def test_repair_company_and_specialist_fields_are_rejected(self) -> None:
        self._logger_header("TRANSPORT REQUEST: RETIRED REPAIR FIELDS")
        rejected_request = self.create(repair_company=1)
        self.assertEqual(rejected_request.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("repair_company", rejected_request.data["errors"])
        self._logger_success("repair_company", "HTTP 400, field rejected")

        for field, value in (("category", "specialist"), ("service", 1)):
            with self.subTest(field=field):
                response = self.create(items=[{**self.item(), field: value}])
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn(field, response.data["errors"]["items"][0])
                self._logger_success(field, "HTTP 400, retired item field rejected")

        self.assertFalse(AdditionalServiceRequest.objects.exists())

    def test_old_carrier_payload_can_send_empty_repair_fields(self) -> None:
        self._logger_header("TRANSPORT REQUEST: LEGACY CARRIER PAYLOAD")
        response = self.create(
            repair_company=None,
            items=[{**self.item(), "category": "transport", "service": None}],
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self._logger_success("HTTP 201", "Empty repair fields accepted")

    def test_contract_must_match_construction_object_customer(self) -> None:
        """Reject a rental contract belonging to another customer."""
        self._logger_header(f"ENDPOINT POST: {self.url}")
        response = self.create(rental_contract=self.other_contract.pk)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("rental_contract", response.data["errors"])
        self._logger_success("Contract from another customer rejected", "HTTP 400")

    def test_contract_is_required_for_work_at_site(self) -> None:
        """Reject site work with no rental contract."""
        self._logger_header(f"ENDPOINT POST: {self.url}")
        response = self.create(rental_contract=None)
        self.assertEqual(
            response.status_code, status.HTTP_400_BAD_REQUEST, response.data
        )
        self.assertIn("rental_contract", response.data["errors"])
        self._logger_success("Contract required", "HTTP 400")

    def test_missing_or_empty_items_are_rejected(self) -> None:
        self._logger_header("TRANSPORT ITEMS: MISSING AND EMPTY SPECIFICATIONS")
        payload = self.payload()
        del payload["items"]
        for data in (payload, self.payload(items=[])):
            response = self.client.post(self.url, data, format="json")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn("items", response.data["errors"])
        self._logger_success("HTTP 400", "Missing and empty items rejected")

    def test_zero_and_fractional_quantities_preserve_cost_and_line_charges(
        self,
    ) -> None:
        self._logger_header("TRANSPORT QUANTITY: ZERO AND FRACTIONAL VALUES")
        response = self.create(
            items=[
                self.item(quantity="0", cost="99.99", amount="2.50"),
                self.item(quantity="0.5", cost="35.11", amount="20.00"),
                self.item(quantity="1", cost="1.00", amount="99.00", rebill=False),
                self.item(quantity="1.5", cost="0.00", amount="3.00"),
                self.item(quantity="12.700", cost="0.00", amount="4.00"),
            ],
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(
            [row["quantity"] for row in response.data["items"]],
            ["0.000", "0.500", "1.000", "1.500", "12.700"],
        )
        self.assertEqual(
            response.data["totals"],
            {
                "cost": "18.56",
                "charge": "29.50",
                "margin": "10.94",
                "by_category": {
                    "transport": {
                        "cost": "18.56",
                        "charge": "29.50",
                        "margin": "10.94",
                        "count": 5,
                    },
                },
            },
        )
        self.assertEqual(
            list(
                AdditionalServiceItem.objects.filter(
                    request_id=response.data["id"]
                ).values_list("quantity", "rebill_amount")
            ),
            [
                (Decimal("0"), Decimal("2.50")),
                (Decimal("0.5"), Decimal("20.00")),
                (Decimal("1"), Decimal("0.00")),
                (Decimal("1.5"), Decimal("3.00")),
                (Decimal("12.7"), Decimal("4.00")),
            ],
        )
        self._logger_success("HTTP 201", "Quantities, costs, and line charges verified")

    def test_invalid_quantity_is_reported_at_the_item(self) -> None:
        self._logger_header("TRANSPORT QUANTITY: ITEM VALIDATION")
        for quantity in ("-0.1", "0.55", "1.25", "0.5001", "10000000", "invalid"):
            with self.subTest(quantity=quantity):
                response = self.create(items=[self.item(quantity=quantity)])
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("quantity", response.data["errors"]["items"][0])
                self._logger_success("quantity", f"HTTP 400 for {quantity!r}")
        self.assertFalse(AdditionalServiceRequest.objects.exists())

    def test_json_number_keeps_all_digits_until_validation(self) -> None:
        self._logger_header("TRANSPORT QUANTITY: JSON DECIMAL PRECISION")
        payload = self.payload(items=[self.item(quantity="quantity-token")])
        body = json.dumps(payload)

        rejected = self.client.post(
            self.url,
            body.replace('"quantity-token"', "0.50000000000000001"),
            content_type="application/json",
        )
        self.assertEqual(rejected.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("quantity", rejected.data["errors"]["items"][0])
        self.assertFalse(AdditionalServiceRequest.objects.exists())

        accepted = self.client.post(
            self.url,
            body.replace('"quantity-token"', "0.5"),
            content_type="application/json",
        )
        self.assertEqual(accepted.status_code, status.HTTP_201_CREATED, accepted.data)
        self.assertEqual(accepted.data["items"][0]["quantity"], "0.500")
        self._logger_success(
            "quantity", "Accepted 0.5 and rejected 0.50000000000000001"
        )

    def test_partial_item_replacement_requires_quantity(self) -> None:
        self._logger_header("TRANSPORT ITEMS: QUANTITY REQUIRED ON REPLACEMENT")
        created = self.create()
        item = self.item()
        del item["quantity"]
        response = self.client.patch(
            self.detail_url(created.data["id"]), {"items": [item]}, format="json"
        )
        self.assertEqual(
            response.status_code, status.HTTP_400_BAD_REQUEST, response.data
        )
        self.assertIn("quantity", response.data["errors"]["items"][0])
        self.assertEqual(
            AdditionalServiceItem.objects.get(request_id=created.data["id"]).quantity,
            Decimal("2.000"),
        )
        self._logger_success(
            "HTTP 400", "Missing quantity rejected and original item preserved"
        )

    def test_rebill_amount_requires_a_nonnegative_value_in_cents(self) -> None:
        self._logger_header("REBILL AMOUNT: INVALID VALUES")
        for amount in (None, "-0.01", "1.001", "invalid"):
            with self.subTest(amount=amount):
                item = self.item()
                if amount is None:
                    del item["rebill_amount"]
                else:
                    item["rebill_amount"] = amount
                response = self.create(items=[item])
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, response.data
                )
                self.assertIn("rebill_amount", response.data["errors"]["items"][0])
                self._logger_success("rebill_amount", f"HTTP 400 for {amount!r}")
        self.assertFalse(AdditionalServiceRequest.objects.exists())

    def test_rebill_amount_accepts_zero_when_enabled_and_omission_when_disabled(
        self,
    ) -> None:
        self._logger_header("REBILL AMOUNT: ZERO AND OMITTED VALUES")
        enabled = self.item(amount="0.00")
        disabled = self.item(rebill=False)
        del disabled["rebill_amount"]
        response = self.create(
            items=[enabled, disabled],
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(
            [row["rebill_amount"] for row in response.data["items"]], ["0.00", "0.00"]
        )
        self.assertEqual(
            [row["is_rebillable"] for row in response.data["items"]], [True, False]
        )
        self._logger_success("HTTP 201", "Explicit and default zero amounts saved")

    def test_update_specification_replaces_all_items(self) -> None:
        """Replace all saved rows when a new specification is supplied."""
        record = self.create()
        self.assertEqual(record.status_code, status.HTTP_201_CREATED)
        pk = record.data["id"]
        url = reverse(
            f"additional_services:{AdditionalServicesRoutes.DETAIL.name}",
            kwargs={"pk": pk},
        )
        self._logger_header(f"ENDPOINT PATCH: {url}")
        response = cast(
            Response,
            self.client.patch(
                url,
                {"items": [self.item(quantity="3.000", rebill=False)]},
                format="json",
            ),
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["totals"]["cost"], "3000.00")
        self.assertEqual(response.data["totals"]["charge"], "0.00")
        self.assertEqual(response.data["items"][0]["rebill_amount"], "0.00")
        self.assertEqual(AdditionalServiceItem.objects.filter(request_id=pk).count(), 1)
        self._logger_success(
            "Specification replaced", "HTTP 200, replacement row and totals verified"
        )

    def test_failed_specification_replacement_rolls_back_request_and_items(
        self,
    ) -> None:
        """Restore the request and its original rows when replacement insertion fails."""
        record = self.create(
            items=[self.item(), self.item(name="Second transport row")]
        )
        self.assertEqual(record.status_code, status.HTTP_201_CREATED, record.data)
        pk = record.data["id"]
        url = reverse(
            f"additional_services:{AdditionalServicesRoutes.DETAIL.name}",
            kwargs={"pk": pk},
        )
        service_request = AdditionalServiceRequest.objects.get(pk=pk)
        original_description = service_request.description
        items = AdditionalServiceItem.objects.filter(request_id=pk).order_by(
            "sort_order"
        )
        original_items = list(items.values())
        updated_description = "Replacement in progress"
        manager = AdditionalServiceItem.objects
        bulk_create = manager.bulk_create

        def insert_invalid_replacement(
            replacements: list[AdditionalServiceItem],
        ) -> list[AdditionalServiceItem]:
            """Trigger the quantity constraint after the update and deletion."""
            service_request.refresh_from_db()
            self.assertEqual(service_request.description, updated_description)
            self.assertFalse(items.exists())
            replacements[0].quantity = Decimal("-0.1")
            return bulk_create(replacements)

        self._logger_header(f"PATCH {url}: specification replacement rollback")
        with (
            patch.object(
                manager, "bulk_create", side_effect=insert_invalid_replacement
            ),
            self.assertLogs("core.api.exceptions", level="ERROR") as errors,
            self.assertLogs("django.request", level="ERROR"),
        ):
            response = self.client.patch(
                url,
                {"description": updated_description, "items": [self.item()]},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertTrue(
            any(
                entry.exc_info and isinstance(entry.exc_info[1], IntegrityError)
                for entry in errors.records
            ),
            "\n".join(errors.output),
        )
        service_request.refresh_from_db()
        self.assertEqual(service_request.description, original_description)
        self.assertEqual(list(items.values()), original_items)
        self._logger_success(
            "Specification replacement rolled back",
            "Original request description and both saved items restored",
        )

    def test_patch_without_items_preserves_specification(self) -> None:
        """Preserve existing rows when a PATCH omits the specification."""
        record = self.create()
        url = reverse(
            f"additional_services:{AdditionalServicesRoutes.DETAIL.name}",
            kwargs={"pk": record.data["id"]},
        )
        self._logger_header(f"ENDPOINT PATCH: {url}")
        response = cast(
            Response,
            self.client.patch(url, {"description": "Новый комментарий"}, format="json"),
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(response.data["items"]), 1)
        self.assertEqual(response.data["totals"]["cost"], "2000.00")
        self._logger_success(
            "Specification preserved", "HTTP 200, original item and cost retained"
        )

    def test_put_updates_carrier_and_customer_context_together(self) -> None:
        self._logger_header("TRANSPORT REQUEST: UPDATE CARRIER AND CUSTOMER CONTEXT")
        request = self.create()
        self.assertEqual(request.status_code, status.HTTP_201_CREATED)
        pk = request.data["id"]
        other_carrier = Carrier.objects.create(name="Перевозчик Б")
        url = self.detail_url(pk)

        response = self.client.put(
            url,
            self.payload(
                carrier=other_carrier.pk,
                direction="return",
                status="closed",
                closing_date="2026-11-28",
                construction_object=self.other_obj.pk,
                rental_contract=self.other_contract.pk,
                items=[self.item(quantity="0.5", cost="22.00", amount="30.00")],
            ),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["carrier"], other_carrier.pk)
        self.assertEqual(response.data["carrier_name"], other_carrier.name)
        self.assertEqual(response.data["direction"], "return")
        self.assertEqual(response.data["status"], "closed")
        self.assertEqual(response.data["closing_date"], "2026-11-28")
        self.assertEqual(response.data["customer"], self.other_obj.customer_id)
        self.assertEqual(response.data["rental_contract"], self.other_contract.pk)
        self.assertEqual(response.data["totals"]["cost"], "11.00")
        self.assertEqual(response.data["totals"]["charge"], "30.00")

        invalid = self.client.patch(
            url, {"construction_object": self.obj.pk}, format="json"
        )
        self.assertEqual(invalid.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("rental_contract", invalid.data["errors"])
        self.assertEqual(
            AdditionalServiceRequest.objects.get(pk=pk).construction_object_id,
            self.other_obj.pk,
        )
        self._logger_success(
            "PUT and PATCH", "Carrier and customer updated, contract mismatch rejected"
        )

    def test_filter_directions_and_item_name(self) -> None:
        self._logger_header(f"ENDPOINT GET: {self.url}")
        crane = self.item(name="Crane transport")
        delivery = self.create(direction="delivery", items=[crane])
        returned = self.create(direction="return", items=[crane])
        site = self.create(items=[self.item(name="Кран для объекта")])
        self.assertTrue(
            all(
                row.status_code == status.HTTP_201_CREATED
                for row in (delivery, returned, site)
            )
        )
        a, b, c = (row.data["id"] for row in (delivery, returned, site))
        for query, expected in (
            ("direction=delivery", [a]),
            ("direction=delivery,return", [a, b]),
            ("direction=delivery&direction=return", [a, b]),
            ("item_name=CRANE", [a, b]),
            ("item_name=Кран", [c]),
            ("direction=site_work&item_name=Кран", [c]),
            ("direction=return&item_name=Кран", []),
        ):
            with self.subTest(query=query):
                response = self.client.get(f"{self.url}?{query}")
                self.assertEqual(
                    response.status_code, status.HTTP_200_OK, response.data
                )
                self.assertEqual(
                    {row["id"] for row in response.data["results"]}, set(expected)
                )
                self._logger_success(query, "HTTP 200, expected requests returned")

    def test_rejects_retired_filters_on_list_and_export(self) -> None:
        self._logger_header("TRANSPORT FILTERS: RETIRED LIST AND EXPORT PARAMETERS")
        for field, value in (
            ("provider_type", "carrier"),
            ("service_type", "delivery_carrier"),
            ("composition", "transport_only"),
            ("item_category", "transport"),
            ("repair_company_id", "1"),
        ):
            with self.subTest(field=field):
                listed = self.client.get(self.url, {field: value})
                exported = self.client.get(self.export_url, {field: value})
                self.assertEqual(listed.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn(field, listed.data["errors"])
                self.assertEqual(exported.status_code, listed.status_code)
                self.assertEqual(exported.data, listed.data)
                self._logger_success(field, "HTTP 400 on list and export")

    def test_post_without_add_permission_returns_403(self) -> None:
        """Require add permission to create a service request."""
        self._logger_header(f"ENDPOINT POST: {self.url}")
        user = get_user_model().objects.create_user(
            username="additional_services_unprivileged",
            password="test_password",
        )
        self.client.force_authenticate(user=user)
        self.assertEqual(self.create().status_code, status.HTTP_403_FORBIDDEN)
        self._logger_success("Creation denied without add permission", "HTTP 403")

    def test_export_matches_list_filters_without_pagination(self) -> None:
        self._logger_header("EXPORT: FILTER PARITY AND PAGINATION")
        other_carrier = Carrier.objects.create(name="Перевозчик Б")
        delivery = self.create(direction="delivery", service_date="2026-11-23")
        returned = self.create(
            direction="return",
            status="closed",
            construction_object=self.other_obj.pk,
            rental_contract=self.other_contract.pk,
            service_date="2026-11-26",
        )
        site = self.create(
            carrier=other_carrier.pk,
            items=[self.item(name="Работа крана")],
        )
        for response in (delivery, returned, site):
            self.assertEqual(response.status_code, 201, response.data)
        a, b, c = (response.data["id"] for response in (delivery, returned, site))
        for query, expected in (
            ("date_from=2026-11-24&date_to=2026-11-25", [c]),
            ("status=closed", [b]),
            (f"customer_id={self.obj.customer_id}", [c, a]),
            (f"object_id={self.other_obj.pk}", [b]),
            (f"rental_contract_id={self.contract.pk}", [c, a]),
            (f"carrier_id={self.carrier.pk}", [b, a]),
            (f"carrier_id={other_carrier.pk}", [c]),
            ("direction=delivery,return&direction=site_work", [c, b, a]),
            ("direction=return&direction=site_work", [c, b]),
            ("item_name=крана", [c]),
            ("item_name=missing", []),
            (f"carrier_id={self.carrier.pk}&status=closed&direction=return", [b]),
        ):
            with self.subTest(query=query):
                listed = self.client.get(f"{self.url}?{query}")
                exported = self.client.get(f"{self.export_url}?{query}&page_size=1")
                self.assertEqual(listed.status_code, status.HTTP_200_OK, listed.data)
                self.assertEqual(
                    exported.status_code, status.HTTP_200_OK, exported.data
                )
                self.assertEqual([row["id"] for row in exported.data], expected)
                self.assertEqual(
                    {row["id"] for row in listed.data["results"]}, set(expected)
                )

        first_page = self.client.get(self.url, {"page_size": 1})
        self.assertEqual(first_page.status_code, status.HTTP_200_OK, first_page.data)
        self.assertEqual(first_page.data["count"], 3)
        self.assertEqual([row["id"] for row in first_page.data["results"]], [b])
        self.assertIsNotNone(first_page.data["next"])
        second_page = self.client.get(self.url, {"page_size": 1, "page": 2})
        self.assertEqual(second_page.status_code, status.HTTP_200_OK, second_page.data)
        self.assertEqual([row["id"] for row in second_page.data["results"]], [c])
        self._logger_success(
            "HTTP 200", "Export matches list filters and returns all matching rows"
        )

    def test_export_matches_list_validation_errors(self) -> None:
        self._logger_header("EXPORT: FILTER VALIDATION")
        for query in (
            "date_from=bad",
            "date_to=bad",
            "status=bad",
            "customer_id=0",
            "object_id=bad",
            "rental_contract_id=-1",
            "carrier_id=bad",
            "direction=delivery,bad",
        ):
            with self.subTest(query=query):
                listed = cast(Response, self.client.get(f"{self.url}?{query}"))
                exported = cast(Response, self.client.get(f"{self.export_url}?{query}"))
                self.assertEqual(listed.status_code, 400, listed.data)
                self.assertEqual(exported.status_code, 400, exported.data)
                self.assertEqual(exported.data, listed.data)
        self._logger_success(
            "HTTP 400", "Export and list return the same validation errors"
        )

    def test_export_totals_match_detail_with_large_amounts(self) -> None:
        self._logger_header("EXPORT: CARRIER FINANCIAL TOTALS")
        zero = self.create(items=[self.item(cost="0.00", amount="0.00", rebill=False)])
        large = self.create(
            items=[
                self.item(quantity="0.5", cost="0.67", amount="90000000000000000.00"),
                self.item(quantity="0.5", cost="0.67", amount="90000000000000000.00"),
                self.item(cost="0.00", amount="10.25"),
                self.item(cost="0.00", amount="0.00", rebill=False),
            ],
        )
        for response in (zero, large):
            self.assertEqual(
                response.status_code, status.HTTP_201_CREATED, response.data
            )
        # Simulate stored data that predates write-time rebill validation.
        AdditionalServiceItem.objects.filter(
            request_id=large.data["id"], is_rebillable=False
        ).update(rebill_amount=Decimal("123.45"))
        detail = self.client.get(self.detail_url(large.data["id"]))
        with self.assertNumQueries(2):
            exported = self.client.get(self.export_url)
        self.assertEqual(exported.status_code, status.HTTP_200_OK, exported.data)
        self.assertEqual(
            json.loads(exported.content),
            [
                {
                    "id": response.data["id"],
                    "service_date": "2026-11-25",
                    "closing_date": None,
                    "direction": "site_work",
                    "status": "open",
                    "customer": self.obj.customer.name,
                    "carrier": self.carrier.name,
                    "construction_object": self.obj.name,
                    "construction_object_address": self.obj.address,
                    "additional_service_sum": cost,
                    "additional_service_rebill_sum": charge,
                }
                for response, cost, charge in (
                    (large, "0.68", "180000000000000010.25"),
                    (zero, "0.00", "0.00"),
                )
            ],
        )
        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.data)
        totals = detail.data["totals"]
        self.assertEqual(exported.data[0]["additional_service_sum"], totals["cost"])
        self.assertEqual(
            exported.data[0]["additional_service_rebill_sum"], totals["charge"]
        )
        self._logger_success("HTTP 200", "Detail and export totals agree")
