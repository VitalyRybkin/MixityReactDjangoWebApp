"""HTTP and personal notification WebSockets for ASGI servers."""

import os

from channels.routing import ProtocolTypeRouter, URLRouter
from django.core.asgi import get_asgi_application
from django.urls import path

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.settings")

django_application = get_asgi_application()

# The consumer imports SimpleJWT and models, which require the app registry.
from notifications.consumers import notifications_socket  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": django_application,
        "websocket": URLRouter(
            [path("ws/notifications/", notifications_socket)]  # type: ignore[arg-type]
        ),
    }
)
