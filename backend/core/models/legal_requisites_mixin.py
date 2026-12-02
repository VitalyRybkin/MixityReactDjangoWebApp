from django.core.validators import RegexValidator
from django.db import models

LEGAL_REQUISITES_FIELDS = (
    "inn",
    "kpp",
    "ogrn",
    "bank_name",
    "bank_bik",
    "bank_account",
    "correspondent_account",
    "signer_name",
    "signer_position",
    "signer_authority",
    "legal_address",
)


class LegalRequisitesMixin(models.Model):
    legal_address = models.CharField(
        "Юридический адрес",
        max_length=255,
        blank=True,
    )
    inn = models.CharField(
        "ИНН",
        max_length=12,
        blank=True,
        validators=[
            RegexValidator(
                r"\A[0-9]{10}(?:[0-9]{2})?\Z", "ИНН должен содержать 10 или 12 цифр."
            )
        ],
    )
    kpp = models.CharField(
        "КПП",
        max_length=9,
        blank=True,
        validators=[
            RegexValidator(
                r"\A[0-9]{4}[0-9A-Z]{2}[0-9]{3}\Z",
                "Введите 4 цифры, 2 цифры или заглавные латинские буквы и ещё 3 цифры.",
            )
        ],
    )
    ogrn = models.CharField(
        "ОГРН",
        max_length=15,
        blank=True,
        validators=[
            RegexValidator(
                r"\A[0-9]{13}(?:[0-9]{2})?\Z",
                "Введите 13 цифр для ОГРН или 15 для ОГРНИП.",
            )
        ],
    )
    bank_name = models.CharField("Наименование банка", max_length=255, blank=True)
    bank_bik = models.CharField(
        "БИК",
        max_length=9,
        blank=True,
        validators=[RegexValidator(r"\A[0-9]{9}\Z", "БИК должен содержать 9 цифр.")],
    )
    bank_account = models.CharField(
        "Расчётный счёт",
        max_length=20,
        blank=True,
        validators=[
            RegexValidator(r"\A[0-9]{20}\Z", "Расчётный счёт должен содержать 20 цифр.")
        ],
    )
    correspondent_account = models.CharField(
        "Корреспондентский счёт",
        max_length=20,
        blank=True,
        validators=[
            RegexValidator(
                r"\A[0-9]{20}\Z", "Корреспондентский счёт должен содержать 20 цифр."
            )
        ],
    )
    signer_name = models.CharField("ФИО подписанта", max_length=255, blank=True)
    signer_position = models.CharField("Должность", max_length=255, blank=True)
    signer_authority = models.CharField(
        "Основание полномочий", max_length=255, blank=True
    )

    class Meta:
        abstract = True
