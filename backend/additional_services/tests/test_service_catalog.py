"""Regression coverage for the retired Additional Services repair-service route."""

from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from core.tests.utils import TestLoggerMixin
from repairs.models.repair_request import RepairService


class TestRetiredRepairServiceCatalog(TestLoggerMixin, APITestCase):
    def test_can_no_longer_read_or_create_repair_catalog_entries(self) -> None:
        self._logger_header("ADDITIONAL SERVICES: RETIRED REPAIR SERVICE CATALOG")
        user = get_user_model().objects.create_superuser(
            username="retired_additional_catalog", password="test"
        )
        self.client.force_authenticate(user=user)
        existing = RepairService.objects.create(name="Монтаж", is_additional=True)
        url = "/api/additional_services/services/"

        self.assertEqual(self.client.get(url).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            self.client.post(url, {"name": "Пусконаладка"}, format="json").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            list(RepairService.objects.values_list("pk", flat=True)), [existing.pk]
        )
        self._logger_success(
            "HTTP 404",
            "Retired GET and POST routes returned 404 and kept the existing entry",
        )
