from decimal import Decimal

from django.core.exceptions import ValidationError


def normalize_service_quantity(quantity: Decimal) -> Decimal:
    """Drop trailing fractional zeroes without rounding a service quantity."""
    sign, digits, exponent = quantity.as_tuple()
    if not isinstance(exponent, int) or exponent >= -2:
        return quantity

    extra_places = -2 - exponent
    if any(digits[-extra_places:]):
        return quantity
    return Decimal((sign, digits[:-extra_places], -2))


def validate_service_quantity(quantity: Decimal) -> None:
    if not quantity.is_finite():
        raise ValidationError("Введите корректное число.")
    if quantity < 0:
        raise ValidationError("Количество услуги не может быть отрицательным.")
    if quantity > Decimal("99999999.99"):
        raise ValidationError("Количество услуги не может превышать 99999999,99.")
    exponent = normalize_service_quantity(quantity).as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise ValidationError("Укажите количество услуги с шагом 0,01.")
