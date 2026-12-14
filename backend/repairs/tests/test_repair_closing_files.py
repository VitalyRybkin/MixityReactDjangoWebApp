from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission, User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from core.tests.utils import TestLoggerMixin
from repairs.models.repair_request import ClosingFile, RepairRequest, RequestFile


class TestRepairListClosingFiles(APITestCase, TestLoggerMixin):
    viewer: User
    closed: RepairRequest
    open: RepairRequest
    attachment: ClosingFile
    empty_attachment: ClosingFile

    list_url = "/api/repair/requests/"

    @classmethod
    def setUpTestData(cls) -> None:
        cls.viewer = get_user_model().objects.create_user(username="repairs-viewer")
        cls.viewer.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="repairs", codename="view_repairrequest"
            )
        )
        cls.closed = RepairRequest.objects.create(status=RepairRequest.Status.CLOSED)
        cls.open = RepairRequest.objects.create()
        cls.attachment = ClosingFile.objects.create(
            repair_request=cls.closed,
            file_name="Акт закрытия",
            file="repair_closing/act.pdf",
        )
        cls.empty_attachment = ClosingFile.objects.create(repair_request=cls.closed)
        RequestFile.objects.create(
            repair_request=cls.open, file="repair_requests/request.pdf"
        )

    def test_list_exposes_same_closing_file_metadata_as_detail(self) -> None:
        self._logger_header("REPAIR LIST: CLOSING FILE METADATA")
        self.client.force_authenticate(self.viewer)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            sum(ClosingFile._meta.db_table in query["sql"] for query in queries), 1
        )

        listed = {row["id"]: row for row in response.data["results"]}
        self.assertEqual(listed[self.open.pk]["closing_files"], [])
        self.assertCountEqual(
            listed[self.closed.pk]["closing_files"],
            [
                {
                    "id": self.attachment.pk,
                    "file_name": "Акт закрытия",
                    "file": (
                        f"http://testserver{self.list_url}{self.closed.pk}/"
                        f"closing_files/{self.attachment.pk}/content/"
                    ),
                },
                {"id": self.empty_attachment.pk, "file_name": "", "file": None},
            ],
        )
        detail = self.client.get(f"{self.list_url}{self.closed.pk}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertCountEqual(
            listed[self.closed.pk]["closing_files"], detail.data["closing_files"]
        )
        self._logger_success(
            "Closing files", "List and detail returned the same metadata"
        )

    def test_list_still_requires_view_repair_request_permission(self) -> None:
        self._logger_header("REPAIR LIST: CLOSING FILE ACCESS")
        user = get_user_model().objects.create_user(username="no-repairs-access")
        self.client.force_authenticate(user)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 403, response.data)
        self._logger_success("Permission", "List requires repair request view access")
