"""Composable REST filters for carrier transport requests."""

from datetime import date

from django.db.models import Exists, OuterRef, QuerySet
from django.http import QueryDict
from rest_framework.exceptions import ValidationError

from .models import AdditionalServiceItem, AdditionalServiceRequest

DIRECTIONS = set(AdditionalServiceRequest.Direction.values)
REMOVED_FILTERS = (
    "repair_company_id",
    "provider_type",
    "service_type",
    "composition",
    "item_category",
)


def _values(params: QueryDict, name: str, allowed: set[str]) -> list[str]:
    """Support repeated query parameters and comma-separated values."""
    result = []
    for raw in params.getlist(name):
        result.extend(part.strip() for part in raw.split(",") if part.strip())
    invalid = set(result) - allowed
    if invalid:
        raise ValidationError(
            {name: f'Неизвестные значения: {", ".join(sorted(invalid))}.'}
        )
    return result


def filter_additional_services(
    queryset: QuerySet[AdditionalServiceRequest], params: QueryDict
) -> QuerySet[AdditionalServiceRequest]:
    """Apply validated request and specification filters to the queryset."""
    obsolete = {
        name: "Этот фильтр недоступен для транспортных услуг."
        for name in REMOVED_FILTERS
        if any(value.strip() for value in params.getlist(name))
    }
    if obsolete:
        raise ValidationError(obsolete)

    if directions := _values(params, "direction", DIRECTIONS):
        queryset = queryset.filter(direction__in=directions)
    if value := params.get("item_name"):
        if value.strip():
            matching = AdditionalServiceItem.objects.filter(
                request_id=OuterRef("pk"),
                name__icontains=value.strip(),
            )
            queryset = queryset.filter(Exists(matching))
    if value := params.get("customer_id"):
        queryset = queryset.filter(
            construction_object__customer_id=_positive_id(value, "customer_id")
        )
    if value := params.get("object_id"):
        queryset = queryset.filter(
            construction_object_id=_positive_id(value, "object_id")
        )
    if value := params.get("rental_contract_id"):
        queryset = queryset.filter(
            rental_contract_id=_positive_id(value, "rental_contract_id")
        )
    if value := params.get("carrier_id"):
        queryset = queryset.filter(carrier_id=_positive_id(value, "carrier_id"))
    if value := params.get("status"):
        if value not in AdditionalServiceRequest.Status.values:
            raise ValidationError({"status": "Неизвестный статус."})
        queryset = queryset.filter(status=value)
    if value := params.get("date_from"):
        queryset = queryset.filter(service_date__gte=_date(value, "date_from"))
    if value := params.get("date_to"):
        queryset = queryset.filter(service_date__lte=_date(value, "date_to"))
    return queryset


def _positive_id(raw: str, name: str) -> int:
    """Parse a positive record ID from a filter value."""
    try:
        result = int(raw)
    except (TypeError, ValueError):
        raise ValidationError(
            {name: "ID должен быть положительным целым числом."}
        ) from None
    if result < 1:
        raise ValidationError({name: "ID должен быть положительным целым числом."})
    return result


def _date(raw: str, name: str) -> date:
    """Parse an ISO service date from a filter value."""
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError({name: "Используйте формат YYYY-MM-DD."}) from None
