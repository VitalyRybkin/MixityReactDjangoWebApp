from collections.abc import Iterable
from contextlib import nullcontext
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import cast

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models, router, transaction
from django.db.models.base import ModelBase
from django.utils import timezone

from common.services.private_documents import document_filename
from repairs.services.repair_request_context import (
    is_maintenance,
    repair_context_errors,
)
from repairs.services.specification_quantity import (
    normalize_service_quantity,
    validate_service_quantity,
)

ZERO_REBILL_AMOUNT = Decimal("0.00")
CLOSING_FILE_EXTENSIONS = ("pdf", "jpg", "jpeg")


def closing_file_upload_to(instance: "ClosingFile", filename: str) -> str:
    extension = Path(filename).suffix.lower()
    if extension[1:] not in CLOSING_FILE_EXTENSIONS:
        raise ValidationError("Для закрытия заявки загрузите файл PDF или JPEG.")
    return f"repair_closing/{document_filename(extension)}"


class RepairRequest(models.Model):
    """Track equipment repairs and their associated paperwork and specifications."""

    class Status(models.TextChoices):
        OPEN = "open", "Открыта"
        CLOSED = "closed", "Закрыта"

    class Location(models.TextChoices):
        SITE = "site", "На объекте"
        WORKSHOP = "workshop", "В мастерской"

    class LogisticsType(models.TextChoices):
        DELIVERY = "delivery", "Доставка"
        PICKUP = "pickup", "Вывоз"
        REPLACEMENT = "replacement", "Замена"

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
    request_number = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        verbose_name="Номер заказ-наряда",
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
    logistics_type = models.CharField(
        max_length=16,
        choices=LogisticsType.choices,
        null=True,
        blank=True,
        default=None,
        verbose_name="Логистическая операция",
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

    @property
    def has_agreement_metadata(self) -> bool:
        return (
            self.agreement_number is not None
            or self.agreement_date is not None
            or self.agreement_claimant_id is not None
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
        repair_company = (
            self.repair_company if self.logistics_type is not None else None
        )
        errors = repair_context_errors(
            existing=previous,
            location=self.location,
            logistics_type=self.logistics_type,
            is_after_return=self.is_after_return,
            has_active_repair_company=bool(repair_company and repair_company.is_active),
            has_agreement_metadata=(
                self.has_agreement_metadata
                or (previous is not None and previous.has_agreement_metadata)
            ),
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
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(logistics_type__isnull=True)
                    | models.Q(
                        location="site",
                        logistics_type__in=("delivery", "pickup", "replacement"),
                    )
                ),
                name="repair_request_logistics_at_site",
            ),
        ]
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
        upload_to=closing_file_upload_to,
        validators=[FileExtensionValidator(allowed_extensions=CLOSING_FILE_EXTENSIONS)],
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
    rebill_amount = models.DecimalField(
        max_digits=19,
        decimal_places=2,
        default=ZERO_REBILL_AMOUNT,
        validators=[MinValueValidator(ZERO_REBILL_AMOUNT)],
        verbose_name="К перевыставлению, ₽",
        help_text=(
            "Неотрицательная сумма за всю позицию. "
            "Обязательна для перевыставляемой позиции, иначе равна нулю."
        ),
    )

    def clean_fields(self, exclude: Iterable[str] | None = None) -> None:
        exclude = set(exclude or ())
        if self.service_id is not None and "quantity" not in exclude:
            try:
                quantity = Decimal(str(self.quantity))
            except InvalidOperation:
                pass  # The model field reports invalid input.
            else:
                self.quantity = normalize_service_quantity(quantity)
        super().clean_fields(exclude=exclude)
        if "rebill_amount" not in exclude and not self.is_rebillable:
            self.rebill_amount = ZERO_REBILL_AMOUNT

    def normalize_rebill_amount(self, *, is_rebillable: bool | None = None) -> None:
        field = cast(models.DecimalField, self._meta.get_field("rebill_amount"))
        try:
            amount = field.clean(self.rebill_amount, self)
        except ValidationError as error:
            raise ValidationError({"rebill_amount": error.messages}) from error
        if is_rebillable is None:
            is_rebillable = self.is_rebillable
        self.rebill_amount = amount if is_rebillable else ZERO_REBILL_AMOUNT

    @classmethod
    def _clean_service_quantity(cls, value: Decimal | float | int | str) -> Decimal:
        try:
            quantity = normalize_service_quantity(Decimal(str(value)))
        except InvalidOperation as error:
            raise ValidationError({"quantity": "Введите корректное число."}) from error
        try:
            validate_service_quantity(quantity)
            field = cast(models.DecimalField, cls._meta.get_field("quantity"))
            field.run_validators(quantity)
        except ValidationError as error:
            raise ValidationError({"quantity": error.messages}) from error
        return quantity

    def validate_service_quantity(self) -> None:
        if self.service_id is not None and self.quantity is not None:
            self.quantity = self._clean_service_quantity(self.quantity)

    def clean(self) -> None:
        super().clean()
        self.validate_service_quantity()
        if not self.is_rebillable or not self.repair_request_id:
            return
        request = self.repair_request
        if is_maintenance(
            location=request.location,
            logistics_type=request.logistics_type,
            is_after_return=request.is_after_return,
            construction_object_id=request.construction_object_id,
            rental_contract_id=request.rental_contract_id,
        ):
            raise ValidationError(
                {"is_rebillable": "Регламентный ремонт не перевыставляется заказчику."}
            )

    def save(
        self,
        force_insert: bool | tuple[ModelBase, ...] = False,
        force_update: bool = False,
        using: str | None = None,
        update_fields: Iterable[str] | None = None,
    ) -> None:
        using = using or router.db_for_write(type(self), instance=self)
        if update_fields is not None:
            update_fields = frozenset(update_fields)
        elif not force_insert and using == self._state.db:
            deferred = self.get_deferred_fields()
            if deferred:
                # Match Django's implicit update_fields for instances loaded with only().
                update_fields = (
                    frozenset(
                        field.attname
                        for field in self._meta.concrete_fields
                        if not field.primary_key and field.attname not in deferred
                    )
                    or None
                )
        writes_service = update_fields is None or not update_fields.isdisjoint(
            {"service", "service_id"}
        )
        writes_quantity = update_fields is None or "quantity" in update_fields
        partial_quantity_write = (
            writes_service != writes_quantity and not self._state.adding
        )
        writes_rebill_flag = update_fields is None or "is_rebillable" in update_fields
        writes_rebill_amount = update_fields is None or "rebill_amount" in update_fields
        partial_rebill_write = (
            writes_rebill_flag != writes_rebill_amount and not self._state.adding
        )
        needs_lock = partial_quantity_write or partial_rebill_write
        with transaction.atomic(using=using) if needs_lock else nullcontext():
            if writes_service or writes_quantity:
                self._validate_quantity_for_save(writes_service, writes_quantity, using)
            is_rebillable = None
            if partial_rebill_write and update_fields is not None:
                stored = (
                    type(self)
                    ._default_manager.using(using)
                    .select_for_update()
                    .values("is_rebillable", "rebill_amount")
                    .get(pk=self.pk)
                )
                if writes_rebill_flag:
                    self.rebill_amount = stored["rebill_amount"]
                    update_fields |= {"rebill_amount"}
                else:
                    is_rebillable = stored["is_rebillable"]
            if writes_rebill_flag or writes_rebill_amount:
                self.normalize_rebill_amount(is_rebillable=is_rebillable)
            super().save(
                force_insert=force_insert,
                force_update=force_update,
                using=using,
                update_fields=update_fields,
            )

    def _validate_quantity_for_save(
        self, writes_service: bool, writes_quantity: bool, using: str | None
    ) -> None:
        stored = (
            type(self)
            ._default_manager.using(using)
            .filter(pk=self.pk)
            .values_list("service_id", "quantity")
        )
        service_id = self.service_id if writes_service else None
        quantity = self.quantity if writes_quantity else None
        previous = None
        if writes_service != writes_quantity and not self._state.adding:
            previous = stored.select_for_update().first()
            if previous is not None:
                previous_service_id, previous_quantity = previous
                service_id = service_id if writes_service else previous_service_id
                quantity = quantity if writes_quantity else previous_quantity

        if service_id is not None and quantity is not None:
            try:
                normalized = self._clean_service_quantity(quantity)
            except ValidationError:
                # Keep historical quantities when the effective item values are unchanged.
                if self._state.adding or (previous or stored.first()) != (
                    service_id,
                    quantity,
                ):
                    raise
            else:
                if writes_quantity:
                    self.quantity = normalized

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
            ),
            models.CheckConstraint(
                # PostgreSQL treats numeric NaN as greater than any finite amount.
                condition=models.Q(
                    rebill_amount__gte=0,
                    rebill_amount__lte=Decimal("99999999999999999.99"),
                ),
                name="repair_specification_nonnegative_rebill",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.service}" if self.service else f"{self.part}"
