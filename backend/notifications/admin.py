from django.contrib import admin
from django.http import HttpRequest

from common.admin import BaseAdmin
from notifications.models import Notification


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
