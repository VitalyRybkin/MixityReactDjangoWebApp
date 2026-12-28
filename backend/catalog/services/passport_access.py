from typing import Any

from django.db.models import QuerySet
from rest_framework.exceptions import PermissionDenied

from catalog.models import QualityPassport
from order.models import Order, OrderItem


def readable_passports(
    queryset: QuerySet[QualityPassport], user: Any
) -> QuerySet[QualityPassport]:
    """Apply the same visibility rules to a passport and its print assets."""
    if user.has_perm("catalog.view_qualitypassport"):
        return queryset

    if user.has_perm("order.export_order"):
        exported_passports = OrderItem.objects.filter(
            order__status=Order.Status.CREATED,
        ).values("quality_passport_id")
        return queryset.filter(pk__in=exported_passports)

    raise PermissionDenied()
