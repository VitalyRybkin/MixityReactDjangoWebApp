import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Literal, overload

from django.db import transaction
from django.shortcuts import get_object_or_404
from PIL import Image
from rest_framework.exceptions import ValidationError

from order.models import Client, ConstructionObject, Customer, RentalContract
from repairs.models.repair_request import RepairRequest
from repairs.services.agreement_numbering import reserve_agreement_number
from repairs.services.repair_agreement_pdf import render_agreement_pdf
from repairs.services.repair_request_context import repair_context_errors

KOPECK = Decimal("0.01")
COMPANY_SEAL_PATH = Path(__file__).resolve().parents[1] / "seals" / "mishenkin.png"


def _company_seal(signer_name: str) -> bytes:
    if not re.search(r"\bМишенькин\b", signer_name, re.IGNORECASE):
        raise ValidationError(
            {"with_seal": "Печать доступна только для подписанта Мишенькина."}
        )
    try:
        seal = COMPANY_SEAL_PATH.read_bytes()
        with Image.open(BytesIO(seal), formats=["PNG"]) as image:
            image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValidationError(
            {"with_seal": "Файл печати mishenkin.png отсутствует или повреждён."}
        ) from exc
    return seal


@dataclass(frozen=True)
class AgreementLine:
    category: Literal["service", "part"]
    name: str
    description: str
    quantity: Decimal
    unit_price: Decimal | None
    amount: Decimal


@dataclass(frozen=True)
class AgreementData:
    date: date
    claimant: Client
    customer: Customer
    contract: RentalContract | None
    construction_object: ConstructionObject | None
    lines: list[AgreementLine]
    total: Decimal


def _agreement_lines(repair: RepairRequest) -> list[AgreementLine]:
    lines = []
    items = (
        repair.specifications.filter(is_rebillable=True, rebill_amount__gt=0)
        .select_related("part", "service")
        .order_by("pk")
    )
    for item in items:
        source = item.service or item.part
        quantity = item.quantity
        amount = item.rebill_amount
        if (
            source is None
            or not source.name.strip()
            or not quantity.is_finite()
            or quantity < 0
            or (quantity == 0 and item.service_id is None)
            or not amount.is_finite()
        ):
            raise ValidationError(
                {
                    "specifications": (
                        f"Проверьте наименование, количество и сумму возмещения позиции №{item.pk}."
                    )
                }
            )
        lines.append(
            AgreementLine(
                category="service" if item.service_id is not None else "part",
                name=source.name,
                description=source.description,
                quantity=quantity,
                unit_price=_reimbursement_unit_price(quantity, amount),
                amount=amount,
            )
        )
    return lines


def _reimbursement_unit_price(quantity: Decimal, amount: Decimal) -> Decimal | None:
    """Derive a unit price in whole kopecks only when the line amount divides exactly."""
    if quantity == 0:
        return None
    unit_kopecks, remainder = divmod(amount, quantity * KOPECK)
    return None if remainder else unit_kopecks * KOPECK


def _agreement_data(
    repair: RepairRequest, agreement_date: date, claimant_id: int
) -> AgreementData:
    construction = repair.construction_object
    contract = repair.rental_contract
    construction_customer_id = construction.customer_id if construction else None
    contract_customer_id = contract.customer_id if contract else None
    errors = repair_context_errors(
        existing=repair,
        location=repair.location,
        logistics_type=repair.logistics_type,
        is_after_return=repair.is_after_return,
        has_active_repair_company=bool(
            repair.repair_company and repair.repair_company.is_active
        ),
        construction_object_id=repair.construction_object_id,
        rental_contract_id=repair.rental_contract_id,
        construction_customer_id=construction_customer_id,
        contract_customer_id=contract_customer_id,
    )
    if errors:
        raise ValidationError(errors)
    if construction is not None:
        customer = construction.customer
    elif contract is not None:
        customer = contract.customer
    else:
        raise ValidationError(
            {"customer": "Не удалось определить ответственного заказчика."}
        )

    claimant = Client.objects.filter(pk=claimant_id).first()
    if claimant is None or (
        not claimant.is_active
        and (
            repair.agreement_number is None
            or repair.agreement_claimant_id != claimant_id
        )
    ):
        raise ValidationError({"agreement_claimant": "Выберите действующего клиента."})
    for field, role, party in (
        ("agreement_claimant", "потерпевшего", claimant),
        ("customer", "ответственного лица", customer),
    ):
        if not (party.organization or "").strip() or not party.signer_name.strip():
            raise ValidationError(
                {field: f"Укажите полное наименование и ФИО подписанта {role}."}
            )
    if not claimant.bank_account.strip():
        raise ValidationError(
            {"agreement_claimant": "Укажите расчётный счёт выбранного потерпевшего."}
        )
    if contract is not None and not contract.contract_number.strip():
        raise ValidationError({"rental_contract": "Укажите номер договора аренды."})

    lines = _agreement_lines(repair)
    total = sum((line.amount for line in lines), Decimal("0.00"))
    if total <= 0:
        raise ValidationError(
            {"specifications": "Сумма возмещения должна быть больше нуля."}
        )
    return AgreementData(
        agreement_date, claimant, customer, contract, construction, lines, total
    )


@overload
def generate_repair_agreement(
    repair_id: int,
    *,
    agreement_date: date,
    claimant_id: int,
    with_seal: bool = False,
    include_customer_name: Literal[True],
    include_object_name: Literal[True],
) -> tuple[int, bytes, str, str | None]: ...


@overload
def generate_repair_agreement(
    repair_id: int,
    *,
    agreement_date: date,
    claimant_id: int,
    with_seal: bool = False,
    include_customer_name: Literal[True],
    include_object_name: Literal[False] = False,
) -> tuple[int, bytes, str]: ...


@overload
def generate_repair_agreement(
    repair_id: int,
    *,
    agreement_date: date,
    claimant_id: int,
    with_seal: bool = False,
    include_customer_name: Literal[False] = False,
    include_object_name: Literal[False] = False,
) -> tuple[int, bytes]: ...


@transaction.atomic(durable=True)
def generate_repair_agreement(
    repair_id: int,
    *,
    agreement_date: date,
    claimant_id: int,
    with_seal: bool = False,
    include_customer_name: bool = False,
    include_object_name: bool = False,
) -> tuple[int, bytes] | tuple[int, bytes, str] | tuple[int, bytes, str, str | None]:
    # The row lock also serializes ordinary repair updates that replace specifications.
    repair = get_object_or_404(RepairRequest.objects.select_for_update(), pk=repair_id)
    data = _agreement_data(repair, agreement_date, claimant_id)
    seal = _company_seal(data.claimant.signer_name) if with_seal else None
    locked_repair, number = reserve_agreement_number(repair.pk)
    document = render_agreement_pdf(data, number, seal=seal)
    locked_repair.agreement_number = number
    locked_repair.agreement_date = agreement_date
    locked_repair.agreement_claimant = data.claimant
    locked_repair.save(
        update_fields=["agreement_number", "agreement_date", "agreement_claimant"]
    )
    if include_customer_name:
        if include_object_name:
            object_name = (
                data.construction_object.name
                if data.construction_object is not None
                else None
            )
            return number, document, data.customer.name, object_name
        return number, document, data.customer.name
    return number, document
