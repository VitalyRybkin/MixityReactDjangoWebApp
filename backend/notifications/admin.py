from collections.abc import Sequence

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.db.models import QuerySet
from django.http import HttpRequest

from common.admin import BaseAdmin
from notifications.models import Notification

admin.site.unregister(User)


@admin.register(User)
class NotificationUserAdmin(UserAdmin):
    def get_deleted_objects(
        self, objs: Sequence[User] | QuerySet[User], request: HttpRequest
    ) -> tuple[list[str], dict[str, int], set[str], list[str]]:
        deleted, counts, missing, protected = super().get_deleted_objects(objs, request)
        # Django also checks the child admin for each cascade. Only the user
        # deletion workflow may remove the recipient's read-only notifications.
        if self.has_delete_permission(request):
            missing.discard(str(Notification._meta.verbose_name))
        return deleted, counts, missing, protected


@admin.register(Notification)
class NotificationAdmin(BaseAdmin):
    list_display = (
        "id",
        "recipient",
        "actor",
        "event_type",
        "title",
        "created_at",
        "read_at",
    )
    list_select_related = ("recipient", "actor")
    list_filter = (
        "event_type",
        "entity_type",
        "created_at",
        ("read_at", admin.EmptyFieldListFilter),
    )
    search_fields = (
        "recipient__username",
        "actor__username",
        "entity_id",
        "title",
        "message",
    )
    actions = None

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: Notification | None = None
    ) -> bool:
        return False

    def has_delete_permission(
        self, request: HttpRequest, obj: Notification | None = None
    ) -> bool:
        return False
