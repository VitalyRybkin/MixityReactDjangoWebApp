from datetime import date

from django.db.models import OuterRef, QuerySet, Subquery

from catalog.models import ProductSpecification


def web_specifications(as_of: date) -> QuerySet[ProductSpecification]:
    """Keep each web group contiguous even when groups share an order."""
    latest = (
        ProductSpecification.objects.filter(
            product_id=OuterRef("product_id"),
            name_id=OuterRef("name_id"),
            effective_from__lte=as_of,
        )
        .order_by("-effective_from", "-pk")
        .values("pk")[:1]
    )
    return (
        ProductSpecification.objects.filter(name__to_web=True, pk=Subquery(latest))
        .select_related("name", "name__group", "unit")
        .order_by("name__group__order", "name__group_id", "name__order", "pk")
    )
