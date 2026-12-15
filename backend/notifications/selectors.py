from django.contrib.auth.models import User
from django.db.models import QuerySet

from notifications.models import Notification


def notifications_for(
    recipient: User, *, is_read: bool | None = None
) -> QuerySet[Notification]:
    queryset = Notification.objects.filter(recipient=recipient)
    if is_read is not None:
        queryset = queryset.filter(read_at__isnull=not is_read)
    return queryset
