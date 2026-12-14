from pathlib import Path

from django.core.files.uploadedfile import UploadedFile
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.reverse import reverse

from core.validators.files import (
    compress_jpeg,
    compress_pdf,
    prepare_jpeg_upload,
    prepare_pdf_upload,
    scan_uploaded_file,
    validate_file_size,
    validate_pdf,
)
from repairs.models.repair_request import (
    CLOSING_FILE_EXTENSIONS,
    ClosingFile,
    RepairRequest,
    RequestFile,
)
from repairs.routes import RepairFilesRoutes


def process_repair_file(
    file: UploadedFile | None,
) -> UploadedFile | None:
    """Check the upload size, scan for malware, and process PDFs and JPEGs by extension."""
    if file is None:
        return None

    validate_file_size(file)
    scan_uploaded_file(file)

    file_name = file.name

    if not file_name:
        raise serializers.ValidationError("Не удалось определить имя файла.")

    suffix = Path(file_name).suffix.lower()

    if suffix == ".pdf":
        validate_pdf(file, pdf_only=True)
        return compress_pdf(file)

    if suffix in {".jpg", ".jpeg"}:
        return compress_jpeg(file)

    return file


class RepairRequestFileReadSerializer(serializers.ModelSerializer):
    """Expose the metadata and URL for a repair request attachment."""

    file = serializers.FileField(
        required=False,
        allow_null=True,
    )

    class Meta:
        model = RequestFile
        fields = [
            "id",
            "file_name",
            "file",
        ]


class RepairRequestFileWriteSerializer(RepairRequestFileReadSerializer):
    """Validate uploads attached to the initial repair request."""

    @classmethod
    def validate_file(
        cls,
        file: UploadedFile | None,
    ) -> UploadedFile | None:
        return process_repair_file(file)


class RepairClosingFileReadSerializer(serializers.ModelSerializer):
    """Expose metadata and the protected content URL for a closing attachment."""

    file = serializers.SerializerMethodField()

    @extend_schema_field(serializers.URLField(allow_null=True))
    def get_file(self, instance: ClosingFile) -> str | None:
        if not instance.file:
            return None
        return reverse(
            f"repairs:{RepairFilesRoutes.CLOSING_FILE_CONTENT.name}",
            kwargs={"pk": instance.repair_request_id, "file_pk": instance.pk},
            request=self.context.get("request"),
        )

    class Meta:
        model = ClosingFile
        fields = [
            "id",
            "file_name",
            "file",
        ]


class RepairClosingFileWriteSerializer(serializers.ModelSerializer):
    """Validate uploads attached to the closing paperwork."""

    file = serializers.FileField(
        required=False,
        allow_null=True,
        write_only=True,
        help_text="Файл PDF (.pdf) или JPEG (.jpg, .jpeg). Исходный файл до 10 МБ.",
    )

    class Meta(RepairClosingFileReadSerializer.Meta):
        pass

    @classmethod
    def validate_file(
        cls,
        file: UploadedFile | None,
    ) -> UploadedFile | None:
        if file is None:
            return None

        extension = Path(file.name or "").suffix.lower()
        if extension == ".pdf":
            return prepare_pdf_upload(file)
        if extension[1:] in CLOSING_FILE_EXTENSIONS:
            return prepare_jpeg_upload(file)
        raise serializers.ValidationError(
            "Для закрытия заявки загрузите файл PDF или JPEG."
        )


class RepairFilesSerializer(serializers.ModelSerializer):
    """List request and closing attachments by type for a repair."""

    closing_files = RepairClosingFileReadSerializer(
        many=True,
        read_only=True,
    )
    request_files = RepairRequestFileReadSerializer(
        many=True,
        read_only=True,
    )

    class Meta:
        model = RepairRequest
        fields = [
            "request_files",
            "closing_files",
        ]
