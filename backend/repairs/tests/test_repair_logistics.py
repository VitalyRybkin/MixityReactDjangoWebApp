from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from core.tests.utils import TestLoggerMixin
from order.models import ConstructionObject, RentalContract
from order.tests.factories import ConstructionObjectFactory, RentalContractFactory
from repairs.models import RepairCompany
from repairs.models.repair_request import RepairPart, RepairRequest, RepairService


class TestRepairLogistics(TestCase, TestLoggerMixin):
    user: User
    company: RepairCompany
    inactive_company: RepairCompany
    construction_object: ConstructionObject
    contract: RentalContract
    other_contract: RentalContract

    list_url = "/api/repair/requests/"

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = get_user_model().objects.create_superuser(
            username="repair-logistics-admin", password="test-password"
        )
        cls.company = RepairCompany.objects.create(name="Repair company")
        cls.inactive_company = RepairCompany.objects.create(
            name="Inactive repair company", is_active=False
        )
        cls.construction_object = ConstructionObjectFactory.create()
        cls.contract = RentalContractFactory.create(
            customer=cls.construction_object.customer
        )
        other_object = ConstructionObjectFactory.create()
        cls.other_contract = RentalContractFactory.create(
            customer=other_object.customer
        )

    def setUp(self) -> None:
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.context = {
            "repair_company_id": self.company.pk,
            "construction_object_id": self.construction_object.pk,
            "rental_contract_id": self.contract.pk,
        }
        self.payload = {
            field.removesuffix("_id"): value for field, value in self.context.items()
        }

    def test_request_number_round_trip_and_length_limit(self) -> None:
        number = "00-А/" + "1" * 15
        response = self.api.post(
            self.list_url, {**self.payload, "request_number": number}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        detail_url = f"{self.list_url}{response.data['id']}/"
        self.assertEqual(self.api.get(detail_url).data["request_number"], number)
        journal = self.api.get(self.list_url).data["results"]
        self.assertEqual(journal[0]["request_number"], number)

        response = self.api.patch(
            detail_url, {"request_number": number + "1"}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            response.data["errors"]["request_number"][0].code, "max_length"
        )

        for empty in ("", None):
            with self.subTest(empty=empty):
                response = self.api.patch(
                    detail_url, {"request_number": empty}, format="json"
                )
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(self.api.get(detail_url).data["request_number"], empty)

    def test_journal_returns_company_names_without_per_row_queries(self) -> None:
        for company in (self.company, self.inactive_company, None):
            RepairRequest.objects.create(repair_company=company)

        # Pagination count, joined requests and prefetched closing files.
        with self.assertNumQueries(3):
            response = self.api.get(self.list_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {
                row["repair_company"]: row["repair_company_name"]
                for row in response.data["results"]
            },
            {
                self.company.pk: self.company.name,
                self.inactive_company.pk: self.inactive_company.name,
                None: None,
            },
        )

    def test_logistics_operations_share_the_repair_journal(self) -> None:
        self._logger_header("REPAIR LOGISTICS: ALL OPERATIONS IN THE JOURNAL")
        service = RepairService.objects.create(name="Equipment transportation")
        part = RepairPart.objects.create(name="Replacement component")
        specifications = [
            {
                "service": service.pk,
                "quantity": "0.5",
                "price_per_item": "24.00",
                "is_rebillable": True,
                "rebill_amount": "8.25",
            },
            {"part": part.pk, "quantity": "2.00", "price_per_item": "5.00"},
        ]
        created = {}
        for logistics_type in RepairRequest.LogisticsType.values:
            with self.subTest(logistics_type=logistics_type):
                response = self.api.post(
                    self.list_url,
                    {
                        "repair_company": self.company.pk,
                        "construction_object": self.construction_object.pk,
                        "logistics_type": logistics_type,
                        "description": "Move equipment to the site",
                        "specifications": specifications,
                    },
                    format="json",
                )
                self.assertEqual(response.status_code, 201, response.data)
                request_id = response.data["id"]
                created[request_id] = logistics_type
                self.assertEqual(response.data["logistics_type"], logistics_type)
                self.assertIsNone(response.data["rental_contract"])
                RepairRequest.objects.get(pk=request_id).full_clean()
                detail_url = f"{self.list_url}{request_id}/"
                response = self.api.patch(
                    detail_url,
                    {
                        "status": "closed",
                        "closing_date": "2026-12-07",
                        "closing_description": "Completed",
                    },
                    format="json",
                )
                self.assertEqual(response.status_code, 200, response.data)
                response = self.api.get(detail_url)
                self.assertEqual(response.status_code, 200, response.data)
                data = response.data
                self.assertEqual(data["logistics_type"], logistics_type)
                self.assertEqual(data["location"], "site")
                self.assertFalse(data["is_after_return"])
                self.assertEqual(data["status"], "closed")
                self.assertEqual(data["closing_date"], "2026-12-07")
                self.assertEqual(data["closing_description"], "Completed")
                self.assertEqual(len(data["specifications"]), 2)
                [service_item] = [
                    item for item in data["specifications"] if item["service"]
                ]
                [part_item] = [item for item in data["specifications"] if item["part"]]
                self.assertEqual(service_item["service"]["id"], service.pk)
                self.assertEqual(service_item["quantity"], "0.50")
                self.assertTrue(service_item["is_rebillable"])
                self.assertEqual(service_item["rebill_amount"], "8.25")
                self.assertEqual(part_item["part"]["id"], part.pk)
                self._logger_success(
                    logistics_type, "Request created and closed with both items"
                )

        response = self.api.get(self.list_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {item["id"]: item["logistics_type"] for item in response.data["results"]},
            created,
        )
        for item in response.data["results"]:
            self.assertEqual(item["description"], "Move equipment to the site")
            self.assertEqual(item["request_sum"], "22.00")
            self.assertTrue(item["has_rebillable_items"])
            self.assertEqual(item["rebillable_sum"], "8.25")

        response = self.api.get(f"{self.list_url}export/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {item["id"]: item["logistics_type"] for item in response.data}, created
        )
        for item in response.data:
            self.assertEqual(item["request_sum"], "22.00")
            self.assertEqual(item["rebillable_sum"], "8.25")
        self._logger_success("Journal", "List and export show requests and totals")

    def test_post_and_model_reject_the_same_invalid_context(self) -> None:
        self._logger_header("REPAIR LOGISTICS: MODEL AND POST VALIDATION")
        cases = (
            ({"location": "workshop"}, "logistics_type"),
            ({"is_after_return": True}, "is_after_return"),
            ({"construction_object_id": None}, "construction_object"),
            ({"rental_contract_id": self.other_contract.pk}, "rental_contract"),
            ({"repair_company_id": None}, "repair_company"),
            ({"repair_company_id": self.inactive_company.pk}, "repair_company"),
        )
        for logistics_type in RepairRequest.LogisticsType.values:
            for updates, error_field in cases:
                with self.subTest(logistics_type=logistics_type, updates=updates):
                    attributes = {
                        **self.context,
                        **updates,
                        "logistics_type": logistics_type,
                    }
                    repair = RepairRequest(created_by=self.user, **attributes)
                    with self.assertRaises(ValidationError) as raised:
                        repair.full_clean()
                    self.assertIn(error_field, raised.exception.message_dict)

                    payload = {
                        field.removesuffix("_id"): value
                        for field, value in attributes.items()
                    }
                    response = self.api.post(self.list_url, payload, format="json")
                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertIn(error_field, response.data["errors"])
                    self._logger_success(
                        error_field, "Model validation and POST rejected the request"
                    )
        self.assertFalse(RepairRequest.objects.exists())

    def test_put_and_patch_validate_retained_values(self) -> None:
        self._logger_header("REPAIR LOGISTICS: PUT AND PATCH VALIDATION")
        repair = RepairRequest.objects.create(**self.context, logistics_type="pickup")
        detail_url = f"{self.list_url}{repair.pk}/"
        response = self.api.put(
            detail_url, {**self.payload, "description": "Updated"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["logistics_type"], "pickup")
        invalid_put = self.api.put(
            detail_url, {**self.payload, "location": "workshop"}, format="json"
        )
        self.assertEqual(invalid_put.status_code, 400, invalid_put.data)
        self.assertIn("logistics_type", invalid_put.data["errors"])
        self._logger_success(
            "PUT", "Retained pickup type and rejected the workshop location"
        )

        for changes, error_field in (
            ({"location": "workshop"}, "logistics_type"),
            ({"rental_contract": self.other_contract.pk}, "rental_contract"),
        ):
            with self.subTest(changes=changes):
                response = self.api.patch(detail_url, changes, format="json")
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(error_field, response.data["errors"])
                self._logger_success(error_field, "PATCH rejected invalid changes")
        repair.refresh_from_db()
        self.assertEqual(repair.logistics_type, "pickup")
        self.assertEqual(repair.rental_contract_id, self.contract.pk)

        response = self.api.patch(
            detail_url,
            {"logistics_type": "replacement", "rental_contract": None},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["logistics_type"], "replacement")
        self.assertIsNone(response.data["rental_contract"])

        response = self.api.patch(detail_url, {"logistics_type": None}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["logistics_type"])
        self._logger_success("PATCH", "Cleared the logistics type")

    def test_legacy_site_request_requires_an_object_before_conversion(self) -> None:
        self._logger_header("REPAIR LOGISTICS: CONVERT A LEGACY SITE REQUEST")
        legacy = RepairRequest.objects.create(repair_company=self.company)
        detail_url = f"{self.list_url}{legacy.pk}/"
        unrelated_patch = self.api.patch(
            detail_url, {"description": "Legacy repair"}, format="json"
        )
        self.assertEqual(unrelated_patch.status_code, 200, unrelated_patch.data)
        self.assertIsNone(unrelated_patch.data["logistics_type"])
        response = self.api.patch(
            detail_url, {"logistics_type": "pickup"}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("construction_object", response.data["errors"])
        self.assertNotIn("rental_contract", response.data["errors"])
        self._logger_success(
            "Legacy site request",
            "Accepted a description update and required an object for pickup",
        )

    def test_database_rejects_workshop_logistics(self) -> None:
        self._logger_header("REPAIR LOGISTICS: DATABASE LOCATION CONSTRAINT")
        for logistics_type in RepairRequest.LogisticsType.values:
            with self.subTest(logistics_type=logistics_type):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    RepairRequest.objects.create(
                        **self.context,
                        location="workshop",
                        logistics_type=logistics_type,
                    )
                self._logger_success(
                    logistics_type, "Database rejected the workshop location"
                )

    def test_database_rejects_an_unknown_logistics_type(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            RepairRequest.objects.create(**self.context, logistics_type="unknown")

    def test_list_defaults_to_request_date_desc_then_id_desc(self) -> None:
        self._logger_header("REPAIR LOGISTICS: DEFAULT REQUEST ORDERING")
        # Create the older-dated row LAST to catch accidental ordering by -id.
        newer = RepairRequest.objects.create(
            **self.context, request_date=date(2026, 11, 24)
        )
        same_date_later_id = RepairRequest.objects.create(
            **self.context, request_date=date(2026, 11, 24)
        )
        older = RepairRequest.objects.create(
            **self.context, request_date=date(2026, 11, 3)
        )
        response = self.api.get(self.list_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            [row["id"] for row in response.data["results"]],
            [same_date_later_id.pk, newer.pk, older.pk],
        )
        self._logger_success("Ordering", "Newest request date and highest ID first")

    def test_logistics_filter_matches_list_and_export(self) -> None:
        self._logger_header("REPAIR LOGISTICS: LIST AND EXPORT FILTERS")
        site = RepairRequest.objects.create(**self.context)
        workshop = RepairRequest.objects.create(location="workshop")
        delivery = RepairRequest.objects.create(
            **self.context, logistics_type="delivery"
        )
        pickup = RepairRequest.objects.create(**self.context, logistics_type="pickup")
        replacement = RepairRequest.objects.create(
            **self.context,
            logistics_type="replacement",
            status="closed",
            request_date=date(2026, 12, 7),
        )
        cases: tuple[tuple[dict[str, str | int], set[int]], ...] = (
            ({}, {site.pk, workshop.pk, delivery.pk, pickup.pk, replacement.pk}),
            ({"logistics_type": "delivery"}, {delivery.pk}),
            ({"logistics_type": "pickup"}, {pickup.pk}),
            ({"logistics_type": "replacement"}, {replacement.pk}),
            ({"logistics_type": "null"}, {site.pk, workshop.pk}),
            ({"logistics_type": "null", "location": "workshop"}, {workshop.pk}),
            ({"logistics_type": "replacement", "status": "open"}, set()),
            (
                {
                    "logistics_type": "replacement",
                    "status": "closed",
                    "location": "site",
                    "customer_id": self.construction_object.customer_id,
                    "object_id": self.construction_object.pk,
                    "repair_company_id": self.company.pk,
                    "date_from": "2026-12-07",
                    "date_to": "2026-12-07",
                },
                {replacement.pk},
            ),
        )
        for filters, expected in cases:
            with self.subTest(filters=filters):
                listed = self.api.get(self.list_url, filters)
                exported = self.api.get(f"{self.list_url}export/", filters)
                self.assertEqual(listed.status_code, 200, listed.data)
                self.assertEqual(exported.status_code, 200, exported.data)
                self.assertEqual(
                    {row["id"] for row in listed.data["results"]}, expected
                )
                self.assertEqual({row["id"] for row in exported.data}, expected)
                self._logger_success(
                    str(filters), "List and export returned the expected requests"
                )


class TestRepairLogisticsSchema(SimpleTestCase, TestLoggerMixin):
    def test_schema_documents_query_parameter_and_nullable_field(self) -> None:
        self._logger_header("REPAIR LOGISTICS: OPENAPI SCHEMA")
        schema = SchemaGenerator(urlconf="repairs.schema_urls").get_schema(public=True)
        assert schema is not None
        components = schema["components"]["schemas"]
        paths = schema["paths"]
        collection = paths["/api/repair/requests/"]
        detail = paths["/api/repair/requests/{id}/"]
        write_components = [
            operation["requestBody"]["content"]["application/json"]["schema"][
                "$ref"
            ].split("/")[-1]
            for operation in (collection["post"], detail["put"], detail["patch"])
        ]
        for name in (
            "RepairRequestList",
            "RepairRequestRead",
            "RepairRequestExportRead",
            *dict.fromkeys(write_components),
        ):
            with self.subTest(component=name):
                component = components[name]
                logistics_type = component["properties"]["logistics_type"]
                self.assertTrue(logistics_type["nullable"])
                enum_refs = [
                    choice["$ref"].split("/")[-1] for choice in logistics_type["oneOf"]
                ]
                self.assertEqual(len(enum_refs), 2)
                self.assertIn("NullEnum", enum_refs)
                enum_ref = next(ref for ref in enum_refs if ref != "NullEnum")
                self.assertCountEqual(
                    components[enum_ref]["enum"], ["delivery", "pickup", "replacement"]
                )
                if name in write_components:
                    self.assertNotIn("logistics_type", component.get("required", []))
                else:
                    self.assertIn("logistics_type", component["required"])
                self._logger_success(name, "Nullable logistics field documented")

        for path in ("/api/repair/requests/", "/api/repair/requests/export/"):
            with self.subTest(path=path):
                parameters = paths[path]["get"]["parameters"]
                [logistics_filter] = [
                    parameter
                    for parameter in parameters
                    if parameter["in"] == "query"
                    and parameter["name"] == "logistics_type"
                ]
                self.assertFalse(logistics_filter.get("required", False))
                self.assertIn("null", logistics_filter["description"])
                self.assertCountEqual(
                    logistics_filter["schema"]["enum"],
                    ["delivery", "pickup", "replacement", "null"],
                )
                self._logger_success(path, "Optional logistics filter documented")
