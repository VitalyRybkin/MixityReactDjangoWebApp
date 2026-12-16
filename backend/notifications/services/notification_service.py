from collections.abc import Iterable
from typing import TypedDict, Unpack

from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.utils import timezone

from notifications.models import Notification
from notifications.selectors import notifications_for
from notifications.services import events


class NotificationContent(TypedDict):
    event_type: Notification.EventType
    entity_type: str
    entity_id: str
    title: str
    message: str


def create_notifications(
    *,
    recipients: Iterable[User],
    actor: User | None = None,
    **content: Unpack[NotificationContent],
) -> list[Notification]:
    ids = {user.pk for user in recipients if user.pk is not None}
    if actor is not None:
        ids.discard(actor.pk)
    active_ids = (
        get_user_model()
        .objects.filter(pk__in=ids, is_active=True)
        .values_list("pk", flat=True)
    )
    created = Notification.objects.bulk_create(
        [Notification(recipient_id=pk, actor=actor, **content) for pk in active_ids]
    )
    events.after_commit(events.created(item) for item in created)
    return created


def create_notification(
    *,
    recipient: User,
    actor: User | None = None,
    **content: Unpack[NotificationContent],
) -> Notification | None:
    created = create_notifications(recipients=[recipient], actor=actor, **content)
    return created[0] if created else None


def mark_notification_as_read(*, recipient: User, notification_id: int) -> Notification:
    target = notifications_for(recipient).filter(pk=notification_id)
    # A conditional update also preserves the first timestamp under concurrent reads.
    if target.filter(read_at__isnull=True).update(read_at=timezone.now()):
        events.after_commit([events.read(recipient.pk, notification_id)])
    return target.get()


def mark_all_as_read(*, recipient: User) -> int:
    updated = notifications_for(recipient, is_read=False).update(read_at=timezone.now())
    if updated:
        events.after_commit([events.read_all(recipient.pk)])
    return updated
