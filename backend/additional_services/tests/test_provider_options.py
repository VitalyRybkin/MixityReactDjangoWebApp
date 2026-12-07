"""Permissions and transport-only behavior for the carrier selector."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from additional_services.routes import AdditionalServicesRoutes
from core.tests.utils import TestLoggerMixin
from logistic.models import Carrier
from repairs.models import RepairCompany


class TestProviderOptions(TestLoggerMixin, APITestCase):
    def setUp(self) -> None:
        self.url = reverse(
            f"additional_services:{AdditionalServicesRoutes.PROVIDERS.name}"
        )
        self.user = get_user_model().objects.create_user(
            username="provider_options_user",
            password="test_password",
        )
        self.client.force_authenticate(user=self.user)
        self.carrier = Carrier.objects.create(name="Перевозчик Тест")
        RepairCompany.objects.create(name="Компания Тест")

    def _grant(self, action: str) -> None:
        self.user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="additional_services",
                codename=f"{action}_additionalservicerequest",
            )
        )

    def test_unprivileged_user_cannot_list_carriers(self) -> None:
        self._logger_header("CARRIER OPTIONS: GET WITHOUT PERMISSION")
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self._logger_success("HTTP 403", "Carrier options denied")

    def test_add_permission_allows_id_name_only_for_carriers(self) -> None:
        self._logger_header("CARRIER OPTIONS: GET WITH ADD PERMISSION")
        self._grant("add")
        for query in ({}, {"type": "carrier"}):
            with self.subTest(query=query):
                response = self.client.get(self.url, query)
                self.assertEqual(
                    response.status_code, status.HTTP_200_OK, response.data
                )
                self.assertEqual(
                    response.data, [{"id": self.carrier.pk, "name": self.carrier.name}]
                )
        self.assertFalse(self.user.has_perm("logistic.view_carrier"))
        self.assertFalse(self.user.has_perm("repairs.view_repaircompany"))
        self._logger_success("HTTP 200", "Carrier IDs and names returned")

    def test_view_permission_allows_carriers_and_rejects_other_types(self) -> None:
        self._logger_header("CARRIER OPTIONS: GET WITH VIEW PERMISSION")
        self._grant("view")
        self.assertEqual(self.client.get(self.url).status_code, status.HTTP_200_OK)
        for obsolete in ("repair_company", "something_else"):
            with self.subTest(provider_type=obsolete):
                response = self.client.get(self.url, {"type": obsolete})
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("type", response.data["errors"])
        self._logger_success("HTTP 400", "Unsupported provider types rejected")
