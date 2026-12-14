"""Storage and authenticated HTTP responses for private Order and Repair files."""

import logging
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from django.apps import apps
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import File
from django.core.files.storage import Storage
from django.db import DEFAULT_DB_ALIAS, models, transaction
from django.db.models.fields.files import FieldFile
from django.http import FileResponse
from django_cleanup.signals import cleanup_pre_delete
from PIL import Image
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from core.validators.files import MAX_INCOMING_FILE_SIZE, pdf_page_count

logger = logging.getLogger(__name__)

_DOCUMENT_FIELDS = (("order.order", "upd_pdf"), ("repairs.closingfile", "file"))
_PRIVATE_PREFIXES = ("docs/upd/", "repair_closing/")
_BINARY = "application/octet-stream"
_PDF = "application/pdf"
_JPEG = "image/jpeg"
_DOC = "application/msword"
_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PRIVATE_DOCUMENT_MEDIA_TYPES = (_PDF, _JPEG, _DOC, _DOCX, _BINARY)


def document_filename(extension: str) -> str:
    """Generate an independent filename using a caller-validated extension."""
    return f"{uuid4().hex}{extension}"


def _is_referenced(storage: Storage, name: str, using: str) -> bool:
    return any(
        model._base_manager.using(using).filter(**{field.attname: name}).exists()
        for model in apps.get_models()
        for field in model._meta.local_concrete_fields
        if isinstance(field, models.FileField) and field.storage is storage
    )


def _can_remove_document(storage: Storage, name: str, using: str) -> bool:
    try:
        return not _is_referenced(storage, name, using)
    except Exception:
        # A connection or indeterminate commit error must not cause file loss.
        logger.exception("Could not verify private document references for %s", name)
        return False


def _keep_referenced_document(
    sender: type[models.Model],
    *,
    instance: models.Model,
    field_name: str,
    file: FieldFile,
    **kwargs: Any,
) -> None:
    if not file.name:
        return
    if (
        sender._meta.label_lower,
        field_name,
    ) not in _DOCUMENT_FIELDS and not file.name.startswith(_PRIVATE_PREFIXES):
        return
    if not _can_remove_document(
        file.storage, file.name, instance._state.db or DEFAULT_DB_ALIAS
    ):
        # django-cleanup sends a copy of the old FieldFile. An empty name
        # makes its subsequent delete(save=False) a no-op.
        file.name = None


def connect_private_document_cleanup() -> None:
    cleanup_pre_delete.connect(
        _keep_referenced_document,
        dispatch_uid="mixity_keep_referenced_private_document",
    )


@contextmanager
def private_document_write(
    *, using: str = DEFAULT_DB_ALIAS
) -> Iterator[Callable[[models.Model, str], None]]:
    """Own the commit boundary and compensate a failed save of a new blob."""
    tracked: list[tuple[models.Model, str, str | None]] = []

    def track(instance: models.Model, field_name: str) -> None:
        file: FieldFile = getattr(instance, field_name)
        tracked.append((instance, field_name, file.name))

    try:
        with transaction.atomic(using=using, durable=True):
            yield track
    except Exception:
        for instance, field_name, original in tracked:
            file: FieldFile = getattr(instance, field_name)
            if (
                not file.name
                or file.name == original
                or not getattr(file, "_committed", False)
            ):
                continue
            if _can_remove_document(file.storage, file.name, using):
                try:
                    file.storage.delete(file.name)
                except Exception:
                    logger.exception(
                        "Could not remove failed private upload %s", file.name
                    )
        raise


def _document_type(file: File, suffix: str) -> str:
    try:
        signature = file.read(8)
        file.seek(0)
        if signature.startswith(b"%PDF-") and file.size <= MAX_INCOMING_FILE_SIZE:
            pdf_page_count(file)
            return _PDF
        if signature.startswith(b"\xff\xd8") and file.size <= MAX_INCOMING_FILE_SIZE:
            with Image.open(file) as image:
                if image.format == "JPEG":
                    image.verify()
                    return _JPEG
        if suffix == ".doc" and signature == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
            return _DOC
        if (
            suffix == ".docx"
            and signature.startswith(b"PK\x03\x04")
            and file.size <= MAX_INCOMING_FILE_SIZE
        ):
            with ZipFile(file) as package:
                # Inspect package names without extracting legacy content.
                if {"[Content_Types].xml", "word/document.xml"} <= set(
                    package.namelist()
                ):
                    return _DOCX
    except (
        serializers.ValidationError,
        OSError,
        Image.DecompressionBombError,
        BadZipFile,
        NotImplementedError,
    ):
        pass  # Preserve older, unrecognized bytes as a download only.
    finally:
        file.seek(0)
    return _BINARY


def _download_filename(name: str, filename: str | None, content_type: str) -> str:
    stored = PurePosixPath(name)
    label = PurePosixPath((filename or stored.name).replace("\\", "/")).name
    label = "".join(char for char in label if char.isprintable()).strip(" .")
    label = re.sub(r'[<>:"|?*]', "_", label)
    stored_suffix = (
        stored.suffix if re.fullmatch(r"\.[a-zA-Z0-9]{1,16}", stored.suffix) else ""
    )
    suffix = stored_suffix
    replaced_suffixes = {stored_suffix.lower()}
    if content_type in {_PDF, _JPEG}:
        replaced_suffixes.update({".pdf", ".jpg", ".jpeg"})
        if content_type == _PDF:
            suffix = ".pdf"
        elif stored_suffix.lower() not in {".jpg", ".jpeg"}:
            suffix = ".jpg"
    label_suffix = PurePosixPath(label).suffix
    if label_suffix and label_suffix.lower() in replaced_suffixes:
        label = label[: -len(label_suffix)]
    return (label[:200].rstrip(" .") or "document") + suffix


def private_document_response(
    field: FieldFile,
    *,
    filename: str | None = None,
    download: bool = False,
    preview_jpeg: bool = True,
) -> FileResponse:
    name = field.name
    if not name:
        raise NotFound("Файл не найден.")
    try:
        file = field.storage.open(name, "rb")
    except (FileNotFoundError, SuspiciousFileOperation) as exc:
        raise NotFound("Файл не найден.") from exc
    try:
        content_type = _document_type(file, PurePosixPath(name).suffix.lower())
        inline = content_type == _PDF or (preview_jpeg and content_type == _JPEG)
        response = FileResponse(
            file,
            content_type=content_type,
            as_attachment=download or not inline,
            filename=_download_filename(name, filename, content_type),
        )
    except Exception:
        file.close()
        raise
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


class PrivateDocumentRenderer(BaseRenderer):
    media_type = "*/*"
    format = "binary"
    charset = None
    render_style = "binary"

    def render(
        self,
        data: bytes,
        accepted_media_type: str | None = None,
        renderer_context: Mapping[str, Any] | None = None,
    ) -> bytes:
        return data


class PrivateDocumentAPIViewMixin(APIView):
    """Permit binary Accept headers while returning ordinary JSON errors."""

    renderer_classes = [JSONRenderer, PrivateDocumentRenderer]

    def handle_exception(self, exc: Exception) -> Response:
        self.request.accepted_renderer = JSONRenderer()
        self.request.accepted_media_type = "application/json"
        response = super().handle_exception(exc)
        response["Cache-Control"] = "private, no-store"
        return response
