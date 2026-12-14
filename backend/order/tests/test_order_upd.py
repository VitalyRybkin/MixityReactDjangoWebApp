from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.http import FileResponse
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from PIL import Image
from pypdf import PdfWriter
from rest_framework import status
from rest_framework.test import APITestCase

from core.security.clamav import ClamAVUnavailableError, MalwareDetectedError
from core.tests.authentication_tests import AuthenticationContractMixin
from core.tests.http_method_tests import DisallowedMethodsContractMixin
from core.tests.utils import TestLoggerMixin
from order.models import Order
from order.routes import OrderRoutes
from order.serializers.order_serializers.create_order_serializers import (
    OrderWriteSerializer,
)
from order.tests.factories import OrderFactory


def make_test_pdf() -> SimpleUploadedFile:
    buffer = BytesIO()

    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(buffer)

    return SimpleUploadedFile(
        name="upd.pdf",
        content=buffer.getvalue(),
        content_type="application/pdf",
    )


class TestOrderUpdUploadAPIView(
    DisallowedMethodsContractMixin,
    APITestCase,
    AuthenticationContractMixin,
    TestLoggerMixin,
):
    """
    Tests the OrderUpdUploadAPIView view.
    """

    disallowed_methods = (
        "get",
        "post",
        "put",
        "delete",
    )
    authentication_method = "patch"

    def setUp(self) -> None:
        super().setUp()

        user_model = get_user_model()

        self.user = user_model.objects.create_superuser(
            username="test_upd_admin",
            email="test_upd_admin@example.com",
            password="test_password",
        )

        self.client.force_authenticate(user=self.user)

        self.order = OrderFactory.create()

        self.url = reverse(
            f"order_orders:{OrderRoutes.UPLOAD_UPD.name}",
            kwargs={"pk": self.order.pk},
        )
        self.content_url = reverse(
            f"order_orders:{OrderRoutes.VIEW_UPD.name}",
            kwargs={"pk": self.order.pk},
        )

        self.temp_media = TemporaryDirectory()
        self.override_media = override_settings(
            MEDIA_ROOT=self.temp_media.name,
        )
        self.override_media.enable()

    def tearDown(self) -> None:
        self.override_media.disable()
        self.temp_media.cleanup()

        super().tearDown()

    def test_disallowed_methods_return_405(self) -> None:
        """
        Tests that disallowed methods return a 405 Method Not Allowed status.
        """
        self._disallowed_methods_logic()

    def test_upload_valid_pdf(self) -> None:
        """
        Tests that uploading a valid PDF using a randomized server-side filename
        returns a 200 OK status.
        """
        self._logger_header("PDF VALIDATION: Upload a valid PDF file.")

        original_filename = "secret_customer_invoice_123.pdf"

        file = make_test_pdf()
        file.name = original_filename

        response = self.client.patch(
            self.url,
            {"upd_pdf": file},
            format="multipart",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.order.refresh_from_db()

        self.assertTrue(self.order.upd_pdf)

        stored_name = self.order.upd_pdf.name
        parts = stored_name.split("/")

        self.assertEqual(parts[0], "docs")
        self.assertEqual(parts[1], "upd")
        self.assertEqual(len(parts[2]), 4)
        self.assertTrue(parts[2].isdigit())

        stored_filename = parts[3]
        stem, extension = stored_filename.rsplit(".", 1)

        self.assertEqual(extension, "pdf")
        self.assertEqual(len(stem), 32)

        # UUID hex must contain only hexadecimal characters.
        int(stem, 16)

        # Original user-controlled filename must not reach storage.
        self.assertNotIn(original_filename, stored_name)
        self.assertNotIn("secret_customer_invoice_123", stored_name)

        self.assertTrue(self.order.upd_pdf.storage.exists(stored_name))
        self.assertEqual(
            response.data["upd_pdf"], f"http://testserver{self.content_url}"
        )

        self._logger_success("Verified", "PDF stored with randomized UUID filename")

    def test_upload_fake_pdf_returns_400(self) -> None:
        """Upload a fake PDF file."""
        self._logger_header("PDF VALIDATION:  Upload a fake PDF file.")

        file = SimpleUploadedFile(
            name="fake.pdf",
            content=b"This is definitely not a PDF",
            content_type="application/pdf",
        )

        response = self.client.patch(
            self.url,
            {"upd_pdf": file},
            format="multipart",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
            response.data,
        )

        self.assertIn("errors", response.data)
        self.assertIn("upd_pdf", response.data["errors"])

        self.order.refresh_from_db()
        self.assertFalse(self.order.upd_pdf)

        self._logger_success("Fake PDF rejected", "HTTP 400")

    def test_delete_upd_pdf(self) -> None:
        """Delete the uploaded PDF file."""
        self._logger_header("PDF VALIDATION:  Delete the uploaded PDF file.")

        file = make_test_pdf()

        response = self.client.patch(
            self.url,
            {"upd_pdf": file},
            format="multipart",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.order.refresh_from_db()

        old_file_name = self.order.upd_pdf.name
        storage = self.order.upd_pdf.storage

        self.assertTrue(storage.exists(old_file_name))

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(
                self.url,
                {"upd_pdf": None},
                format="json",
            )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.order.refresh_from_db()

        self.assertFalse(self.order.upd_pdf)
        self.assertFalse(storage.exists(old_file_name))
        self._logger_success("Verified", "PDF deleted successfully.")

    def test_replace_upd_pdf_deletes_old_file(self) -> None:
        """Replace the uploaded PDF file and delete the old file."""
        self._logger_header(
            "PDF VALIDATION:  Replace the uploaded PDF file and delete the old file."
        )

        old_file = make_test_pdf()

        response = self.client.patch(
            self.url,
            {"upd_pdf": old_file},
            format="multipart",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.order.refresh_from_db()

        old_file_name = self.order.upd_pdf.name
        storage = self.order.upd_pdf.storage

        self.assertTrue(storage.exists(old_file_name))

        new_file = make_test_pdf()
        new_file.name = "new_upd.pdf"

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(
                self.url,
                {"upd_pdf": new_file},
                format="multipart",
            )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.order.refresh_from_db()

        new_file_name = self.order.upd_pdf.name

        self.assertNotEqual(old_file_name, new_file_name)
        self.assertFalse(storage.exists(old_file_name))
        self.assertTrue(storage.exists(new_file_name))

        self._logger_success("Upload allowed with change_order permission", "HTTP 200")

    @patch("core.validators.files.scan_file_for_malware")
    def test_upload_pdf_with_malware_returns_400(
        self,
        mock_scan: MagicMock,
    ) -> None:
        """Upload a PDF file with malware."""
        self._logger_header("PDF VALIDATION:  Upload a PDF file with malware.")

        mock_scan.side_effect = MalwareDetectedError("Eicar-Test-Signature FOUND")

        file = make_test_pdf()

        response = self.client.patch(
            self.url,
            {"upd_pdf": file},
            format="multipart",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
            response.data,
        )

        self.assertIn("errors", response.data)
        self.assertIn("upd_pdf", response.data["errors"])

        self.order.refresh_from_db()

        self.assertFalse(self.order.upd_pdf)

        mock_scan.assert_called_once()

        self._logger_success("PDF with malware rejected", "HTTP 400")

    @patch("core.validators.files.scan_file_for_malware")
    def test_upload_pdf_when_clamav_unavailable_returns_503(
        self,
        mock_scan: MagicMock,
    ) -> None:
        """Upload a PDF file when ClamAV is unavailable."""
        self._logger_header(
            "PDF VALIDATION:  Upload a PDF file when ClamAV is unavailable."
        )

        mock_scan.side_effect = ClamAVUnavailableError("ClamAV недоступен.")

        file = make_test_pdf()

        with (
            self.assertLogs("core.api.exceptions", level="ERROR"),
            self.assertLogs("django.request", level="ERROR"),
        ):
            response = self.client.patch(
                self.url,
                {"upd_pdf": file},
                format="multipart",
            )

        self.assertEqual(
            response.status_code,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            response.data,
        )

        self.order.refresh_from_db()

        self.assertFalse(self.order.upd_pdf)

        mock_scan.assert_called_once()

        self._logger_success("Antivirus unavailable handled correctly", "HTTP 503")

    def test_upload_without_change_order_permission_returns_403(self) -> None:
        """Upload a PDF file without change order permission."""
        self._logger_header(
            "PDF VALIDATION:  Upload a PDF file without change order permission."
        )

        user_model = get_user_model()

        user = user_model.objects.create_user(
            username="test_upd_no_permission",
            password="test_password",
        )

        self.client.force_authenticate(user=user)

        file = make_test_pdf()

        response = self.client.patch(
            self.url,
            {"upd_pdf": file},
            format="multipart",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
            response.data,
        )

        self.order.refresh_from_db()

        self.assertFalse(self.order.upd_pdf)

        self._logger_success(
            "Upload denied without change_order permission",
            "HTTP 403",
        )

    def test_upload_with_manage_order_upd_permission_returns_200(self) -> None:
        """
        Upload a PDF file with manage_order_upd permission.
        """
        self._logger_header(
            "PDF VALIDATION:  Upload a PDF file with change order permission."
        )
        user_model = get_user_model()

        user = user_model.objects.create_user(
            username="test_upd_change_permission",
            password="test_password",
        )

        permission = Permission.objects.get(
            content_type__app_label="order",
            codename="manage_order_upd",
        )
        user.user_permissions.add(permission)

        self.client.force_authenticate(user=user)

        file = make_test_pdf()

        response = self.client.patch(
            self.url,
            {"upd_pdf": file},
            format="multipart",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
            response.data,
        )

        self.order.refresh_from_db()

        self.assertTrue(self.order.upd_pdf)
        self._logger_success("Verified", "PDF replaced successfully.")

    def test_upd_access_requires_order_view_permission(self) -> None:
        self._logger_header("UPD ACCESS: Require order view permission")
        uploaded = self.client.patch(self.url, {"upd_pdf": make_test_pdf()})
        self.assertEqual(uploaded.status_code, 200, uploaded.data)

        self.client.force_authenticate(user=None)
        anonymous = self.client.get(self.content_url, HTTP_ACCEPT="application/pdf")
        self.assertEqual(anonymous.status_code, 401, anonymous.data)
        self.assertEqual(anonymous["Content-Type"], "application/json")

        manager = get_user_model().objects.create_user(username="upd-manager")
        manager.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="order", codename="manage_order_upd"
            )
        )
        self.client.force_authenticate(user=manager)
        forbidden = self.client.get(self.content_url, HTTP_ACCEPT="application/pdf")
        self.assertEqual(forbidden.status_code, 403, forbidden.data)
        self.assertEqual(forbidden["Content-Type"], "application/json")

        viewer = get_user_model().objects.create_user(username="upd-viewer")
        viewer.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="order", codename="view_order"
            )
        )
        self.client.force_authenticate(user=viewer)
        self.assertEqual(self.client.head(self.content_url).status_code, 200)
        self.assertEqual(
            self.client.patch(self.url, {"upd_pdf": None}, format="json").status_code,
            403,
        )
        self._logger_success("UPD permissions", "View and upload permissions enforced")

    def test_legacy_pdf_download_and_metadata_use_protected_route(self) -> None:
        self._logger_header(
            "UPD DOWNLOAD: Serve legacy PDFs through the protected route"
        )
        content = make_test_pdf().read()
        stored_name = self.order.upd_pdf.storage.save(
            "docs/upd/2024/legacy report.pdf", ContentFile(content)
        )
        Order.objects.filter(pk=self.order.pk).update(upd_pdf=stored_name)

        detail_url = reverse(
            f"order_orders:{OrderRoutes.DETAIL.name}", kwargs={"pk": self.order.pk}
        )
        detail = self.client.get(detail_url)
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual(detail.data["upd_pdf"], f"http://testserver{self.content_url}")

        response = self.client.get(self.content_url, HTTP_ACCEPT="application/pdf")
        self.assertEqual(response.status_code, 200)
        assert isinstance(response, FileResponse)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(
            response["Content-Disposition"], 'inline; filename="legacy report.pdf"'
        )
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(b"".join(response.streaming_content), content)

        head = self.client.head(self.content_url, HTTP_ACCEPT="application/pdf")
        self.assertEqual(head.status_code, 200)
        assert isinstance(head, FileResponse)
        self.assertEqual(head["Content-Disposition"], response["Content-Disposition"])
        self.assertEqual(head["Content-Length"], str(len(content)))
        self.assertEqual(b"".join(head.streaming_content), b"")

        attachment = self.client.get(self.content_url, {"download": "1"})
        self.assertEqual(
            attachment["Content-Disposition"],
            'attachment; filename="legacy report.pdf"',
        )
        assert isinstance(attachment, FileResponse)
        self.assertEqual(b"".join(attachment.streaming_content), content)
        self.order.refresh_from_db()
        self.assertEqual(self.order.upd_pdf.name, stored_name)
        self._logger_success("Legacy PDF", "Headers, content, and stored path verified")

    def test_missing_storage_object_returns_404(self) -> None:
        self._logger_header("UPD DOWNLOAD: Handle a missing storage object")
        Order.objects.filter(pk=self.order.pk).update(
            upd_pdf="docs/upd/2024/missing.pdf"
        )
        response = self.client.get(self.content_url, HTTP_ACCEPT="application/pdf")
        self.assertEqual(response.status_code, 404, response.data)
        self.assertEqual(response["Content-Type"], "application/json")
        self._logger_success("Missing UPD", "HTTP 404 with a JSON response")

    def test_unknown_legacy_content_is_download_only(self) -> None:
        self._logger_header(
            "UPD DOWNLOAD: Serve unknown legacy content as an attachment"
        )
        content = b"legacy input"
        stored_name = self.order.upd_pdf.storage.save(
            "docs/upd/2024/legacy.pdf", ContentFile(content)
        )
        Order.objects.filter(pk=self.order.pk).update(upd_pdf=stored_name)
        response = self.client.get(self.content_url)
        self.assertEqual(response.status_code, 200)
        assert isinstance(response, FileResponse)
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        self.assertTrue(response["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(b"".join(response.streaming_content), content)
        self._logger_success(
            "Unknown legacy content", "Attachment and content verified"
        )

    def test_legacy_jpeg_is_download_only_for_orders(self) -> None:
        self._logger_header("UPD DOWNLOAD: Serve legacy JPEGs as attachments")
        buffer = BytesIO()
        with Image.new("RGB", (4, 4), "white") as image:
            image.save(buffer, format="JPEG")
        content = buffer.getvalue()
        stored_name = self.order.upd_pdf.storage.save(
            "docs/upd/2024/legacy.jpg", ContentFile(content)
        )
        Order.objects.filter(pk=self.order.pk).update(upd_pdf=stored_name)

        response = self.client.get(self.content_url)

        assert isinstance(response, FileResponse)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertEqual(
            response["Content-Disposition"], 'attachment; filename="legacy.jpg"'
        )
        self.assertEqual(b"".join(response.streaming_content), content)
        self._logger_success("Legacy JPEG", "Attachment and content verified")

    def test_storage_and_database_failures_preserve_existing_upd(self) -> None:
        self._logger_header("UPD REPLACEMENT: Preserve the file after failed writes")
        initial = self.client.patch(self.url, {"upd_pdf": make_test_pdf()})
        self.assertEqual(initial.status_code, 200, initial.data)
        self.order.refresh_from_db()
        original_name = self.order.upd_pdf.name
        storage = self.order.upd_pdf.storage

        rejected = self.client.patch(
            self.url,
            {"upd_pdf": SimpleUploadedFile("bad.pdf", b"not a PDF")},
        )
        self.assertEqual(rejected.status_code, 400, rejected.data)

        with (
            patch.object(storage, "_save", side_effect=OSError("test storage failure")),
            self.assertLogs("core.api.exceptions", level="ERROR"),
            self.assertLogs("django.request", level="ERROR"),
        ):
            response = self.client.patch(self.url, {"upd_pdf": make_test_pdf()})
        self.assertEqual(response.status_code, 500, response.data)

        save_order = Order.save

        def rollback_after_save(instance: Order, **kwargs: Any) -> None:
            save_order(instance, **kwargs)
            raise IntegrityError("test database rollback")

        with (
            patch.object(Order, "save", rollback_after_save),
            self.assertLogs("core.api.exceptions", level="ERROR"),
            self.assertLogs("django.request", level="ERROR"),
        ):
            response = self.client.patch(self.url, {"upd_pdf": make_test_pdf()})
        self.assertEqual(response.status_code, 500, response.data)
        self.order.refresh_from_db()
        self.assertEqual(self.order.upd_pdf.name, original_name)
        self.assertTrue(storage.exists(original_name))
        self.assertEqual(
            [
                file.relative_to(self.temp_media.name).as_posix()
                for file in Path(self.temp_media.name).rglob("*.pdf")
            ],
            [original_name],
        )
        self._logger_success("Failed replacement", "Original path and file preserved")

    def test_replacing_upd_does_not_remove_a_shared_legacy_file(self) -> None:
        self._logger_header("UPD REPLACEMENT: Preserve a shared legacy file")
        initial = self.client.patch(self.url, {"upd_pdf": make_test_pdf()})
        self.assertEqual(initial.status_code, 200, initial.data)
        self.order.refresh_from_db()
        shared_name = self.order.upd_pdf.name
        second_order = OrderFactory.create(upd_pdf=shared_name)
        with self.captureOnCommitCallbacks(execute=True):
            replacement = self.client.patch(self.url, {"upd_pdf": make_test_pdf()})
        self.assertEqual(replacement.status_code, 200, replacement.data)
        self.order.refresh_from_db()
        second_order.refresh_from_db()
        self.assertNotEqual(self.order.upd_pdf.name, shared_name)
        self.assertEqual(second_order.upd_pdf.name, shared_name)
        self.assertTrue(second_order.upd_pdf.storage.exists(shared_name))
        self._logger_success("Shared legacy file", "Other order retains access")

    def test_ordinary_order_edit_cannot_restore_an_old_upd_reference(self) -> None:
        self._logger_header(
            "UPD REPLACEMENT: Keep the current file during an order edit"
        )
        initial = self.client.patch(self.url, {"upd_pdf": make_test_pdf()})
        self.assertEqual(initial.status_code, 200, initial.data)
        self.order.refresh_from_db()
        stale = OrderWriteSerializer(
            self.order, data={"description": "Unrelated order edit"}, partial=True
        )
        self.assertTrue(stale.is_valid(), stale.errors)

        with self.captureOnCommitCallbacks(execute=True):
            replacement = self.client.patch(self.url, {"upd_pdf": make_test_pdf()})
        self.assertEqual(replacement.status_code, 200, replacement.data)
        replaced_name = Order.objects.get(pk=self.order.pk).upd_pdf.name
        self.assertNotEqual(self.order.upd_pdf.name, replaced_name)

        stale.save()
        self.order.refresh_from_db()
        self.assertEqual(self.order.description, "Unrelated order edit")
        self.assertEqual(self.order.upd_pdf.name, replaced_name)
        self._logger_success("Order edit", "Replacement UPD reference preserved")


class OrderUpdOpenApiTests(TestLoggerMixin, SimpleTestCase):
    def test_authenticated_multipart_upload_and_binary_content_are_documented(
        self,
    ) -> None:
        self._logger_header("UPD OPENAPI: Document authenticated uploads and downloads")
        document = SchemaGenerator().get_schema(public=True)
        assert document is not None
        content = document["paths"]["/api/orders/{id}/upd/"]["get"]
        upload = document["paths"]["/api/orders/{id}/upload_upd/"]["patch"]
        self.assertEqual(content["security"], [{"jwtAuth": []}])
        self.assertEqual(upload["security"], [{"jwtAuth": []}])
        self.assertEqual(
            content["responses"]["200"]["content"]["application/pdf"]["schema"],
            {"type": "string", "format": "binary"},
        )
        self.assertIn("application/json", content["responses"]["404"]["content"])
        body = upload["requestBody"]["content"]
        multipart_ref = body["multipart/form-data"]["schema"]["$ref"]
        multipart = document["components"]["schemas"][multipart_ref.rsplit("/", 1)[-1]]
        self.assertEqual(multipart["properties"]["upd_pdf"]["format"], "binary")
        self.assertEqual(
            body["application/json"]["schema"]["properties"]["upd_pdf"]["enum"], [None]
        )
        self.assertIn("application/json", upload["responses"]["400"]["content"])
        self._logger_success(
            "UPD OpenAPI", "Authentication and response formats verified"
        )
