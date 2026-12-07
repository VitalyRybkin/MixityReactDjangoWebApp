"""Verify generated OpenAPI contracts for selected endpoints."""

from collections.abc import Iterator
from typing import Any, ClassVar

from django.test import SimpleTestCase
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator

from additional_services.routes import AdditionalServicesRoutes
from catalog.api.routes import QualityPassportRoutes
from common.routes import DocumentationRoutes
from core.tests.utils import TestLoggerMixin
from order.routes import OrderRoutes
from repairs.routes import RepairRequestRoutes

SCHEMA_REF_PREFIX = "#/components/schemas/"
PAGINATION_PARAMETERS = {"page", "page_size"}
ORDER_FILTERS = {
    "date_from",
    "date_to",
    "status",
    "customer_id",
    "warehouse_id",
    "no_upd",
    "product_id",
    "samples",
}
REPAIR_FILTERS = {
    "date_from",
    "date_to",
    "status",
    "location",
    "logistics_type",
    "customer_id",
    "object_id",
    "repair_company_id",
}
ADDITIONAL_SERVICE_FILTERS = {
    "date_from",
    "date_to",
    "status",
    "customer_id",
    "object_id",
    "rental_contract_id",
    "carrier_id",
    "direction",
    "item_name",
}


class OpenApiSchemaTests(TestLoggerMixin, SimpleTestCase):
    """Check request and response shapes in the public OpenAPI document."""

    document: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        """Generate the public OpenAPI document once for the test class."""
        super().setUpClass()
        document = SchemaGenerator().get_schema(public=True)
        if document is None:
            raise AssertionError("The public OpenAPI document was not generated.")
        cls.document = document

    def _operation(self, route: str, method: str = "get") -> tuple[str, dict[str, Any]]:
        path = reverse(route)
        context = f"{method.upper()} {path} ({route})"
        self.assertIn(path, self.document["paths"], context)
        operations = self.document["paths"][path]
        self.assertIn(method, operations, context)
        return context, operations[method]

    def _assert_query_parameters(
        self, operation: dict[str, Any], expected: set[str], context: str
    ) -> dict[str, dict[str, Any]]:
        parameters = operation.get("parameters", [])
        keys = [(parameter["in"], parameter["name"]) for parameter in parameters]
        self.assertCountEqual(keys, set(keys), f"{context}: duplicate parameters")
        query = {
            parameter["name"]: parameter
            for parameter in parameters
            if parameter["in"] == "query"
        }
        self.assertEqual(set(query), expected, f"{context}: query parameters")
        return query

    def _response_schema(
        self,
        operation: dict[str, Any],
        context: str,
        code: str = "200",
        media_type: str = "application/json",
    ) -> dict[str, Any]:
        responses = operation["responses"]
        self.assertIn(code, responses, context)
        content = responses[code].get("content", {})
        self.assertIn(media_type, content, f"{context}: HTTP {code}")
        self.assertIn(
            "schema", content[media_type], f"{context}: HTTP {code} {media_type}"
        )
        return content[media_type]["schema"]

    def _component(
        self, schema: dict[str, Any], context: str, expected: str | None = None
    ) -> dict[str, Any]:
        ref = schema.get("$ref", "")
        self.assertTrue(ref.startswith(SCHEMA_REF_PREFIX), f"{context}: got {ref!r}")
        name = ref.removeprefix(SCHEMA_REF_PREFIX)
        if expected is not None:
            self.assertEqual(name, expected, context)
        schemas = self.document["components"]["schemas"]
        self.assertIn(name, schemas, f"{context}: {ref}")
        return schemas[name]

    def _assert_collection_response(
        self,
        operation: dict[str, Any],
        context: str,
        item_component: str,
        *,
        paginated: bool = False,
    ) -> dict[str, Any]:
        schema = self._response_schema(operation, context)
        if paginated:
            page = self._component(schema, context)
            self.assertEqual(page.get("type"), "object", context)
            self.assertTrue(
                {"count", "results"} <= set(page.get("required", [])), context
            )
            properties = page.get("properties", {})
            self.assertTrue(
                {"count", "next", "previous", "results"} <= set(properties), context
            )
            self.assertEqual(properties["count"].get("type"), "integer", context)
            for name in ("next", "previous"):
                self.assertEqual(properties[name].get("type"), "string", context)
                self.assertIs(properties[name].get("nullable"), True, context)
            schema = properties["results"]
        self.assertEqual(schema.get("type"), "array", context)
        item = self._component(schema.get("items", {}), context, item_component)
        self.assertEqual(item.get("type"), "object", context)
        return item

    def test_orders_and_repairs_list_and_export_contracts(self) -> None:
        self._logger_header("OPENAPI SCHEMA: ORDERS AND REPAIRS COLLECTIONS")
        cases = (
            (
                f"order_orders:{OrderRoutes.LIST_CREATE.name}",
                ORDER_FILTERS,
                "OrderRead",
                False,
            ),
            (
                f"order_orders:{OrderRoutes.EXPORT.name}",
                ORDER_FILTERS,
                "OrdersExportRead",
                False,
            ),
            (
                f"repairs:{RepairRequestRoutes.LIST_CREATE.name}",
                REPAIR_FILTERS | PAGINATION_PARAMETERS,
                "RepairRequestList",
                True,
            ),
            (
                f"repairs:{RepairRequestRoutes.EXPORT.name}",
                REPAIR_FILTERS,
                "RepairRequestExportRead",
                False,
            ),
        )
        for route, expected, item_component, paginated in cases:
            with self.subTest(route=route, method="GET"):
                context, operation = self._operation(route)
                self._assert_query_parameters(operation, expected, context)
                self._assert_collection_response(
                    operation, context, item_component, paginated=paginated
                )
                self._logger_success(context, "Filters and response verified")

    def test_orders_filter_and_repairs_pagination_errors_are_documented(self) -> None:
        self._logger_header("OPENAPI SCHEMA: FILTER AND PAGINATION ERRORS")
        cases = (
            (f"order_orders:{OrderRoutes.LIST_CREATE.name}", "400"),
            (f"order_orders:{OrderRoutes.EXPORT.name}", "400"),
            (f"repairs:{RepairRequestRoutes.LIST_CREATE.name}", "404"),
        )
        for route, code in cases:
            with self.subTest(route=route, method="GET", status=code):
                context, operation = self._operation(route)
                schema = self._response_schema(operation, context, code=code)
                self.assertEqual(schema.get("type"), "object", context)
                self.assertCountEqual(
                    schema.get("required", []), ["errors", "messages"], context
                )
                self._logger_success(context, f"HTTP {code} error envelope documented")

    def test_additional_services_list_and_export_contracts(self) -> None:
        self._logger_header("OPENAPI SCHEMA: ADDITIONAL SERVICES COLLECTIONS")
        cases = (
            (AdditionalServicesRoutes.LIST_CREATE.name, "AdditionalServiceRead", True),
            (AdditionalServicesRoutes.EXPORT.name, "AdditionalServiceExport", False),
        )
        for route, item_component, paginated in cases:
            with self.subTest(route=route, method="GET"):
                context, operation = self._operation(f"additional_services:{route}")
                expected = ADDITIONAL_SERVICE_FILTERS
                if paginated:
                    expected = expected | PAGINATION_PARAMETERS
                parameters = self._assert_query_parameters(operation, expected, context)
                direction = parameters["direction"]
                self.assertFalse(direction.get("required", False), context)
                self.assertEqual(direction["schema"].get("type"), "string", context)
                self.assertIn(
                    "comma-separated or repeated", direction["description"], context
                )
                self.assertIn("site_work", direction["description"], context)

                self._response_schema(operation, context, code="400")
                item = self._assert_collection_response(
                    operation, context, item_component, paginated=paginated
                )
                properties = item["properties"]
                self.assertIn("carrier", properties, context)
                for name in (
                    "repair_company",
                    "provider_name",
                    "provider_type",
                    "service_type",
                    "composition",
                ):
                    self.assertNotIn(name, properties, context)
                if paginated:
                    self.assertIn("carrier_name", properties, context)
                else:
                    self.assertEqual(properties["carrier"]["type"], "string", context)
                    for name in (
                        "additional_service_sum",
                        "additional_service_rebill_sum",
                    ):
                        self.assertIn(name, properties, context)
                        self.assertEqual(
                            properties[name].get("type"), "string", context
                        )
                        self.assertEqual(
                            properties[name].get("pattern"),
                            r"^-?\d+\.\d{2}$",
                            f"{context}: {name}",
                        )
                self._logger_success(context, "Filters and response verified")

    def test_quality_passport_state_is_an_object_with_query_parameters(self) -> None:
        """Check the state response schema and its query parameters."""
        self._logger_header("OPENAPI SCHEMA: QUALITY PASSPORT STATE")
        context, operation = self._operation(
            f"catalog:{QualityPassportRoutes.STATE.name}"
        )
        self._assert_query_parameters(
            operation,
            {"order_id", "product_id", "quantity", "source", "target_status"},
            context,
        )
        response = self._response_schema(operation, context)
        component = self._component(response, context, "QualityPassportState")
        self.assertEqual(component.get("type"), "object", context)
        self._logger_success(context, "State response and parameters documented")

    def test_document_bulk_download_documents_json_input_and_binary_zip_output(
        self,
    ) -> None:
        """Check the bulk download’s JSON input and binary ZIP response."""
        self._logger_header("OPENAPI SCHEMA: DOCUMENT BULK DOWNLOAD")
        context, operation = self._operation(
            f"common:{DocumentationRoutes.DOWNLOAD_ZIP.name}", "post"
        )
        request = operation["requestBody"]["content"]["application/json"]["schema"]
        self.assertIn("ids", self._component(request, context)["properties"], context)
        response = self._response_schema(
            operation, context, media_type="application/zip"
        )
        self.assertEqual(response.get("type"), "string", context)
        self.assertEqual(response.get("format"), "binary", context)
        self.assertEqual(
            set(operation["responses"]["200"]["content"]), {"application/zip"}, context
        )
        self.assertNotIn("201", operation["responses"], context)
        self._logger_success(context, "Request and response media types documented")

    def test_additional_service_transport_routes_and_write_contract(self) -> None:
        self._logger_header("OPENAPI SCHEMA: CARRIER TRANSPORT REQUESTS")
        paths = self.document["paths"]
        self.assertNotIn("/api/additional_services/services/", paths)
        context, provider_options = self._operation(
            f"additional_services:{AdditionalServicesRoutes.PROVIDERS.name}"
        )
        provider_filter = self._assert_query_parameters(
            provider_options, {"type"}, context
        )["type"]
        self.assertFalse(provider_filter.get("required", False), context)
        self.assertEqual(provider_filter["schema"]["enum"], ["carrier"], context)
        self._response_schema(provider_options, context, code="400")
        self._operation(
            f"additional_services:{AdditionalServicesRoutes.TRANSPORT_SERVICES.name}"
        )

        detail = paths["/api/additional_services/{id}/"]
        self._response_schema(detail["get"], "retrieve transport request")
        for operation, method in (
            (paths["/api/additional_services/"]["post"], "POST"),
            (detail["put"], "PUT"),
            (detail["patch"], "PATCH"),
        ):
            with self.subTest(method=method):
                schema = operation["requestBody"]["content"]["application/json"][
                    "schema"
                ]
                request = self._component(schema, method)
                self.assertIn("carrier", request["properties"], method)
                self.assertNotIn("repair_company", request["properties"], method)
                if method != "PATCH":
                    self.assertIn("carrier", request["required"], method)

        self._logger_success(context, "Carriers and transport-only writes documented")

    def test_additional_service_items_document_the_line_rebill_amount(self) -> None:
        self._logger_header("OPENAPI SCHEMA: ADDITIONAL SERVICES ITEM AMOUNTS")
        schemas = self.document["components"]["schemas"]
        for name in ("AdditionalServiceItemRead", "AdditionalServiceItemWriteRequest"):
            with self.subTest(component=name):
                self.assertIn(name, schemas)
                properties = schemas[name]["properties"]
                self.assertNotIn("service", properties)
                self.assertNotIn("category", properties)
                self.assertNotIn("price_per_unit", properties)
                self.assertEqual(
                    properties["rebill_amount"]["title"], "К перевыставлению, ₽"
                )
                self.assertEqual(properties["rebill_amount"]["type"], "string")
                self.assertEqual(properties["rebill_amount"]["format"], "decimal")
                self._logger_success(
                    name, "Line rebill amount documented as a decimal string"
                )

    def test_schema_component_references_exist(self) -> None:
        self._logger_header("OPENAPI SCHEMA: COMPONENT REFERENCES")

        def schema_references(value: Any, location: str) -> Iterator[tuple[str, str]]:
            if isinstance(value, dict):
                for key, child in value.items():
                    child_location = f"{location} / {key}"
                    if key == "$ref" and child.startswith(SCHEMA_REF_PREFIX):
                        yield child_location, child
                    else:
                        yield from schema_references(child, child_location)
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    yield from schema_references(child, f"{location} / {index}")

        schemas = self.document["components"]["schemas"]
        for location, ref in schema_references(self.document, "OpenAPI"):
            self.assertIn(
                ref.removeprefix(SCHEMA_REF_PREFIX), schemas, f"{location}: {ref}"
            )
        self._logger_success(
            "Component references", "All local schema references resolve"
        )
