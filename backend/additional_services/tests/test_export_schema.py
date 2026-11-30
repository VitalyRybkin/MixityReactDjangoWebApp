"""Verify the documented Additional Services export contract."""

from django.test import SimpleTestCase
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator

from additional_services.routes import AdditionalServicesRoutes
from core.tests.utils import TestLoggerMixin


class TestAdditionalServiceExportSchema(TestLoggerMixin, SimpleTestCase):
    def test_export_documents_filters_and_unpaginated_response(self) -> None:
        self._logger_header("OPENAPI SCHEMA: ADDITIONAL SERVICES EXPORT")
        document = SchemaGenerator().get_schema(public=True)
        self.assertIsNotNone(document)
        path = reverse(f"additional_services:{AdditionalServicesRoutes.EXPORT.name}")
        operation = document["paths"][path]["get"]
        parameters = {
            parameter["name"]: parameter for parameter in operation["parameters"]
        }
        self.assertEqual(
            set(parameters),
            {
                "date_from",
                "date_to",
                "status",
                "customer_id",
                "object_id",
                "rental_contract_id",
                "carrier_id",
                "repair_company_id",
                "direction",
                "provider_type",
                "service_type",
                "composition",
                "item_category",
                "item_name",
            },
        )
        for name in ("direction", "provider_type", "service_type", "composition"):
            self.assertIn(
                "comma-separated or repeated", parameters[name]["description"]
            )

        self.assertIn("400", operation["responses"])
        response = operation["responses"]["200"]["content"]["application/json"][
            "schema"
        ]
        self.assertEqual(
            response,
            {
                "type": "array",
                "items": {"$ref": "#/components/schemas/AdditionalServiceExport"},
            },
        )
        properties = document["components"]["schemas"]["AdditionalServiceExport"][
            "properties"
        ]
        for name in ("carrier", "repair_company"):
            self.assertTrue(properties[name]["nullable"])
        for name in ("additional_service_sum", "additional_service_rebill_sum"):
            self.assertEqual(properties[name]["type"], "string")
            self.assertEqual(properties[name]["pattern"], r"^-?\d+\.\d{2}$")
        self._logger_success(
            "Export contract verified",
            "Filters, response array, nullable providers and amounts documented",
        )
