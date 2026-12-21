from typing import cast

from django.contrib.auth.models import User
from django.db.models import QuerySet
from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from core.openapi.errors import ERROR_400, ERROR_401, ERROR_404
from notifications.models import Notification
from notifications.selectors import notifications_for
from notifications.serializers import (
    MarkAllReadSerializer,
    NotificationFilterSerializer,
    NotificationSerializer,
    UnreadCountSerializer,
)
from notifications.services.notification_service import (
    mark_all_as_read,
    mark_notification_as_read,
)

TAGS = ["Notifications"]


class NotificationPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


@extend_schema(
    tags=TAGS,
    summary="List your notifications, newest first",
    parameters=[NotificationFilterSerializer],
    responses={
        200: NotificationSerializer(many=True),
        400: ERROR_400,
        401: ERROR_401,
        404: ERROR_404,
    },
)
class NotificationListAPIView(ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = NotificationSerializer
    pagination_class = NotificationPagination

    def get_queryset(self) -> QuerySet[Notification]:
        if getattr(self, "swagger_fake_view", False):
            return Notification.objects.none()
        filters = NotificationFilterSerializer(data=self.request.query_params.dict())
        filters.is_valid(raise_exception=True)
        return notifications_for(
            cast(User, self.request.user), **filters.validated_data
        )


class UnreadCountAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=TAGS,
        summary="Count your unread notifications",
        responses={200: UnreadCountSerializer, 401: ERROR_401},
    )
    def get(self, request: Request) -> Response:
        return Response(
            {
                "unread_count": notifications_for(
                    cast(User, request.user), is_read=False
                ).count()
            }
        )


class NotificationReadAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=TAGS,
        summary="Mark your notification as read, preserving its first read time",
        request=None,
        responses={200: NotificationSerializer, 401: ERROR_401, 404: ERROR_404},
    )
    def post(self, request: Request, pk: int) -> Response:
        try:
            notification = mark_notification_as_read(
                recipient=cast(User, request.user), notification_id=pk
            )
        except Notification.DoesNotExist as exc:
            raise Http404 from exc
        return Response(NotificationSerializer(notification).data)


class NotificationReadAllAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=TAGS,
        summary="Mark all your unread notifications as read and return the number changed",
        request=None,
        responses={200: MarkAllReadSerializer, 401: ERROR_401},
    )
    def post(self, request: Request) -> Response:
        return Response(
            {"updated_count": mark_all_as_read(recipient=cast(User, request.user))}
        )
