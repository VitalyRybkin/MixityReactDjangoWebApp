"""Exact quantity validation for transport service items."""

from decimal import Decimal

from django.core.exceptions import ValidationError


def normalize_transport_quantity(value: Decimal) -> Decimal:
    """Strip insignificant fractional zeroes without rounding."""
    sign, digits, exponent = value.as_tuple()
    if not isinstance(exponent, int) or exponent >= -1:
        return value

    extra_places = -1 - exponent
    if any(digits[-extra_places:]):
        return value
    return Decimal((sign, digits[:-extra_places], -1))


def validate_transport_quantity(value: Decimal) -> None:
    if not value.is_finite() or value < 0:
        raise ValidationError("Укажите неотрицательное количество.")
    exponent = normalize_transport_quantity(value).as_tuple().exponent
    if isinstance(exponent, int) and exponent < -1:
        raise ValidationError("Укажите количество с шагом 0,1.")
