from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import FileResponse, Http404
from django.test import RequestFactory, SimpleTestCase, TestCase
from PIL import Image
from pypdf import PdfWriter
from rest_framework.exceptions import ValidationError

from backend.urls import serve_public_media
from common.services.private_documents import private_document_write
from core.tests.utils import TestLoggerMixin
from core.validators.files import (
    MAX_STORED_FILE_SIZE,
    prepare_jpeg_upload,
    prepare_pdf_upload,
)
from order.tests.factories import OrderFactory
from repairs.models.repair_request import ClosingFile, RepairRequest, RequestFile


def _pdf(
    pages: int = 1, filename: str = "document.pdf", attachment_size: int = 0
) -> SimpleUploadedFile:
    output = BytesIO()
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=100, height=100)
    if attachment_size:
        writer.add_attachment("fixture.bin", b"0" * attachment_size)
    writer.write(output)
    return SimpleUploadedFile(filename, output.getvalue(), content_type="text/plain")


class TestPrivateDocumentValidation(SimpleTestCase, TestLoggerMixin):
    @patch("core.validators.files.scan_uploaded_file")
    def test_validate_by_content_and_extension(self, scan: object) -> None:
        self._logger_header("PRIVATE DOCUMENTS: CHECK CONTENT AND EXTENSION")
        prepare_pdf_upload(_pdf(filename="report.PDF"))
        with self.assertRaises(ValidationError):
            prepare_pdf_upload(_pdf(filename="report.txt"))
        with self.assertRaises(ValidationError):
            prepare_pdf_upload(
                SimpleUploadedFile("report.pdf", b"not PDF", "application/pdf")
            )
        with self.assertRaises(ValidationError):
            prepare_pdf_upload(SimpleUploadedFile("report.pdf", b""))

        with BytesIO() as output:
            Image.new("RGB", (10, 10)).save(output, format="JPEG")
            jpeg = SimpleUploadedFile("photo.jpg", output.getvalue(), "application/pdf")
            prepare_jpeg_upload(jpeg)
        with self.assertRaises(ValidationError):
            prepare_jpeg_upload(
                SimpleUploadedFile("photo.jpg", b"not JPEG", "image/jpeg")
            )
        self._logger_success(
            "Validation", "Content determined the type and the extension was enforced"
        )

    @patch("core.validators.files.scan_uploaded_file")
    def test_reject_invalid_or_incomplete_compressed_pdf(self, scan: object) -> None:
        self._logger_header("PRIVATE DOCUMENTS: CHECK COMPRESSED PDF")
        outputs = (SimpleUploadedFile("document.pdf", b"%PDF-1.4"), _pdf(pages=1))
        for output in outputs:

            def write_ghostscript_output(command: list[str], **kwargs: object) -> None:
                destination = next(
                    arg.split("=", 1)[1]
                    for arg in command
                    if arg.startswith("-sOutputFile=")
                )
                Path(destination).write_bytes(output.read())

            with self.subTest(output_size=output.size):
                with patch(
                    "core.validators.files.subprocess.run",
                    side_effect=write_ghostscript_output,
                ) as ghostscript:
                    with self.assertRaises(ValidationError):
                        prepare_pdf_upload(
                            _pdf(pages=2, attachment_size=MAX_STORED_FILE_SIZE)
                        )
                    ghostscript.assert_called_once()
        self._logger_success("Compression", "Rejected malformed output and page loss")


class TestPrivateDocumentStorage(TestCase, TestLoggerMixin):
    def test_debug_media_guard_keeps_private_paths_out_of_public_media(self) -> None:
        self._logger_header("PRIVATE DOCUMENTS: DEVELOPMENT MEDIA ROUTING")
        paths = ("docs/upd/report.pdf", "repair_closing/legacy.pdf", "maps/map.png")
        request = RequestFactory().get("/")
        with TemporaryDirectory() as root:
            for path in paths:
                file = Path(root) / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(b"fixture")
            for private_path in (*paths[:2], "maps/../repair_closing/legacy.pdf"):
                with self.subTest(path=private_path), self.assertRaises(Http404):
                    serve_public_media(request, private_path, root)
            response = serve_public_media(request, paths[2], root)
            self.assertEqual(response.status_code, 200)
            assert (
                isinstance(response, FileResponse)
                and response.file_to_stream is not None
            )
            response.file_to_stream.close()
        self._logger_success(
            "Media", "Private paths denied and the public map remained accessible"
        )

    def test_shared_legacy_key_is_removed_only_after_last_reference(self) -> None:
        self._logger_header("PRIVATE DOCUMENTS: PRESERVE SHARED FILES")
        with TemporaryDirectory() as root, self.settings(MEDIA_ROOT=root):
            name = "repair_closing/legacy.pdf"
            original = Path(root) / name
            original.parent.mkdir()
            original.write_bytes(b"fixture")
            repair = RepairRequest.objects.create()
            closing = ClosingFile.objects.create(repair_request=repair, file=name)
            initial = RequestFile.objects.create(repair_request=repair, file=name)
            order = OrderFactory.create(upd_pdf=name)

            with self.captureOnCommitCallbacks(execute=True):
                closing.delete()
            self.assertTrue(original.exists())
            with self.captureOnCommitCallbacks(execute=True):
                order.upd_pdf = None
                order.save(update_fields=["upd_pdf"])
            self.assertTrue(original.exists())
            with self.captureOnCommitCallbacks(execute=True):
                initial.delete()
            self.assertFalse(original.exists())
        self._logger_success(
            "Cleanup", "Deleted the file only after removing its last reference"
        )

    def test_abort_removes_new_blob_and_preserves_original(self) -> None:
        self._logger_header("PRIVATE DOCUMENTS: COMPENSATE FAILED SAVE")
        with TemporaryDirectory() as root, self.settings(MEDIA_ROOT=root):
            repair = RepairRequest.objects.create()
            closing = ClosingFile.objects.create(repair_request=repair, file=_pdf())
            old_path = Path(closing.file.path)
            with self.assertRaises(RuntimeError):
                with private_document_write() as track:
                    track(closing, "file")
                    closing.file = _pdf()
                    closing.save(update_fields=["file"])
                    self.assertTrue(Path(closing.file.path).exists())
                    raise RuntimeError("Simulated failure before database commit")

            closing.refresh_from_db()
            self.assertEqual(Path(closing.file.path), old_path)
            self.assertEqual(list(old_path.parent.iterdir()), [old_path])
        self._logger_success(
            "Rollback", "Preserved the previous file and removed the new blob"
        )
