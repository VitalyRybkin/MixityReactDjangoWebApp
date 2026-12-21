"""Opt-in real Redis tests. Never use a configured development database or Redis."""

import asyncio
import os
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from time import monotonic, sleep
from unittest import skipUnless
from uuid import uuid4

from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels_redis.core import RedisChannelLayer
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import override_settings
from redis import Redis
from redis.exceptions import ConnectionError
from rest_framework.test import APITransactionTestCase
from rest_framework_simplejwt.tokens import AccessToken

from core.tests.utils import TestLoggerMixin
from notifications.models import Notification
from notifications.services import events
from notifications.services.notification_service import create_notification
from notifications.tests.test_notifications import BASE, CONTENT
from notifications.tests.test_websocket import ORIGIN, login
from order.models import Order
from order.tests.factories import ClientFactory, CustomerFactory


@skipUnless(
    os.getenv("MIXITY_TEST_REDIS") == "1",
    "Set MIXITY_TEST_REDIS=1 for private redis-server tests",
)
@override_settings(NOTIFICATIONS_WS_ORIGINS=[ORIGIN])
class RedisTests(TestLoggerMixin, APITransactionTestCase):
    def setUp(self) -> None:
        self._logger_header(self._testMethodName)
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        socket_path = Path(root.name) / "r.sock"
        self.url = f"unix://{socket_path}"
        self.prefix = "test." + uuid4().hex
        self.server = subprocess.Popen(
            [
                "redis-server",
                "--port",
                "0",
                "--unixsocket",
                str(socket_path),
                "--unixsocketperm",
                "700",
                "--dir",
                root.name,
                "--save",
                "",
                "--appendonly",
                "no",
            ],
            stdout=subprocess.DEVNULL,
        )
        self.addCleanup(self.stop_server)
        self.redis = Redis.from_url(
            self.url, socket_connect_timeout=0.5, socket_timeout=1
        )
        self.addCleanup(self.redis.close)
        deadline = monotonic() + 5
        while True:
            try:
                if self.redis.ping():
                    break
            except ConnectionError:
                if self.server.poll() is not None or monotonic() >= deadline:
                    raise
                sleep(0.01)
        config = deepcopy(settings.REDIS_CHANNEL_LAYER)
        config["CONFIG"]["hosts"][0]["address"] = self.url
        config["CONFIG"]["prefix"] = self.prefix
        self.enterContext(override_settings(CHANNEL_LAYERS={"default": config}))
        self.assertIsInstance(get_channel_layer(), RedisChannelLayer)
        self.user = get_user_model().objects.create_superuser(username="viewer")
        self.token = str(AccessToken.for_user(self.user))

    def stop_server(self) -> None:
        if self.server.poll() is None:
            self.server.terminate()
            self.server.wait(timeout=5)

    async def test_idle_tabs_cross_process(self) -> None:
        first, second = await login(self.token), await login(self.token)
        try:
            # Exceed two blocking Redis reads and the ten-second socket timeout.
            self.assertTrue(await first.receive_nothing(timeout=11, interval=0.1))
            self.assertTrue(second.output_queue.empty())
            row = await database_sync_to_async(create_notification)(
                recipient=self.user, **CONTENT
            )
            assert row is not None
            for client in (first, second):
                message = await client.receive_json_from(timeout=3)
                self.assertEqual(message["notification_id"], row.pk)
                self.assertEqual(message["type"], "notification.created")
            # A fresh Python process has no shared in-memory layer or event loop.
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-c",
                """
import django, sys
django.setup()
from django.conf import settings
from django.test import override_settings
from notifications.services import events
with override_settings(CHANNEL_LAYERS={"default":settings.REDIS_CHANNEL_LAYER}):
    events.after_commit([events.read(int(sys.argv[1]), int(sys.argv[2]))])
""",
                str(self.user.pk),
                str(row.pk),
                env={
                    **os.environ,
                    "DJANGO_SETTINGS_MODULE": "backend.settings",
                    "PYTEST_RUNNING": "1",
                    "NOTIFICATIONS_REDIS_URL": self.url,
                    "NOTIFICATIONS_REDIS_PREFIX": self.prefix,
                },
            )
            self.assertEqual(await asyncio.wait_for(process.wait(), 10), 0)
            for client in (first, second):
                self.assertEqual(
                    await client.receive_json_from(timeout=3),
                    {"type": "notification.read", "notification_id": row.pk},
                )
        finally:
            await first.disconnect(timeout=3)
            await second.disconnect(timeout=3)
            await get_channel_layer().close_pools()
        self.assertFalse(
            await asyncio.to_thread(
                self.redis.exists,
                f"{self.prefix}:group:{events.personal_group(self.user.pk)}",
            )
        )
        self._logger_success(
            "Redis", "Two idle tabs received local and separate-process events"
        )

    def test_stalled_redis(self) -> None:
        self.redis.execute_command("CLIENT", "PAUSE", 4000, "ALL")
        start = monotonic()
        with self.assertLogs(events.logger, level="WARNING") as logs:
            create_notification(recipient=self.user, **CONTENT)
        self.assertLess(monotonic() - start, 2.5)
        self.assertIn("TimeoutError", logs.output[0])
        self.assertEqual(Notification.objects.count(), 1)
        self._logger_success("Timeout", "Stalled Redis did not block persistence")

    def test_offline_business_and_rest(self) -> None:
        self.stop_server()
        actor = get_user_model().objects.create_superuser(username="author")
        self.client.force_authenticate(actor)
        start = monotonic()
        with self.assertLogs(events.logger, level="WARNING") as logs:
            response = self.client.post(
                "/api/orders/",
                {
                    "status": "draft",
                    "client": ClientFactory.create().pk,
                    "customer": CustomerFactory.create().pk,
                },
                format="json",
            )
            self.assertEqual(response.status_code, 201, response.data)
            order = Order.objects.get(pk=response.data["id"])
            row = Notification.objects.get(recipient=self.user, entity_id=str(order.pk))
            self.client.force_authenticate(self.user)
            self.assertEqual(self.client.get(BASE).json()["count"], 1)
            self.assertEqual(self.client.post(f"{BASE}{row.pk}/read/").status_code, 200)
            Notification.objects.create(recipient=self.user, **CONTENT)
            self.assertEqual(
                self.client.post(BASE + "read-all/").json(), {"updated_count": 1}
            )
        self.assertEqual(len(logs.output), 3)
        self.assertLess(monotonic() - start, 5)
        self.assertFalse(Notification.objects.filter(read_at__isnull=True).exists())
        self._logger_success(
            "Redis offline", "HTTP writes and history remained available"
        )
