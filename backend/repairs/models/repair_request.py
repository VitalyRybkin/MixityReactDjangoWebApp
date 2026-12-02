from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone

from repairs.services.repair_request_context import (
    is_maintenance,
    repair_context_errors,
)


class RepairRequest(models.Model):
    """Track equipment repairs and their associated paperwork and specifications."""

    class Status(models.TextChoices):
        OPEN = "open", "Открыта"
        CLOSED = "closed", "Закрыта"

    class Location(models.TextChoices):
        SITE = "site", "На объекте"
        WORKSHOP = "workshop", "В мастерской"

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата обновления")
    request_date = models.DateField(
        default=timezone.localdate, verbose_name="Дата заявки"
    )
    closing_date = models.DateField(
        null=True,
        blank=True,
        verbose_name="Дата выполнения",
    )
    agreement_number = models.PositiveIntegerField(
        unique=True,
        null=True,
        blank=True,
        editable=False,
        verbose_name="Номер соглашения",
    )
    agreement_date = models.DateField(
        null=True,
        blank=True,
        editable=False,
        verbose_name="Дата соглашения",
    )
    agreement_claimant = models.ForeignKey(
        "order.Client",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="repair_agreements",
        verbose_name="Потерпевший",
    )
    repair_company = models.ForeignKey(
        "repairs.RepairCompany",
        on_delete=models.SET_NULL,
        null=True,
        verbose_name="Ремонтная компания",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.OPEN,
        verbose_name="Статус заявки",
    )
    location = models.CharField(
        max_length=10,
        choices=Location.choices,
        default=Location.SITE,
        verbose_name="Место выполнения",
    )
    construction_object = models.ForeignKey(
        "order.ConstructionObject",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        verbose_name="Объект",
    )
    rental_contract = models.ForeignKey(
        "order.RentalContract",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="repair_requests",
        verbose_name="Договор аренды",
    )
    is_after_return = models.BooleanField(
        default=False,
        verbose_name="Ремонт после возврата оборудования",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        verbose_name="Кто создал",
    )
    description = models.TextField(
        null=True,
        blank=True,
        verbose_name="Описание запроса на ремонт",
    )
    inspection_description = models.TextField(
        null=True,
        blank=True,
        verbose_name="Отчет по итогам выезда",
    )
    closing_description = models.TextField(
        null=True,
        blank=True,
        verbose_name="Описание при закрытии",
    )

    def clean(self) -> None:
        """Keep business rules consistent with the write serializer and admin."""
        super().clean()
        previous = (
            type(self)._default_manager.filter(pk=self.pk).first()
            if self.pk is not None
            else None
        )
        construction_object = self.construction_object
        rental_contract = self.rental_contract
        errors = repair_context_errors(
            existing=previous,
            location=self.location,
            is_after_return=self.is_after_return,
            construction_object_id=self.construction_object_id,
            rental_contract_id=self.rental_contract_id,
            construction_customer_id=(
                construction_object.customer_id
                if construction_object is not None
                else None
            ),
            contract_customer_id=(
                rental_contract.customer_id if rental_contract is not None else None
            ),
        )
        if errors:
            raise ValidationError(errors)

    class Meta:
        verbose_name = "Заявка на ремонт"
        verbose_name_plural = "Заявки на ремонт"
        ordering = ["-request_date"]
        indexes = [
            models.Index(
                fields=[
                    "request_date",
                    "construction_object",
                ]
            )
        ]

        permissions = [
            (
                "export_repairrequest",
                "Can export repair request",
            ),
            (
                "print_repairrequest_claim",
                "Can print repair request claim",
            ),
        ]


class RequestFile(models.Model):
    """Store an attachment submitted with a repair request."""

    repair_request = models.ForeignKey(
        RepairRequest,
        on_delete=models.CASCADE,
        related_name="request_files",
        verbose_name="Заявка",
    )
    file_name = models.CharField(
        max_length=255,
        verbose_name="Название файла",
        blank=True,
        help_text="Название файла заявки на ремонт",
    )
    file = models.FileField(
        upload_to="repair_requests/",
        validators=[
            FileExtensionValidator(
                allowed_extensions=[
                    "pdf",
                    "jpeg",
                ]
            )
        ],
        verbose_name="Файл",
        blank=True,
        help_text="Файл заявки на ремонт",
    )

    class Meta:
        verbose_name = "Файл заявки"
        verbose_name_plural = "Файлы заявки"


class ClosingFile(models.Model):
    """Store an attachment documenting the close of a repair request."""

    repair_request = models.ForeignKey(
        RepairRequest,
        on_delete=models.CASCADE,
        related_name="closing_files",
        verbose_name="Заявка",
    )
    file_name = models.CharField(
        max_length=255,
        verbose_name="Название файла",
        blank=True,
        help_text="Название файла заявки на ремонт",
    )
    file = models.FileField(
        upload_to="repair_closing/",
        validators=[
            FileExtensionValidator(allowed_extensions=["pdf", "jpeg", "doc", "docx"])
        ],
        verbose_name="Файл",
        blank=True,
        help_text="Файл при закрытии заявки",
    )

    class Meta:
        verbose_name = "Файл закрытия заявки"
        verbose_name_plural = "Файлы закрытия заявок"


class RepairService(models.Model):
    """Name a service that can be added to a repair specification."""

    name = models.CharField(max_length=255, verbose_name="Название услуги")
    description = models.TextField(blank=True, verbose_name="Описание")
    is_active = models.BooleanField(default=True, verbose_name="Доступна для заказа")
    is_additional = models.BooleanField(
        default=False,
        verbose_name="Для дополнительных услуг",
    )

    class Meta:
        verbose_name = "Услуга"
        verbose_name_plural = "Услуги"

    def __str__(self) -> str:
        return self.name


class RepairPart(models.Model):
    """Name a part that can be added to a repair specification."""

    name = models.CharField(max_length=255, verbose_name="Название з/ч")
    description = models.TextField(blank=True, verbose_name="Описание")
    is_active = models.BooleanField(default=True, verbose_name="Доступна для заказа")

    class Meta:
        verbose_name = "Запчасть"
        verbose_name_plural = "Запчасти"

    def __str__(self) -> str:
        return self.name


class RepairSpecification(models.Model):
    """Associate a repair with a part or service and its quantity."""

    repair_request = models.ForeignKey(
        RepairRequest,
        on_delete=models.CASCADE,
        related_name="specifications",
        verbose_name="Заявка",
    )
    service = models.ForeignKey(
        RepairService,
        on_delete=models.PROTECT,
        related_name="specification_service",
        null=True,
        blank=True,
        verbose_name="Услуга",
    )
    part = models.ForeignKey(
        RepairPart,
        on_delete=models.PROTECT,
        related_name="specification_part",
        null=True,
        blank=True,
        verbose_name="Запчасть",
    )
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name="Количество",
    )
    price_per_item = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, verbose_name="Цена"
    )
    is_rebillable = models.BooleanField(
        default=False, verbose_name="Перевыставить арендатору для возмещения"
    )

    def clean(self) -> None:
        super().clean()
        if not self.is_rebillable or not self.repair_request_id:
            return
        request = self.repair_request
        if is_maintenance(
            location=request.location,
            is_after_return=request.is_after_return,
            construction_object_id=request.construction_object_id,
            rental_contract_id=request.rental_contract_id,
        ):
            raise ValidationError(
                {"is_rebillable": "Регламентный ремонт не перевыставляется заказчику."}
            )

    class Meta:
        verbose_name = "Позиция спецификации"
        verbose_name_plural = "Позиции спецификации"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(service__isnull=False, part__isnull=True)
                    | models.Q(service__isnull=True, part__isnull=False)
                ),
                name="repair_specification_service_or_part",
            )
        ]

    def __str__(self) -> str:
        return f"{self.service}" if self.service else f"{self.part}"
