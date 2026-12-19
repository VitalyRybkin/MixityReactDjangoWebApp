from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from notifications.models import Notification


class NotificationAdminDeletionTests(TestCase):
    def setUp(self) -> None:
        self.staff = User.objects.create_user(username="staff", is_staff=True)
        self.staff.user_permissions.add(
            Permission.objects.get(content_type__app_label="auth", codename="view_user")
        )
        self.client.force_login(self.staff)
        self.target = User.objects.create_user(username="target")
        other = User.objects.create_user(username="other")
        self.received = self.notification(self.target, other)
        self.sent = self.notification(other, self.target)
        self.delete_user = reverse("admin:auth_user_delete", args=[self.target.pk])

    def notification(self, recipient: User, actor: User) -> Notification:
        return Notification.objects.create(
            recipient=recipient,
            actor=actor,
            event_type=Notification.EventType.ORDER_CREATED,
            entity_type="order",
            entity_id="42",
            title="New order",
            message="Order 42 created",
        )

    def allow_user_deletion(self) -> None:
        self.staff.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="auth", codename="delete_user"
            )
        )
        self.assertFalse(self.staff.has_perm("notifications.delete_notification"))

    def assert_user_deleted(self) -> None:
        self.assertFalse(User.objects.filter(pk=self.target.pk).exists())
        self.assertFalse(Notification.objects.filter(pk=self.received.pk).exists())
        self.sent.refresh_from_db()
        self.assertIsNone(self.sent.actor_id)

    def test_staff_can_delete_user_and_apply_notification_relations(self) -> None:
        self.allow_user_deletion()
        confirmation = self.client.get(self.delete_user)
        self.assertEqual(confirmation.status_code, 200)
        self.assertFalse(confirmation.context["perms_lacking"])
        response = self.client.post(self.delete_user, {"post": "yes"})
        self.assertEqual(response.status_code, 302)
        self.assert_user_deleted()

    def test_authorized_user_bulk_delete_applies_notification_relations(self) -> None:
        self.allow_user_deletion()
        response = self.client.post(
            reverse("admin:auth_user_changelist"),
            {
                "action": "delete_selected",
                "_selected_action": self.target.pk,
                "post": "yes",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assert_user_deleted()

    def test_staff_without_delete_user_cannot_delete_recipient(self) -> None:
        response = self.client.post(self.delete_user, {"post": "yes"})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.target.pk).exists())
        self.assertTrue(Notification.objects.filter(pk=self.received.pk).exists())
        self.sent.refresh_from_db()
        self.assertEqual(self.sent.actor_id, self.target.pk)

    def test_superuser_cannot_delete_notification_directly(self) -> None:
        self.client.force_login(User.objects.create_superuser(username="admin"))
        url = reverse(
            "admin:notifications_notification_delete", args=[self.received.pk]
        )
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 403)
        self.assertTrue(Notification.objects.filter(pk=self.received.pk).exists())

    def test_superuser_cannot_bulk_delete_notifications(self) -> None:
        self.client.force_login(User.objects.create_superuser(username="admin"))
        response = self.client.post(
            reverse("admin:notifications_notification_changelist"),
            {
                "action": "delete_selected",
                "_selected_action": [self.received.pk, self.sent.pk],
                "post": "yes",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["action_form"])
        self.assertEqual(Notification.objects.count(), 2)
