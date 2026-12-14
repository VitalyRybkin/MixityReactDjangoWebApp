"""Regression tests for the temporary Mixity operational-role access policy."""

from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase

from core.tests.permission_matrix_test_case import ROLE_NAMES
from core.tests.utils import TestLoggerMixin

# The operational workflow is open to all roles.
SHARED_WORKFLOW_PERMISSIONS = (
    "order.view_order",
    "order.add_order",
    "order.change_order",
    "order.export_order",
    "repairs.view_repairrequest",
    "repairs.add_repairrequest",
    "repairs.change_repairrequest",
    "repairs.export_repairrequest",
    "repairs.print_repairrequest_claim",
    "repairs.view_repaircompany",  # read-only picker in repair forms
    "additional_services.view_additionalservicerequest",
    "additional_services.add_additionalservicerequest",
    "additional_services.change_additionalservicerequest",
)

# Deletion stays governed by the existing role matrix. This change must not
# silently expand it while there is no durable audit/soft-delete implementation.
DELETE_MATRIX = {
    "Admins": (True, True, True),
    "Order Manager": (True, True, False),
    "General Manager": (True, True, True),
    "Logistic Manager": (True, True, True),
    "Accountant": (False, True, False),
}
DELETE_PERMISSIONS = (
    "order.delete_order",
    "repairs.delete_repairrequest",
    "additional_services.delete_additionalservicerequest",
)


class TestWorkingSectionsPermissions(TestLoggerMixin, TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        call_command("sync_group_permissions", stdout=StringIO())

    @staticmethod
    def _user(role: str) -> User:
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username="working_section_" + role.lower().replace(" ", "_"),
            password="test_password",
        )
        user.groups.add(Group.objects.get(name=role))
        return user

    def test_all_roles_can_work_with_requests(self) -> None:
        self._logger_header(
            "WORKING SECTIONS PERMISSIONS: " "ALL ROLES CAN WORK WITH REQUESTS"
        )
        for role in ROLE_NAMES:
            user = self._user(role)
            for permission in SHARED_WORKFLOW_PERMISSIONS:
                with self.subTest(role=role, permission=permission):
                    self.assertTrue(user.has_perm(permission))
        self._logger_success(
            "All roles can work with requests",
            "Request permissions verified for each role",
        )

    def test_existing_delete_limits_are_preserved(self) -> None:
        self._logger_header(
            "WORKING SECTIONS PERMISSIONS: " "EXISTING DELETE LIMITS ARE PRESERVED"
        )
        for role, expected in DELETE_MATRIX.items():
            user = self._user(role)
            for permission, allowed in zip(DELETE_PERMISSIONS, expected, strict=True):
                with self.subTest(role=role, permission=permission):
                    self.assertEqual(user.has_perm(permission), allowed)
        self._logger_success(
            "Existing delete limits are preserved",
            "Restricted roles retain their existing delete limits",
        )

    def test_directory_and_catalog_permissions(self) -> None:
        self._logger_header(
            "WORKING SECTIONS PERMISSIONS: " "DIRECTORY AND CATALOG PERMISSIONS"
        )
        order_manager = self._user("Order Manager")
        accountant = self._user("Accountant")

        self.assertFalse(order_manager.has_perm("logistic.view_carrier"))
        self.assertFalse(order_manager.has_perm("logistic.change_carrier"))
        for role in ("General Manager", "Logistic Manager"):
            manager = self._user(role)
            self.assertTrue(manager.has_perm("repairs.add_repaircompany"))
            self.assertTrue(manager.has_perm("repairs.delete_repaircompany"))
        self.assertFalse(accountant.has_perm("catalog.view_product"))
        self._logger_success(
            "Directory and catalog permissions",
            "Role grants verified",
        )
