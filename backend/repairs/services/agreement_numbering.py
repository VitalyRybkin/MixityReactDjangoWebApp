from django.db import DEFAULT_DB_ALIAS, connections

from repairs.models.repair_request import RepairRequest


def reserve_agreement_number(
    repair_request_id: int, *, using: str = DEFAULT_DB_ALIAS
) -> tuple[RepairRequest, int]:
    """Lock the repair and return its existing or reserved agreement number.

    The caller owns the surrounding transaction and persists the three agreement
    fields together after preparing the document.
    """
    connection = connections[using]
    if connection.vendor != "postgresql":
        raise RuntimeError("Repair agreement numbering requires PostgreSQL.")
    if not connection.in_atomic_block:
        raise RuntimeError("Repair agreement numbering requires an atomic transaction.")

    repair = (
        RepairRequest.objects.using(using).select_for_update().get(pk=repair_request_id)
    )
    if repair.agreement_number is not None:
        return repair, repair.agreement_number

    with connection.cursor() as cursor:
        cursor.execute("SELECT nextval('repairs_agreement_number_seq')")
        (number,) = cursor.fetchone()
    return repair, number
