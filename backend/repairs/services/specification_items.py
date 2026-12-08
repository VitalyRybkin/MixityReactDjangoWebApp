from django.db import transaction

from repairs.models.repair_request import (
    RepairRequest,
    RepairSpecification,
)


@transaction.atomic
def sync_specification_items(
    repair_request: RepairRequest,
    specifications_data: list[dict],
) -> None:
    """
    Syncs the specification items for a repair request.

    :param repair_request: The repair request to sync.
    :param specifications_data: The specification data to sync.
    :return: None
    """
    specifications = RepairSpecification._default_manager.filter(
        repair_request=repair_request,
    )
    existing = {item.pk: item for item in specifications.select_for_update()}
    retained_ids = set()
    new_items = []
    for data in specifications_data:
        attrs = data.copy()
        item_id = attrs.pop("id", None)
        if item_id is None:
            item = RepairSpecification(repair_request=repair_request, **attrs)
            item.validate_service_quantity()
            item.normalize_rebill_amount()
            new_items.append(item)
            continue

        item = existing[item_id]
        for field, value in attrs.items():
            setattr(item, field, value)
        item.save(update_fields=attrs)
        retained_ids.add(item_id)

    specifications.exclude(pk__in=retained_ids).delete()
    RepairSpecification._default_manager.bulk_create(new_items)
