"""Record request creation inside the calling write serializer's transaction."""

from additional_services.models import AdditionalServiceRequest
from notifications.models import Notification
from notifications.selectors import request_recipients
from notifications.services.notification_service import create_notifications
from order.models import Order
from repairs.models import RepairRequest


def notify_request_created(
    instance: Order | RepairRequest | AdditionalServiceRequest,
) -> None:
    if isinstance(instance, Order):
        actor = instance.user
        event_type = Notification.EventType.ORDER_CREATED
        entity_type = "order"
        title = "Новая заявка на поставку"
    elif isinstance(instance, RepairRequest):
        actor = instance.created_by
        event_type = Notification.EventType.REPAIR_CREATED
        entity_type = "repair"
        title = "Новая заявка на ремонт"
    elif isinstance(instance, AdditionalServiceRequest):
        actor = instance.created_by
        event_type = Notification.EventType.ADDITIONAL_SERVICE_CREATED
        entity_type = "additional_service"
        title = "Новая заявка на дополнительную услугу"
    else:
        raise TypeError(f"Unsupported notification entity: {type(instance).__name__}")

    create_notifications(
        recipients=request_recipients(type(instance), actor=actor),
        actor=actor,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=str(instance.pk),
        title=title,
        message=f"Создана заявка №{instance.pk}.",
    )
