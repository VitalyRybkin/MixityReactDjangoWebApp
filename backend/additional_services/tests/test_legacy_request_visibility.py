"""Protect historical repair-company and specialist records from transport CRUD."""

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from additional_services.models import AdditionalServiceItem, AdditionalServiceRequest
from additional_services.routes import AdditionalServicesRoutes
from core.tests.utils import TestLoggerMixin
from logistic.models import Carrier
from order.tests.factories import ConstructionObjectFactory
from repairs.models import RepairCompany, RepairService


class TestLegacyRequestVisibility(TestLoggerMixin, APITestCase):
    def test_transport_endpoints_hide_legacy_requests_without_changing_them(
        self,
    ) -> None:
        self._logger_header("ADDITIONAL SERVICES: LEGACY REQUEST VISIBILITY")
        user = get_user_model().objects.create_superuser(username="carrier-api-admin")
        self.client.force_authenticate(user)
        construction_object = ConstructionObjectFactory.create()
        carrier = Carrier.objects.create(name="Carrier")
        company = RepairCompany.objects.create(name="Repair company")
        service = RepairService.objects.create(
            name="Repair service", is_additional=True
        )
        context = {
            "direction": AdditionalServiceRequest.Direction.SITE_WORK,
            "construction_object": construction_object,
            "description": "Preserve the original description",
        }
        active = AdditionalServiceRequest.objects.create(**context, carrier=carrier)
        active.items.create(
            name="Current transport specification",
            quantity="0.5",
            cost_per_unit="12.50",
        )
        legacy_by_provider = AdditionalServiceRequest.objects.create(
            **context, repair_company=company
        )
        legacy_by_category = AdditionalServiceRequest.objects.create(
            **context, carrier=carrier
        )
        legacy_by_service = AdditionalServiceRequest.objects.create(
            **context, carrier=carrier
        )
        legacy_ids = {
            legacy_by_provider.pk,
            legacy_by_category.pk,
            legacy_by_service.pk,
        }
        AdditionalServiceItem.objects.bulk_create(
            [
                AdditionalServiceItem(
                    request=request,
                    category=category,
                    service=repair_service,
                    name="Historical specification",
                    quantity="0.335",
                    cost_per_unit="12.50",
                    rebill_amount="5.50",
                    is_rebillable=True,
                )
                for request, category, repair_service in (
                    (legacy_by_provider, "transport", None),
                    (legacy_by_category, "specialist", None),
                    (legacy_by_service, "transport", service),
                )
            ]
        )
        legacy_requests = AdditionalServiceRequest.objects.filter(pk__in=legacy_ids)
        legacy_items = AdditionalServiceItem.objects.filter(request_id__in=legacy_ids)
        original_requests = list(legacy_requests.order_by("pk").values())
        original_items = list(legacy_items.order_by("pk").values())

        listed = self.client.get(
            reverse(f"additional_services:{AdditionalServicesRoutes.LIST_CREATE.name}")
        )
        exported = self.client.get(
            reverse(f"additional_services:{AdditionalServicesRoutes.EXPORT.name}")
        )
        self.assertEqual(listed.status_code, status.HTTP_200_OK)
        self.assertEqual(exported.status_code, status.HTTP_200_OK)
        self.assertEqual([row["id"] for row in listed.data["results"]], [active.pk])
        self.assertEqual([row["id"] for row in exported.data], [active.pk])

        for pk in legacy_ids:
            detail = reverse(
                f"additional_services:{AdditionalServicesRoutes.DETAIL.name}",
                kwargs={"pk": pk},
            )
            for method in ("get", "patch", "put", "delete"):
                with self.subTest(pk=pk, method=method):
                    response = getattr(self.client, method)(detail)
                    self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
                    self._logger_success(
                        method.upper(), f"Legacy request {pk} returned HTTP 404"
                    )
        self.assertEqual(
            list(legacy_requests.order_by("pk").values()), original_requests
        )
        self.assertEqual(list(legacy_items.order_by("pk").values()), original_items)
        self._logger_success(
            "Legacy records",
            "List and export excluded them and stored data was preserved",
        )
