"""Creation contracts shared by the three request APIs."""

from datetime import date
from io import StringIO
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.db import models, transaction
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from additional_services.models import AdditionalServiceRequest
from core.tests.utils import TestLoggerMixin
from logistic.models import Carrier
from notifications.models import Notification
from notifications.selectors import request_recipients
from notifications.services.business_events import notify_request_created
from order.models import Order
from order.tests.factories import (
    ClientFactory,
    ConstructionObjectFactory,
    CustomerFactory,
    RentalContractFactory,
)
from repairs.models import RepairCompany, RepairRequest, RepairService
from stock.tests.factories import WarehouseFactory


class TestBusinessEventTypes(TestLoggerMixin, SimpleTestCase):
    def test_unsupported_entity(self) -> None:
        self._logger_header("NOTIFICATIONS: UNSUPPORTED ENTITY")
        with self.assertRaisesRegex(
            TypeError, "Unsupported notification entity: Carrier"
        ):
            notify_request_created(Carrier())  # type: ignore[arg-type]
        self._logger_success(
            "TypeError", "Unsupported model rejected before database access"
        )


class RequestCreationContract(TestLoggerMixin, APITestCase):
    __test__ = False
    model: type[models.Model]
    url: str
    permission: str
    entity_type: str
    event_type: Notification.EventType
    title: str
    next_status: str

    def setUp(self) -> None:
        users = get_user_model().objects
        self.actor = users.create_superuser(username="author")
        self.client.force_authenticate(self.actor)
        self.viewer = users.create_user(username="viewer")
        app, code = self.permission.split(".")
        self.grant = Permission.objects.get(content_type__app_label=app, codename=code)
        self.viewer.user_permissions.add(self.grant)
        self.payload = self.build_payload()

    def build_payload(self) -> dict[str, Any]:
        raise NotImplementedError

    def create_request(self) -> int:
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return int(response.data["id"])

    def test_recipients_and_content(self) -> None:
        self._logger_header(f"NOTIFICATIONS: {self.permission}")
        users = get_user_model().objects
        member = users.create_user(username="member")
        for name in ("first", "second"):
            group = Group.objects.create(name=name)
            group.permissions.add(self.grant)
            member.groups.add(group)
        admin = users.create_superuser(username="admin")
        users.create_user(username="inactive-admin", is_active=False, is_superuser=True)
        inactive = users.create_user(username="inactive", is_active=False)
        inactive.user_permissions.add(self.grant)
        users.create_user(username="unprivileged")
        writer = users.create_user(username="writer")
        writer.user_permissions.add(
            Permission.objects.get(
                content_type=self.grant.content_type,
                codename=self.grant.codename.replace("view_", "add_"),
            )
        )
        expected = [member, self.viewer, admin]
        self.assertCountEqual(
            request_recipients(self.model, actor=self.actor), expected
        )
        pk = self.create_request()
        rows = list(Notification.objects.all())
        self.assertCountEqual(
            [row.recipient_id for row in rows], [user.pk for user in expected]
        )
        for row in rows:
            self.assertEqual(row.actor_id, self.actor.pk)
            self.assertEqual(row.event_type, self.event_type)
            self.assertEqual(row.entity_type, self.entity_type)
            self.assertEqual(row.entity_id, str(pk))
            self.assertEqual(row.title, self.title)
            self.assertEqual(row.message, f"Создана заявка №{pk}.")
            self.assertIsNone(row.read_at)
        self._logger_success(
            self.permission, "One safe notification per authorized viewer"
        )

    def test_general_manager_replaces_accountant(self) -> None:
        self._logger_header(f"NOTIFICATIONS: ROLE GRANTS {self.url}")
        call_command("sync_group_permissions", stdout=StringIO())
        accounts = Group.objects.get(name="Accountant")
        managers = Group.objects.get(name="General Manager")
        users = get_user_model().objects
        accountant = users.create_user(username="accountant")
        accountant.groups.add(accounts)
        manager = users.create_user(username="manager")
        manager.groups.add(managers)
        combined = users.create_user(username="combined")
        combined.groups.add(accounts, managers)
        self.viewer.groups.add(accounts)
        self.assertTrue(accountant.has_perm(self.permission))
        self.assertTrue(manager.has_perm(self.permission))
        pk = self.create_request()
        self.client.force_authenticate(accountant)
        self.assertEqual(self.client.get(f"{self.url}{pk}/").status_code, 200)
        self.assertCountEqual(
            Notification.objects.values_list("recipient_id", flat=True),
            [manager.pk, combined.pk, self.viewer.pk],
        )
        managers.permissions.remove(self.grant)
        self.assertCountEqual(
            request_recipients(self.model, actor=self.actor), [self.viewer]
        )
        self._logger_success(
            self.permission, "Manager and independent grants preserved"
        )

    def test_empty_audience(self) -> None:
        self._logger_header(f"NOTIFICATIONS: NO VIEWERS {self.url}")
        self.viewer.user_permissions.clear()
        self.assertFalse(request_recipients(self.model, actor=self.actor).exists())
        pk = self.create_request()
        self.assertTrue(self.model._default_manager.filter(pk=pk).exists())
        self.assertFalse(Notification.objects.exists())
        self._logger_success("HTTP 201", "Request saved without recipients")

    def test_invalid_request(self) -> None:
        self._logger_header(f"NOTIFICATIONS: INVALID POST {self.url}")
        response = self.client.post(
            self.url, {**self.payload, "status": "invalid"}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(self.model._default_manager.exists())
        self.assertFalse(Notification.objects.exists())
        self._logger_success("HTTP 400", "Validation left no request or notifications")

    def test_update_status_and_delete(self) -> None:
        self._logger_header(f"NOTIFICATIONS: LIFECYCLE {self.url}")
        pk = self.create_request()
        original = Notification.objects.get()
        url = f"{self.url}{pk}/"
        for changes in ({"description": "Edited"}, {"status": self.next_status}):
            response = self.client.patch(url, changes, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(Notification.objects.get(), original)
        self.assertTrue(
            self.model._default_manager.filter(pk=pk, status=self.next_status).exists()
        )
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(Notification.objects.get(), original)
        self._logger_success(
            self.entity_type, "Edits, status and deletion left history unchanged"
        )

    def test_outer_rollback(self) -> None:
        self._logger_header(f"NOTIFICATIONS: ROLLBACK {self.url}")
        with transaction.atomic():
            pk = self.create_request()
            self.assertTrue(self.model._default_manager.filter(pk=pk).exists())
            self.assertEqual(Notification.objects.get().entity_id, str(pk))
            transaction.set_rollback(True)
        self.assertFalse(self.model._default_manager.exists())
        self.assertFalse(Notification.objects.exists())
        self._logger_success(
            self.entity_type, "Request and notification rolled back together"
        )

    def test_notification_insert_failure(self) -> None:
        self._logger_header(f"NOTIFICATIONS: FAILED INSERT {self.url}")
        insert = Notification.objects.bulk_create

        def invalid_insert(rows: list[Notification]) -> list[Notification]:
            # Exercise the database NOT NULL constraint inside the real API transaction.
            return insert([*rows, Notification()])

        with (
            patch.object(
                Notification.objects, "bulk_create", side_effect=invalid_insert
            ) as mocked,
            patch("core.api.exceptions.logger.exception"),
        ):
            response = self.client.post(self.url, self.payload, format="json")
        mocked.assert_called_once()
        self.assertEqual(response.status_code, 500)
        self.assertFalse(self.model._default_manager.exists())
        self.assertFalse(Notification.objects.exists())
        self._logger_success(
            "HTTP 500", "Failed notification insert rolled back the request"
        )


class TestOrderNotifications(RequestCreationContract):
    __test__ = True
    model = Order
    url = "/api/orders/"
    permission = "order.view_order"
    entity_type = "order"
    event_type = Notification.EventType.ORDER_CREATED
    title = "Новая заявка на поставку"
    next_status = Order.Status.CREATED

    def build_payload(self) -> dict[str, Any]:
        return dict(
            client=ClientFactory.create().pk,
            customer=CustomerFactory.create().pk,
            warehouse=WarehouseFactory.create().pk,
            delivery_date=date.today(),
            status=Order.Status.DRAFT,
        )

    def test_saved_copy_is_a_new_draft(self) -> None:
        self._logger_header("NOTIFICATIONS: COPY ORDER AS DRAFT")
        self.payload["status"] = Order.Status.CREATED
        source = self.create_request()
        detail = self.client.get(f"{self.url}{source}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(Notification.objects.get().entity_id, str(source))
        self.payload.update(
            status=Order.Status.DRAFT,
            client=detail.data["client"]["id"],
            customer=detail.data["customer"]["id"],
            warehouse=detail.data["warehouse"]["id"],
        )
        copy = self.create_request()
        self.assertNotEqual(source, copy)
        self.assertEqual(Order.objects.get(pk=copy).status, Order.Status.DRAFT)
        self.assertCountEqual(
            Notification.objects.values_list("entity_id", flat=True),
            [str(source), str(copy)],
        )
        self._logger_success("Draft", "Only saving the copy notified viewers")


class TestRepairNotifications(RequestCreationContract):
    __test__ = True
    model = RepairRequest
    url = "/api/repair/requests/"
    permission = "repairs.view_repairrequest"
    entity_type = "repair"
    event_type = Notification.EventType.REPAIR_CREATED
    title = "Новая заявка на ремонт"
    next_status = RepairRequest.Status.CLOSED

    def build_payload(self) -> dict[str, Any]:
        site = ConstructionObjectFactory.create()
        return dict(
            repair_company=RepairCompany.objects.create(name="Company").pk,
            construction_object=site.pk,
            rental_contract=RentalContractFactory.create(customer=site.customer).pk,
            specifications=[
                dict(
                    service=RepairService.objects.create(name="Inspection").pk,
                    quantity="3.00",
                    price_per_item="100.00",
                    is_rebillable=False,
                )
            ],
        )


class TestAdditionalServiceNotifications(RequestCreationContract):
    __test__ = True
    model = AdditionalServiceRequest
    url = "/api/additional_services/"
    permission = "additional_services.view_additionalservicerequest"
    entity_type = "additional_service"
    event_type = Notification.EventType.ADDITIONAL_SERVICE_CREATED
    title = "Новая заявка на дополнительную услугу"
    next_status = AdditionalServiceRequest.Status.CLOSED

    def build_payload(self) -> dict[str, Any]:
        site = ConstructionObjectFactory.create()
        return dict(
            direction="site_work",
            service_date=date.today(),
            construction_object=site.pk,
            rental_contract=RentalContractFactory.create(customer=site.customer).pk,
            carrier=Carrier.objects.create(name="Carrier").pk,
            items=[
                dict(
                    name="Transport",
                    quantity="2.000",
                    cost_per_unit="1000.00",
                    is_rebillable=False,
                )
            ],
        )
