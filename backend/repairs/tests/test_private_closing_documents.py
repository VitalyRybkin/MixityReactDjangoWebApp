from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from typing import Any, cast
from unittest import skipUnless
from unittest.mock import patch
from uuid import UUID
from zipfile import ZipFile, ZipInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission, User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, close_old_connections, connection, connections
from django.http import FileResponse, StreamingHttpResponse
from django.test import SimpleTestCase, override_settings
from drf_spectacular.generators import SchemaGenerator
from PIL import Image
from pypdf import PdfWriter
from rest_framework.test import APIClient, APITestCase, APITransactionTestCase

from core.security.clamav import ClamAVUnavailableError, MalwareDetectedError
from core.tests.utils import TestLoggerMixin
from core.validators.files import MAX_INCOMING_FILE_SIZE
from repairs.models.repair_request import ClosingFile, RepairRequest
from repairs.views.repair_file_views import (
    RepairClosingFileRetrieveUpdateDestroyAPIView,
)


def pdf_upload(
    name: str = "document.pdf", client_type: str = "application/pdf"
) -> SimpleUploadedFile:
    output = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(output)
    return SimpleUploadedFile(name, output.getvalue(), content_type=client_type)


def jpeg_upload(name: str, client_type: str) -> SimpleUploadedFile:
    output = BytesIO()
    Image.new("RGB", (4, 4), "white").save(output, format="JPEG")
    return SimpleUploadedFile(name, output.getvalue(), content_type=client_type)


def closing_files_url(repair_pk: int) -> str:
    return f"/api/repair/requests/{repair_pk}/closing_files/"


def read_content(response: StreamingHttpResponse) -> bytes:
    # Django's test client closes the response when its stream is exhausted.
    return b"".join(cast(Iterable[bytes], response.streaming_content))


class TestPrivateClosingDocuments(APITestCase, TestLoggerMixin):
    admin: User
    repair: RepairRequest
    other_repair: RepairRequest

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = get_user_model().objects.create_superuser(
            username="closing-doc-admin"
        )
        cls.repair = RepairRequest.objects.create()
        cls.other_repair = RepairRequest.objects.create()

    def setUp(self) -> None:
        self.media = TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        settings = override_settings(MEDIA_ROOT=self.media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.client.force_authenticate(self.admin)
        self.url = closing_files_url(self.repair.pk)

    def _create_legacy(
        self, name: str = "legacy-report.pdf", data: bytes | None = None
    ) -> ClosingFile:
        storage = ClosingFile._meta.get_field("file").storage
        stored_name = storage.save(
            f"repair_closing/{name}",
            ContentFile(data if data is not None else pdf_upload().read()),
        )
        return ClosingFile.objects.create(repair_request=self.repair, file=stored_name)

    def _file_url(self, attachment: ClosingFile) -> str:
        return f"{self.url}{attachment.pk}/"

    def _stored_paths(self) -> set[str]:
        root = Path(self.media.name)
        return {
            path.relative_to(root).as_posix()
            for path in root.rglob("*")
            if path.is_file()
        }

    def test_pdf_names_are_random_and_independent_of_submitted_path(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: RANDOM PDF NAMES")
        for _ in range(2):
            response = self.client.post(
                self.url,
                {
                    "file": pdf_upload(r"..\reports\invoice.PDF", "text/plain"),
                    "file_name": "Акт",
                },
                format="multipart",
            )
            self.assertEqual(response.status_code, 201, response.data)
            attachment = ClosingFile.objects.get(pk=response.data["id"])
            self.assertEqual(attachment.file_name, "Акт")
            self.assertEqual(
                response.data["file"],
                f"http://testserver{self._file_url(attachment)}content/",
            )
            path = Path(attachment.file.name)
            self.assertEqual(path.parent.as_posix(), "repair_closing")
            self.assertEqual(path.suffix, ".pdf")
            self.assertEqual(UUID(hex=path.stem).version, 4)

        self.assertEqual(len(self._stored_paths()), 2)
        self._logger_success(
            "Filename", "Two uploads with the same input name stored separate PDFs"
        )

    def test_accepts_jpeg_content_on_post_and_replacement(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: JPEG CONTENT")
        response = self.client.post(
            self.url,
            {"file": jpeg_upload("report.JPEG", "application/pdf")},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        attachment = ClosingFile.objects.get(pk=response.data["id"])
        previous_name = attachment.file.name
        self.assertTrue(previous_name.endswith(".jpeg"))
        with self.captureOnCommitCallbacks(execute=True):
            replacement = self.client.put(
                self._file_url(attachment),
                {"file": jpeg_upload("report.JPG", "application/octet-stream")},
                format="multipart",
            )
        self.assertEqual(replacement.status_code, 200, replacement.data)
        attachment.refresh_from_db()
        self.assertTrue(attachment.file.name.endswith(".jpg"))
        self.assertEqual(self._stored_paths(), {attachment.file.name})
        preview = self.client.get(f"{self._file_url(attachment)}content/")
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview["Content-Type"], "image/jpeg")
        self.assertTrue(preview["Content-Disposition"].startswith("inline"))
        self.assertTrue(
            read_content(cast(FileResponse, preview)).startswith(b"\xff\xd8")
        )
        self._logger_success(
            "JPEG", "Content determined validation and preview MIME type"
        )

    def test_every_write_method_rejects_invalid_files(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: POST, PUT AND PATCH VALIDATION")
        attachment = self._create_legacy()
        original_path = attachment.file.name
        cases = {
            "wrong extension": lambda: pdf_upload("report.txt"),
            "non-PDF": lambda: SimpleUploadedFile(
                "report.pdf", b"plain text", "application/pdf"
            ),
            "malformed PDF": lambda: SimpleUploadedFile(
                "report.pdf", b"%PDF-1.6\ninvalid", "application/pdf"
            ),
            "non-JPEG": lambda: SimpleUploadedFile(
                "report.jpg", b"plain text", "image/jpeg"
            ),
            "empty": lambda: SimpleUploadedFile("report.pdf", b"", "application/pdf"),
            "oversized": lambda: SimpleUploadedFile(
                "report.pdf", b"a" * (MAX_INCOMING_FILE_SIZE + 1), "application/pdf"
            ),
        }
        for method in (self.client.post, self.client.put, self.client.patch):
            url = self.url if method == self.client.post else self._file_url(attachment)
            for label, create_file in cases.items():
                with self.subTest(method=method.__name__, case=label):
                    response = method(url, {"file": create_file()}, format="multipart")
                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertIn("file", response.data["errors"])
                    attachment.refresh_from_db()
                    self.assertEqual(attachment.file.name, original_path)
                    self.assertEqual(self._stored_paths(), {original_path})
        self.assertEqual(ClosingFile.objects.count(), 1)
        self._logger_success(
            "Validation",
            "All methods rejected invalid uploads and retained the legacy file",
        )

    def test_antivirus_failures_preserve_current_file(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: ANTIVIRUS FAILURE")
        attachment = self._create_legacy()
        for failure, expected_status in (
            (MalwareDetectedError("detected"), 400),
            (ClamAVUnavailableError("unavailable"), 503),
        ):
            with self.subTest(status=expected_status):
                with patch(
                    "core.validators.files.scan_file_for_malware", side_effect=failure
                ):
                    response = self.client.put(
                        self._file_url(attachment),
                        {"file": pdf_upload()},
                        format="multipart",
                    )
                self.assertEqual(response.status_code, expected_status, response.data)
                if expected_status == 400:
                    self.assertIn("file", response.data["errors"])
                self.assertEqual(self._stored_paths(), {attachment.file.name})
        self._logger_success(
            "Antivirus", "Detection and unavailability both blocked replacement"
        )

    def test_upload_to_missing_parent_leaves_no_blob(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: MISSING PARENT")
        response = self.client.post(
            closing_files_url(self.other_repair.pk + 1000),
            {"file": pdf_upload()},
            format="multipart",
        )
        self.assertEqual(response.status_code, 404, response.data)
        self.assertEqual(ClosingFile.objects.count(), 0)
        self.assertEqual(self._stored_paths(), set())
        self._logger_success("Parent", "No file was created for a missing repair")

    def test_storage_and_database_failures_preserve_previous_blob(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: REPLACEMENT FAILURE")
        self.client.raise_request_exception = False
        attachment = self._create_legacy()
        original_path = attachment.file.name
        original_save = ClosingFile.save

        def save_then_fail(instance: ClosingFile, *args: Any, **kwargs: Any) -> None:
            original_save(instance, *args, **kwargs)
            raise IntegrityError("injected SQL failure after storage write")

        failures = (
            patch.object(
                attachment.file.storage, "save", side_effect=OSError("storage failure")
            ),
            patch.object(ClosingFile, "save", save_then_fail),
        )
        for operation in failures:
            with operation:
                response = self.client.patch(
                    self._file_url(attachment),
                    {"file": pdf_upload()},
                    format="multipart",
                )
            self.assertEqual(response.status_code, 500, response.data)
            attachment.refresh_from_db()
            self.assertEqual(attachment.file.name, original_path)
            self.assertEqual(self._stored_paths(), {original_path})
        self._logger_success("Replacement", "Old file survived both failure paths")

    def test_failed_database_create_cleans_new_blob(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: CREATE ROLLBACK")
        self.client.raise_request_exception = False
        original_save = ClosingFile.save

        def save_then_fail(instance: ClosingFile, *args: Any, **kwargs: Any) -> None:
            original_save(instance, *args, **kwargs)
            raise IntegrityError("injected SQL failure after storage write")

        with patch.object(ClosingFile, "save", save_then_fail):
            response = self.client.post(
                self.url, {"file": pdf_upload()}, format="multipart"
            )
        self.assertEqual(response.status_code, 500, response.data)
        self.assertEqual(self._stored_paths(), set())
        self.assertEqual(ClosingFile.objects.count(), 0)
        self._logger_success("Rollback", "The failed insert left no attachment or blob")

    def test_deletion_preserves_shared_legacy_blob_until_last_reference(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: SHARED LEGACY FILE")
        attachment = self._create_legacy()
        original_path = attachment.file.name
        other = ClosingFile.objects.create(
            repair_request=self.other_repair, file=original_path
        )
        with self.captureOnCommitCallbacks(execute=True):
            first = self.client.delete(self._file_url(attachment))
        self.assertEqual(first.status_code, 204, first.data)
        self.assertEqual(self._stored_paths(), {original_path})
        with self.captureOnCommitCallbacks(execute=True):
            last = self.client.delete(
                f"{closing_files_url(self.other_repair.pk)}{other.pk}/"
            )
        self.assertEqual(last.status_code, 204, last.data)
        self.assertEqual(self._stored_paths(), set())
        self._logger_success(
            "Deletion",
            "The shared physical file survived until the last record was deleted",
        )

    def test_content_access_matches_both_existing_metadata_paths(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: CONTENT PERMISSIONS")
        attachment = self._create_legacy()
        content_url = f"{self._file_url(attachment)}content/"
        self.client.force_authenticate(user=None)
        for method in (self.client.get, self.client.head):
            response = method(content_url)
            self.assertEqual(response.status_code, 401)

        for permission_set in (
            (),
            ("view_repairrequest",),
            ("view_closingfile",),
            ("view_repairrequest", "view_closingfile"),
        ):
            with self.subTest(permissions=permission_set):
                user = get_user_model().objects.create_user(
                    username=f"reader-{','.join(permission_set)}"
                )
                user.user_permissions.set(
                    Permission.objects.filter(
                        content_type__app_label="repairs", codename__in=permission_set
                    )
                )
                self.client.force_authenticate(user)
                parent = self.client.get(f"/api/repair/requests/{self.repair.pk}/")
                nested = self.client.get(self._file_url(attachment))
                content = self.client.get(content_url)
                self.assertEqual(
                    parent.status_code,
                    200 if "view_repairrequest" in permission_set else 403,
                )
                self.assertEqual(
                    nested.status_code,
                    200 if "view_closingfile" in permission_set else 403,
                )
                may_read = parent.status_code == 200 or nested.status_code == 200
                self.assertEqual(content.status_code, 200 if may_read else 403)
                if may_read:
                    read_content(cast(FileResponse, content))
                denied_write = self.client.patch(
                    self._file_url(attachment), {"file_name": "Blocked"}
                )
                self.assertEqual(denied_write.status_code, 403, denied_write.data)
        self._logger_success(
            "Authorization",
            "The binary route has exactly the existing union of read permissions",
        )

    def test_legacy_pdf_download_head_and_secure_headers(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: PROTECTED PDF")
        original = pdf_upload().read()
        attachment = self._create_legacy(data=original)
        url = f"{self._file_url(attachment)}content/"
        response = self.client.get(url, HTTP_ACCEPT="application/pdf")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response["Content-Disposition"].startswith("inline"))
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("private", response["Cache-Control"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(read_content(cast(FileResponse, response)), original)

        head = self.client.head(url)
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head["Content-Length"], str(len(original)))
        self.assertEqual(read_content(cast(FileResponse, head)), b"")
        self.assertEqual(head["Content-Type"], response["Content-Type"])
        download = self.client.get(f"{url}?download=1", HTTP_ACCEPT="application/pdf")
        self.assertEqual(download.status_code, 200)
        self.assertTrue(download["Content-Disposition"].startswith("attachment"))
        self.assertEqual(read_content(cast(FileResponse, download)), original)
        self._logger_success(
            "Compatibility",
            "A historical path supported authorized inline, attachment and HEAD responses",
        )

    def test_legacy_unknown_content_is_always_a_safe_attachment(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: SAFE LEGACY ATTACHMENTS")
        document = BytesIO()
        with ZipFile(document, "w") as archive:
            entry = ZipInfo("word/document.xml")
            entry.extract_version = 255
            archive.writestr(entry, "<document/>")
        for name, contents in (
            ("misleading.pdf", b"historical content"),
            ("old.html", b"historical content"),
            ("old-note.docx", document.getvalue()),
        ):
            with self.subTest(stored_name=name):
                attachment = self._create_legacy(name, contents)
                ClosingFile.objects.filter(pk=attachment.pk).update(
                    file_name="../old\\report\r\n"
                )
                response = self.client.get(f"{self._file_url(attachment)}content/")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], "application/octet-stream")
                disposition = response["Content-Disposition"]
                self.assertTrue(disposition.startswith("attachment"))
                self.assertNotIn("../", disposition)
                self.assertNotIn("\r", disposition)
                self.assertNotIn("\n", disposition)
                self.assertEqual(
                    read_content(cast(FileResponse, response)),
                    contents,
                )
        self._logger_success(
            "Legacy", "Files were preserved without rendering arbitrary bytes inline"
        )

    def test_legacy_download_filename_matches_detected_pdf_or_jpeg(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: LEGACY DOWNLOAD EXTENSIONS")
        for stored_name, contents, content_type, expected in (
            ("report.doc", pdf_upload().read(), "application/pdf", "report.pdf"),
            (
                "photo.pdf",
                jpeg_upload("photo.jpeg", "image/jpeg").read(),
                "image/jpeg",
                "photo.jpg",
            ),
        ):
            with self.subTest(stored_name=stored_name):
                attachment = self._create_legacy(stored_name, contents)
                storage_path = attachment.file.name
                response = self.client.get(
                    f"{self._file_url(attachment)}content/?download=1"
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], content_type)
                self.assertEqual(
                    response["Content-Disposition"],
                    f'attachment; filename="{expected}"',
                )
                self.assertEqual(read_content(cast(FileResponse, response)), contents)
                attachment.refresh_from_db()
                self.assertEqual(attachment.file.name, storage_path)
                self.assertEqual(Path(attachment.file.path).read_bytes(), contents)
        self._logger_success(
            "Legacy",
            "Download extensions matched the content and stored paths were preserved",
        )

    def test_recognized_legacy_office_document_downloads_as_attachment(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: LEGACY OFFICE DOWNLOAD")
        document = BytesIO()
        with ZipFile(document, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", "<document/>")
        original = document.getvalue()
        attachment = self._create_legacy("old-act.docx", original)
        response = self.client.get(f"{self._file_url(attachment)}content/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        self.assertEqual(
            response["Content-Disposition"], 'attachment; filename="old-act.docx"'
        )
        self.assertEqual(read_content(cast(FileResponse, response)), original)
        self._logger_success(
            "Office", "The historical Office file downloaded byte for byte"
        )

    def test_mismatched_parent_and_missing_storage_return_not_found(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: SCOPED LOOKUP")
        attachment = self._create_legacy()
        wrong_parent = (
            f"{closing_files_url(self.other_repair.pk)}{attachment.pk}/content/"
        )
        response = self.client.get(wrong_parent, HTTP_ACCEPT="application/pdf")
        self.assertEqual(response.status_code, 404, response.data)
        self.assertEqual(response["Content-Type"], "application/json")
        attachment.file.storage.delete(attachment.file.name)
        response = self.client.get(
            f"{self._file_url(attachment)}content/", HTTP_ACCEPT="application/pdf"
        )
        self.assertEqual(response.status_code, 404, response.data)
        self.assertEqual(response["Content-Type"], "application/json")
        self._logger_success(
            "404", "A mismatched parent and missing blob were both rejected"
        )


class TestClosingDocumentOpenAPI(SimpleTestCase, TestLoggerMixin):
    def test_schema_describes_multipart_writes_and_binary_reads(self) -> None:
        self._logger_header("REPAIR CLOSING DOCUMENTS: OPENAPI")
        schema = SchemaGenerator(urlconf="repairs.schema_urls").get_schema(public=True)
        assert schema is not None
        list_path = "/api/repair/requests/{id}/closing_files/"
        detail_path = f"{list_path}{{file_pk}}/"
        collection = schema["paths"][list_path]
        detail = schema["paths"][detail_path]
        for operation in (collection["post"], detail["put"], detail["patch"]):
            self.assertIn("multipart/form-data", operation["requestBody"]["content"])
            self.assertEqual(operation["security"], [{"jwtAuth": []}])
            self.assertTrue(
                {"400", "401", "403", "404", "503"} <= operation["responses"].keys()
            )
        self.assertIn("204", detail["delete"]["responses"])
        content = schema["paths"][f"{detail_path}content/"]["get"]
        self.assertEqual(content["security"], [{"jwtAuth": []}])
        self.assertEqual(
            content["responses"]["200"]["content"]["application/pdf"]["schema"],
            {"type": "string", "format": "binary"},
        )
        for status_code in ("401", "403", "404"):
            self.assertIn(
                "application/json", content["responses"][status_code]["content"]
            )
        self._logger_success(
            "Schema", "Multipart input, binary responses and JSON errors are documented"
        )


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row-level locking")
class TestConcurrentClosingDocumentReplacement(APITransactionTestCase, TestLoggerMixin):
    def test_concurrent_replacements_clean_both_superseded_files(self) -> None:
        self._logger_header(
            "REPAIR CLOSING DOCUMENTS: CONCURRENT POSTGRESQL REPLACEMENT"
        )
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            admin = get_user_model().objects.create_superuser(
                username="closing-concurrent"
            )
            repair = RepairRequest.objects.create()
            attachment = ClosingFile.objects.create(
                repair_request=repair, file=pdf_upload()
            )
            first_saved = Event()
            second_lock_started = Event()
            allow_first_commit = Event()
            second_backend_pid: int | None = None
            original_save = ClosingFile.save
            original_lock = (
                RepairClosingFileRetrieveUpdateDestroyAPIView._locked_attachment
            )

            def remember_lock(
                view: RepairClosingFileRetrieveUpdateDestroyAPIView,
            ) -> ClosingFile:
                nonlocal second_backend_pid
                if view.request.data.get("file_name") == "second":
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_backend_pid()")
                        second_backend_pid = cursor.fetchone()[0]
                    second_lock_started.set()
                return original_lock(view)

            def save_in_order(instance: ClosingFile, *args: Any, **kwargs: Any) -> None:
                original_save(instance, *args, **kwargs)
                if instance.file_name == "first":
                    first_saved.set()
                    if not allow_first_commit.wait(10):
                        raise AssertionError("First replacement did not reach commit")

            def replace(label: str) -> tuple[int, Any]:
                close_old_connections()
                try:
                    api = APIClient()
                    api.force_authenticate(user=admin)
                    response = api.patch(
                        f"{closing_files_url(repair.pk)}{attachment.pk}/",
                        {"file": pdf_upload(), "file_name": label},
                        format="multipart",
                    )
                    return response.status_code, response.data
                finally:
                    connections.close_all()

            with (
                patch.object(ClosingFile, "save", save_in_order),
                patch.object(
                    RepairClosingFileRetrieveUpdateDestroyAPIView,
                    "_locked_attachment",
                    remember_lock,
                ),
                ThreadPoolExecutor(max_workers=2) as workers,
            ):
                first = workers.submit(replace, "first")
                try:
                    self.assertTrue(first_saved.wait(10))
                    second = workers.submit(replace, "second")
                    self.assertTrue(second_lock_started.wait(10))
                    deadline = monotonic() + 5
                    while monotonic() < deadline:
                        with connection.cursor() as cursor:
                            cursor.execute(
                                "SELECT pg_blocking_pids(%s)", [second_backend_pid]
                            )
                            if cursor.fetchone()[0]:
                                break
                        sleep(0.01)
                    else:
                        self.fail("The second replacement did not wait for a row lock")
                finally:
                    allow_first_commit.set()
                first_status, first_data = first.result(timeout=10)
                second_status, second_data = second.result(timeout=10)
                self.assertEqual(first_status, 200, first_data)
                self.assertEqual(second_status, 200, second_data)

            attachment.refresh_from_db()
            self.assertEqual(attachment.file_name, "second")
            root = Path(media)
            self.assertEqual(
                {
                    path.relative_to(root).as_posix()
                    for path in root.rglob("*")
                    if path.is_file()
                },
                {attachment.file.name},
            )
            self._logger_success(
                "Concurrent updates",
                "The final reference and blob agree, with both superseded files removed",
            )
