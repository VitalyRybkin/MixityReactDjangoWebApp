from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import transaction
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from core.tests.utils import TestLoggerMixin
from notifications.models import Notification
from notifications.services.notification_service import (
    NotificationContent,
    create_notification,
    create_notifications,
)

BASE = "/api/notifications/"
COUNT = BASE + "unread-count/"
ALL = BASE + "read-all/"
CONTENT: NotificationContent = dict(
    event_type=Notification.EventType.ORDER_CREATED,
    entity_type="order",
    entity_id="42",
    title="New order",
    message="Order 42 created",
)


class NotificationTests(TestLoggerMixin, APITestCase):
    def setUp(self) -> None:
        users = get_user_model().objects
        self.user = users.create_user(username="recipient")
        self.other = users.create_user(username="other")
        self.client.force_authenticate(self.user)

    def create(self) -> Notification:
        item = create_notification(recipient=self.user, actor=self.other, **CONTENT)
        assert item is not None
        return item

    def test_creation_and_deletion(self) -> None:
        self._logger_header("NOTIFICATIONS: CREATION AND DELETION")
        item = self.create()
        self.assertEqual(item.recipient, self.user)
        self.assertEqual(item.actor, self.other)
        self.assertFalse(item.is_read)
        for field, value in CONTENT.items():
            self.assertEqual(getattr(item, field), value)
        self.other.delete()
        item.refresh_from_db()
        self.assertIsNone(item.actor_id)
        self.user.delete()
        self.assertFalse(Notification.objects.exists())
        self._logger_success(
            "Foreign keys",
            "Actor deletion preserves history and recipient deletion clears it",
        )

    def test_recipient_selection(self) -> None:
        self._logger_header("NOTIFICATIONS: RECIPIENT SELECTION")
        inactive = get_user_model().objects.create_user(
            username="inactive", is_active=False
        )
        actor = get_user_model().objects.create_user(username="actor")
        items = create_notifications(
            recipients=[self.user, self.other, self.user, inactive, actor],
            actor=actor,
            **CONTENT,
        )
        self.assertCountEqual(
            [n.recipient_id for n in items], [self.user.pk, self.other.pk]
        )
        self.assertIsNone(create_notification(recipient=actor, actor=actor, **CONTENT))
        self.assertIsNone(create_notification(recipient=inactive, **CONTENT))
        self.assertEqual(Notification.objects.count(), 2)
        self._logger_success(
            "Bulk creation",
            "Only distinct active recipients other than the actor received notifications",
        )

    def test_empty_recipients(self) -> None:
        self._logger_header("NOTIFICATIONS: EMPTY RECIPIENTS")
        self.assertEqual(create_notifications(recipients=[], **CONTENT), [])
        self.assertFalse(Notification.objects.exists())
        self._logger_success("Empty list", "No notifications created")

    def test_jwt_history(self) -> None:
        self._logger_header("NOTIFICATIONS: JWT HISTORY")
        own = self.create()
        create_notification(recipient=self.other, **CONTENT)
        client = APIClient()
        token = AccessToken.for_user(self.user)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        response = client.get(BASE)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()["results"]], [own.pk])
        self._logger_success(
            "HTTP 200", "Bearer token returned only the recipient's history"
        )

    def test_pagination_boundaries(self) -> None:
        self._logger_header("NOTIFICATIONS: PAGINATION BOUNDARIES")
        Notification.objects.bulk_create(
            [Notification(recipient=self.user, **CONTENT) for _ in range(101)]
        )
        for params, expected in [
            ({}, 10),
            ({"page_size": 100}, 100),
            ({"page_size": 101}, 100),
        ]:
            with self.subTest(params=params):
                page = self.client.get(BASE, params).json()
                self.assertEqual(page["count"], 101)
                self.assertEqual(len(page["results"]), expected)
                self.assertIsNotNone(page["next"])
                self._logger_success(str(params), f"{expected} notifications returned")
        self.assertEqual(
            self.client.get(BASE, {"page_size": 100, "page": 3}).status_code, 404
        )
        self._logger_success("HTTP 404", "Nonexistent page rejected")

    def test_rollback(self) -> None:
        self._logger_header("NOTIFICATIONS: ROLLBACK")
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.create()
            create_notifications(recipients=[self.user, self.other], **CONTENT)
            raise RuntimeError
        self.assertFalse(Notification.objects.exists())
        self._logger_success("Transaction", "Single and bulk inserts rolled back")

    def test_history(self) -> None:
        self._logger_header("NOTIFICATIONS: HISTORY")
        first, second, third = self.create(), self.create(), self.create()
        Notification.objects.filter(pk=second.pk).update(created_at=first.created_at)
        page = self.client.get(BASE, {"page_size": 2}).json()
        self.assertEqual(page["count"], 3)
        self.assertEqual([row["id"] for row in page["results"]], [third.pk, second.pk])
        self.assertEqual(
            self.client.get(page["next"]).json()["results"][0]["id"], first.pk
        )
        self.assertEqual(self.client.get(BASE, {"is_read": "invalid"}).status_code, 400)
        self._logger_success(
            "History", "Newest first across pages and invalid filter rejected"
        )

    def test_read_state(self) -> None:
        self._logger_header("NOTIFICATIONS: READ STATE")
        first, second = self.create(), self.create()
        url = f"{BASE}{first.pk}/read/"
        self.assertEqual(self.client.get(COUNT).json(), {"unread_count": 2})
        data = self.client.post(url).json()
        self.assertTrue(data["is_read"])
        self.assertIsNotNone(data["read_at"])
        self.assertEqual(self.client.post(url).json(), data)
        first.refresh_from_db()
        timestamp = first.read_at
        self.assertEqual(self.client.get(COUNT).json(), {"unread_count": 1})
        for state, item in [("true", first), ("false", second)]:
            rows = self.client.get(BASE, {"is_read": state}).json()["results"]
            self.assertEqual([row["id"] for row in rows], [item.pk])
        for count in (1, 0):
            self.assertEqual(self.client.post(ALL).json(), {"updated_count": count})
        first.refresh_from_db()
        self.assertEqual(first.read_at, timestamp)
        self.assertEqual(self.client.get(COUNT).json(), {"unread_count": 0})
        self._logger_success(
            "Read state",
            "Counts and filters updated while the first read timestamp stayed unchanged",
        )

    def test_isolation_including_superusers(self) -> None:
        self._logger_header("NOTIFICATIONS: ISOLATION INCLUDING SUPERUSERS")
        foreign = self.create()
        for user in [
            self.other,
            get_user_model().objects.create_superuser(username="admin"),
        ]:
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(BASE).json()["results"], [])
            self.assertEqual(self.client.get(COUNT).json(), {"unread_count": 0})
            self.assertEqual(
                self.client.post(f"{BASE}{foreign.pk}/read/").status_code, 404
            )
            self.assertEqual(self.client.post(ALL).json(), {"updated_count": 0})
        foreign.refresh_from_db()
        self.assertIsNone(foreign.read_at)
        self._logger_success(
            "HTTP 404", "Other users and superusers could not access the notification"
        )

    def test_anonymous(self) -> None:
        self._logger_header("NOTIFICATIONS: ANONYMOUS")
        self.client.force_authenticate(None)
        for method, url in [
            ("get", BASE),
            ("get", COUNT),
            ("post", ALL),
            ("post", BASE + "1/read/"),
        ]:
            self.assertEqual(getattr(self.client, method)(url).status_code, 401)
        self._logger_success(
            "HTTP 401", "All four endpoints rejected anonymous requests"
        )

    def test_no_public_writes(self) -> None:
        self._logger_header("NOTIFICATIONS: NO PUBLIC WRITES")
        self.assertEqual(self.client.post(BASE).status_code, 405)
        url = f"{BASE}{self.create().pk}/read/"
        self.assertEqual(self.client.patch(url).status_code, 405)
        self.assertEqual(self.client.delete(url).status_code, 405)
        self._logger_success("HTTP 405", "Creation, editing and deletion rejected")

    def test_read_only_admin(self) -> None:
        self._logger_header("NOTIFICATIONS: READ ONLY ADMIN")
        model_admin = admin.site.get_model_admin(Notification)
        request = self.client.get(BASE).wsgi_request
        request.user = get_user_model().objects.create_superuser(username="admin")
        self.assertTrue(model_admin.has_view_permission(request))
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))
        self._logger_success("Admin", "Superuser has view access only")

    def test_schema(self) -> None:
        self._logger_header("NOTIFICATIONS: SCHEMA")
        paths = SchemaGenerator(urlconf="notifications.schema_urls").get_schema(
            public=True
        )["paths"]
        detail = BASE + "{id}/read/"
        self.assertEqual(set(paths), {BASE, COUNT, ALL, detail})
        for url, method, schema in [
            (BASE, "get", "PaginatedNotificationList"),
            (COUNT, "get", "UnreadCount"),
            (ALL, "post", "MarkAllRead"),
            (detail, "post", "Notification"),
        ]:
            self.assertEqual(list(paths[url]), [method])
            operation = paths[url][method]
            self.assertEqual(operation["security"], [{"jwtAuth": []}])
            responses = operation["responses"]
            self.assertIn("401", responses)
            self.assertEqual(
                responses["200"]["content"]["application/json"]["schema"]["$ref"],
                "#/components/schemas/" + schema,
            )
        self.assertIn("404", paths[detail]["post"]["responses"])
        self.assertIn("400", paths[BASE]["get"]["responses"])
        self.assertEqual(
            {p["name"] for p in paths[BASE]["get"]["parameters"]},
            {"page", "page_size", "is_read"},
        )
        self._logger_success(
            "OpenAPI", "JWT security, responses and query parameters verified"
        )
