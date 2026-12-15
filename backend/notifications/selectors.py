from django.conf import settings
from django.contrib.auth import get_permission_codename, get_user_model
from django.contrib.auth.models import Group, Permission, User
from django.db.models import Model, Q, QuerySet

from notifications.models import Notification


def notifications_for(
    recipient: User, *, is_read: bool | None = None
) -> QuerySet[Notification]:
    queryset = Notification.objects.filter(recipient=recipient)
    if is_read is not None:
        queryset = queryset.filter(read_at__isnull=not is_read)
    return queryset


def request_recipients(model: type[Model], *, actor: User | None) -> QuerySet[User]:
    """Use direct and eligible group grants of the request detail view permission."""
    opts = model._meta
    permission = Permission.objects.filter(
        content_type__app_label=opts.app_label,
        codename=get_permission_codename("view", opts),
    )
    groups = Group.objects.exclude(name__in=settings.NOTIFICATION_EXCLUDED_GROUPS)
    eligible_groups = groups.filter(permissions__in=permission)
    viewers = (
        get_user_model()
        .objects.filter(is_active=True)
        .filter(
            Q(is_superuser=True)
            | Q(user_permissions__in=permission)
            | Q(groups__in=eligible_groups)
        )
    )
    if actor is not None:
        viewers = viewers.exclude(pk=actor.pk)
    return viewers.only("pk").distinct()
