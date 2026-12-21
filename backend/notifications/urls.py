from django.urls import path

from notifications import views
from notifications.routes import NotificationRoutes

app_name = "notifications"

urlpatterns = [
    path(route.path, view.as_view(), name=route.name)
    for route, view in (
        (NotificationRoutes.LIST, views.NotificationListAPIView),
        (NotificationRoutes.UNREAD_COUNT, views.UnreadCountAPIView),
        (NotificationRoutes.READ, views.NotificationReadAPIView),
        (NotificationRoutes.READ_ALL, views.NotificationReadAllAPIView),
    )
]
