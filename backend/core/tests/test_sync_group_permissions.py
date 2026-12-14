"""Regression coverage for role synchronization and local user seeding."""

from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.db.models import Q
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core.management.commands.seed_data import Command as SeedCommand
from core.tests.permission_matrix_test_case import ROLE_NAMES
from core.tests.utils import TestLoggerMixin


class TestGroupSynchronization(TestLoggerMixin, APITestCase):
    def test_exact_grants(self) -> None:
        # Core currently contains abstract mixins. Exercise its grant explicitly.
        content_type, _ = ContentType.objects.get_or_create(
            app_label="core", model="example"
        )
        Permission.objects.create(
            content_type=content_type, codename="view_example", name="View example"
        )
        call_command("sync_group_permissions", stdout=StringIO())
        self.assertSetEqual(
            set(Group.objects.values_list("name", flat=True)), set(ROLE_NAMES)
        )

        shared = {"common", "core", "contacts", "repairs"}
        business = shared | {
            "catalog",
            "order",
            "logistic",
            "stock",
            "additional_services",
        }
        requests = Q(
            content_type__app_label="additional_services",
            content_type__model="additionalservicerequest",
            codename__in=[
                f"{action}_additionalservicerequest"
                for action in ("view", "add", "change", "export")
            ],
        )
        accountant_orders = Q(content_type__app_label="order") & (
            Q(codename__startswith="view_")
            | Q(
                codename__in=[
                    "add_order",
                    "change_order",
                    "export_order",
                    "manage_order_upd",
                ]
            )
        )
        full = set(Permission.objects.filter(content_type__app_label__in=business))
        expected = {
            "Admins": set(Permission.objects.all()),
            "General Manager": full,
            "Logistic Manager": full,
            "Order Manager": set(
                Permission.objects.filter(
                    Q(content_type__app_label__in=shared | {"catalog", "order"})
                    | requests
                )
            ),
            "Accountant": set(
                Permission.objects.filter(
                    Q(content_type__app_label__in=shared | {"stock", "logistic"})
                    | requests
                    | accountant_orders
                )
            ),
        }
        for name, grants in expected.items():
            with self.subTest(role=name):
                self.assertSetEqual(
                    set(Group.objects.get(name=name).permissions.all()), grants
                )

    def test_resync_preserves_memberships_and_unrelated_groups(self) -> None:
        custom = Group.objects.create(name="Local group")
        existing = Group.objects.create(name="Logistic Manager")
        permission = Permission.objects.get(
            content_type__app_label="auth", codename="change_user"
        )
        custom.permissions.add(permission)
        existing.permissions.add(permission)
        user = get_user_model().objects.create_user(username="existing")
        user.groups.add(custom, existing)

        def snapshot() -> dict[Group, set[Permission]]:
            return {
                group: set(group.permissions.all()) for group in Group.objects.all()
            }

        call_command("sync_group_permissions", stdout=StringIO())
        before = snapshot()
        self.assertNotIn(permission, before[existing])
        self.assertEqual(
            before[existing], before[Group.objects.get(name="General Manager")]
        )
        call_command("sync_group_permissions", stdout=StringIO())
        self.assertEqual(snapshot(), before)
        self.assertSetEqual(set(user.groups.all()), {existing, custom})
        self.assertSetEqual(set(custom.permissions.all()), {permission})

    @override_settings(DEBUG=True)
    def test_seed_synchronizes_before_assignment_and_is_repeatable(self) -> None:
        Group.objects.create(name="Existing group")

        def load_users() -> list[dict[str, object]]:
            for role in ROLE_NAMES:
                self.assertTrue(Group.objects.get(name=role).permissions.exists())
            return [{"username": "sample", "groups": ["General Manager"]}]

        with patch.object(SeedCommand, "_load_users", side_effect=load_users):
            call_command("seed_data", stdout=StringIO())
            manager = Group.objects.get(name="General Manager")
            user = get_user_model().objects.get(username="sample")
            manager.permissions.clear()
            call_command("seed_data", stdout=StringIO())
        self.assertEqual(get_user_model().objects.get(username="sample"), user)
        self.assertEqual(user.groups.get(), manager)
        self.assertEqual(Group.objects.count(), len(ROLE_NAMES) + 1)

    def test_business_managers_cannot_administer_accounts(self) -> None:
        call_command("sync_group_permissions", stdout=StringIO())
        url = reverse("current_user")
        for role in ("General Manager", "Logistic Manager"):
            with self.subTest(role=role):
                user = get_user_model().objects.create_user(
                    username=role.replace(" ", "_")
                )
                user.groups.add(Group.objects.get(name=role))
                self.client.force_authenticate(user=user)
                response = self.client.get(url)
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(response.data["groups"], [role])
                self.assertSetEqual(
                    set(response.data["permissions"]), user.get_all_permissions()
                )
                self.assertFalse(
                    any(
                        p.startswith(("admin.", "auth."))
                        for p in user.get_all_permissions()
                    )
                )
                response = self.client.patch(
                    url,
                    {"is_superuser": True, "is_staff": True, "groups": ["Admins"]},
                    format="json",
                )
                self.assertEqual(
                    response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED
                )
                user.refresh_from_db()
                self.assertFalse(user.is_staff)
                self.assertFalse(user.is_superuser)
                self.assertEqual(user.groups.get().name, role)
                self.client.force_login(user)
                self.assertRedirects(
                    self.client.get(reverse("admin:index")),
                    "/admin/login/?next=/admin/",
                    fetch_redirect_response=False,
                )
                self.client.logout()
