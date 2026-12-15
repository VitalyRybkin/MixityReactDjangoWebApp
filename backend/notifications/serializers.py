from rest_framework import serializers

from notifications.models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    is_read = serializers.BooleanField(read_only=True)

    class Meta:
        model = Notification
        fields = (
            "id",
            "actor",
            "event_type",
            "entity_type",
            "entity_id",
            "title",
            "message",
            "created_at",
            "read_at",
            "is_read",
        )
        read_only_fields = fields


class NotificationFilterSerializer(serializers.Serializer):
    is_read = serializers.BooleanField(required=False)


class UnreadCountSerializer(serializers.Serializer):
    unread_count = serializers.IntegerField(min_value=0)


class MarkAllReadSerializer(serializers.Serializer):
    updated_count = serializers.IntegerField(min_value=0)
