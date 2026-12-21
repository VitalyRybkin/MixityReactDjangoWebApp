"""Exercise the ASGI entry point with real SimpleJWT credentials."""

import asyncio
import json
import threading
from datetime import timedelta
from typing import Any
from unittest.mock import patch

from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.testing import HttpCommunicator, WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase, override_settings
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken, SlidingToken

from backend.asgi import application
from core.tests.utils import TestLoggerMixin
from notifications import consumers
from notifications.services import events
from notifications.services.notification_service import (
    create_notification,
    mark_all_as_read,
    mark_notification_as_read,
)
from notifications.tests.test_notifications import CONTENT

ORIGIN = "https://mixity.test"
PATH = "/ws/notifications/"


def socket() -> WebsocketCommunicator:
    return WebsocketCommunicator(
        application, PATH, headers=[(b"origin", ORIGIN.encode())]
    )


async def login(token: str) -> WebsocketCommunicator:
    client = socket()
    assert (await client.connect())[0]
    await client.send_json_to({"type": "authenticate", "token": token})
    assert await client.receive_json_from() == {"type": "authenticated"}
    return client


@override_settings(NOTIFICATIONS_WS_ORIGINS=[ORIGIN])
class SocketTests(TestLoggerMixin, TransactionTestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(username="viewer")
        self.actor = get_user_model().objects.create_user(username="actor")
        self.other = get_user_model().objects.create_user(username="other")
        self.token = str(AccessToken.for_user(self.user))
        self.layer = get_channel_layer()
        self._logger_header(self._testMethodName)

    async def assert_closed(
        self, client: WebsocketCommunicator, code: int, timeout: float = 1
    ) -> None:
        self.assertEqual(
            await client.receive_output(timeout),
            {"type": "websocket.close", "code": code},
        )
        await client.wait()

    async def test_http(self) -> None:
        response = await HttpCommunicator(
            application, "GET", "/api/health/", headers=[(b"host", b"testserver")]
        ).get_response()
        self.assertEqual(response["status"], 200)
        self._logger_success("HTTP", "Django health endpoint available through ASGI")

    async def test_origin_and_query_rejected(self) -> None:
        header = (b"origin", ORIGIN.encode())
        for headers, path in [
            ([], PATH),
            ([header, header], PATH),
            ([(b"origin", b"null")], PATH),
            ([(b"origin", b"https://mixity.test.evil.test")], PATH),
            ([(b"origin", b"https://mixity.test:444")], PATH),
            ([(b"origin", b"http://mixity.test")], PATH),
            ([(b"origin", b"https://mixity.test/path")], PATH),
            ([(b"origin", b"\xff")], PATH),
            ([header], PATH + "?token=forbidden"),
        ]:
            client = WebsocketCommunicator(application, path, headers=headers)
            self.assertEqual(await client.connect(), (False, 4403))
            await client.wait()
        self._logger_success("Origin", "Only one exact allowed browser origin accepted")

    async def test_timeout_without_message(self) -> None:
        with patch("notifications.consumers.AUTH_TIMEOUT", 0.05):
            client = socket()
            await client.connect()
            await self.assert_closed(client, 4408)
        self.assertFalse(self.layer.groups)
        self._logger_success("4408", "Unauthenticated connection timed out")

    async def test_deadline_and_disconnect_during_authentication(self) -> None:
        for disconnect in (True, False):
            started = asyncio.Event()
            cancelled = asyncio.Event()

            async def stall(raw: bytes) -> None:
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

            with (
                patch("notifications.consumers.authenticate", stall),
                patch("notifications.consumers.AUTH_TIMEOUT", 0.2),
            ):
                client = socket()
                await client.connect()
                await client.send_json_to({"type": "authenticate", "token": self.token})
                await asyncio.wait_for(started.wait(), 1)
                if disconnect:
                    await client.disconnect()
                else:
                    await self.assert_closed(client, 4408)
                self.assertTrue(cancelled.is_set())
                self.assertFalse(self.layer.groups)
        self._logger_success(
            "Authentication", "Pending work cancelled before subscription"
        )

    async def test_configured_password_revocation(self) -> None:
        with patch.object(api_settings, "CHECK_REVOKE_TOKEN", True):
            client = await login(str(AccessToken.for_user(self.user)))
            self.user.set_unusable_password()
            await self.user.asave()
            await events._send((events.read(self.user.pk, 1),))
            await self.assert_closed(client, 4401)
        self._logger_success("4401", "Password revocation honored when enabled")

    async def test_reject_invalid_credentials(self) -> None:
        expired = AccessToken.for_user(self.user)
        expired.set_exp(lifetime=timedelta(seconds=-1))
        header, payload, signature = self.token.split(".")
        forged = (
            f"{header}.{payload}."
            + ("A" if signature[0] != "A" else "B")
            + signature[1:]
        )
        refresh = await database_sync_to_async(RefreshToken.for_user)(self.user)
        sliding = await database_sync_to_async(SlidingToken.for_user)(self.user)
        inactive = str(AccessToken.for_user(self.other))
        self.other.is_active = False
        await self.other.asave()
        deleted = str(AccessToken.for_user(self.actor))
        await self.actor.adelete()
        for value in (
            "invalid",
            forged,
            str(expired),
            str(refresh),
            str(sliding),
            inactive,
            deleted,
        ):
            client = socket()
            await client.connect()
            await client.send_json_to({"type": "authenticate", "token": value})
            await self.assert_closed(client, 4401)
        self.assertFalse(self.layer.groups)
        self._logger_success(
            "4401", "Invalid credentials and ineligible accounts rejected"
        )

    async def test_bad_messages(self) -> None:
        for text, code in [
            ("no json", 4400),
            ('{"type":"authenticate","token":"x","token":"y"}', 4400),
            ("[]", 4400),
            ("{}", 4400),
            ('{"type":"subscribe","token":"x"}', 4400),
            ('{"type":"authenticate","token":"x","recipient_id":1}', 4400),
            ("a" * 8193, 4409),
            ("я" * 4097, 4409),
        ]:
            client = socket()
            await client.connect()
            await client.send_to(text_data=text)
            await self.assert_closed(client, code)
        client = socket()
        await client.connect()
        await client.send_to(bytes_data=b"binary")
        await self.assert_closed(client, 4400)
        for data in (
            {"type": "authenticate", "token": self.token},
            {"type": "notification.read"},
        ):
            client = await login(self.token)
            await client.send_json_to(data)
            await self.assert_closed(client, 4400)
        self.assertFalse(self.layer.groups)
        self._logger_success(
            "Protocol", "Malformed, oversized and repeated messages rejected"
        )

    async def test_token_expiration(self) -> None:
        token = AccessToken.for_user(self.user)
        token.set_exp(lifetime=timedelta(seconds=2))
        client = await login(str(token))
        await self.assert_closed(client, 4401, 3)
        self.assertFalse(self.layer.groups)
        self._logger_success("4401", "Expired connection removed")

    async def test_deactivation_before_delivery(self) -> None:
        client = await login(self.token)
        self.user.is_active = False
        await self.user.asave()
        await events._send((events.read(self.user.pk, 1),))
        await self.assert_closed(client, 4401)
        self._logger_success("4401", "Delivery revalidated user eligibility")

    async def test_disconnected_send_stops_without_retry(self) -> None:
        for failure in ("accept", "ack", "event", "close"):
            with (
                self.subTest(failure=failure),
                self.assertNoLogs("notifications.consumers", level="WARNING"),
            ):
                incoming: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
                incoming.put_nowait({"type": "websocket.connect"})
                incoming.put_nowait(
                    {
                        "type": "websocket.receive",
                        "text": (
                            "{}"
                            if failure == "close"
                            else json.dumps(
                                {"type": "authenticate", "token": self.token}
                            )
                        ),
                    }
                )
                attempts = []
                pending = asyncio.Event()
                cancelled = asyncio.Event()

                async def receive() -> dict[str, Any]:
                    if incoming.empty():
                        pending.set()
                        try:
                            return await incoming.get()
                        finally:
                            cancelled.set()
                    return await incoming.get()

                async def send(message: dict[str, Any]) -> None:
                    kind = message["type"].split(".")[-1]
                    if kind == "send":
                        kind = (
                            "ack"
                            if json.loads(message["text"])["type"] == "authenticated"
                            else "event"
                        )
                    attempts.append(kind)
                    if kind == failure:
                        raise BrokenPipeError()
                    if kind == "ack":
                        await events._send((events.read(self.user.pk, 1),))

                await asyncio.wait_for(application(socket().scope, receive, send), 2)
                self.assertEqual(attempts[-1], failure)
                self.assertEqual(attempts.count(failure), 1)
                if failure in ("ack", "event"):
                    self.assertTrue(pending.is_set())
                    self.assertTrue(cancelled.is_set())
                self.assertFalse(self.layer.groups)
        self._logger_success(
            "Disconnect", "Failed sends stopped cleanly and released subscriptions"
        )

    async def test_timeout_during_synchronous_user_query(self) -> None:
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        resolve = consumers.resolve_user

        def blocked_query(
            execute: Any, sql: str, params: Any, many: bool, context: Any
        ) -> Any:
            started.set()
            if not release.wait(5):
                raise AssertionError("Database worker was never released")
            return execute(sql, params, many, context)

        def lookup(token: AccessToken) -> int:
            # Keep the real database_sync_to_async adapter and SimpleJWT lookup.
            with connection.execute_wrapper(blocked_query):
                user_id = resolve(token)
            finished.set()
            return user_id

        with (
            patch.object(consumers, "resolve_user", lookup),
            patch.object(consumers, "AUTH_TIMEOUT", 0.5),
        ):
            client = socket()
            await client.connect()
            try:
                await client.send_json_to({"type": "authenticate", "token": self.token})
                self.assertTrue(await asyncio.to_thread(started.wait, 1))
                await self.assert_closed(client, 4408, timeout=2)
                self.assertFalse(finished.is_set())
            finally:
                release.set()
            self.assertTrue(await asyncio.to_thread(finished.wait, 2))
            self.assertTrue(client.output_queue.empty())
            self.assertFalse(self.layer.groups)
        self._logger_success("4408", "Socket closed before synchronous lookup returned")

    async def test_disconnect_during_subscription(self) -> None:
        joined = asyncio.Event()
        add = self.layer.group_add

        async def hold(group: str, channel: str) -> None:
            await add(group, channel)
            joined.set()
            await asyncio.Event().wait()

        with patch.object(self.layer, "group_add", hold):
            client = socket()
            await client.connect()
            await client.send_json_to({"type": "authenticate", "token": self.token})
            await asyncio.wait_for(joined.wait(), 1)
            await client.disconnect()
        self.assertTrue(client.output_queue.empty())
        self.assertFalse(self.layer.groups)
        self._logger_success(
            "Disconnect", "No early acknowledgment or stale subscription"
        )

    async def test_join_failure(self) -> None:
        with (
            patch.object(self.layer, "group_add", side_effect=ConnectionError),
            self.assertLogs("notifications.consumers"),
        ):
            client = socket()
            await client.connect()
            await client.send_json_to({"type": "authenticate", "token": self.token})
            await self.assert_closed(client, 4511)
        self._logger_success(
            "4511", "Failed subscription did not acknowledge authentication"
        )

    async def test_receive_timeout_after_authentication(self) -> None:
        with patch.object(self.layer, "receive", side_effect=TimeoutError):
            client = await login(self.token)
            await self.assert_closed(client, 4511)
        self.assertFalse(self.layer.groups)

    async def test_tabs_isolation_and_read_events(self) -> None:
        first, second = await login(self.token), await login(self.token)
        actor = await login(str(AccessToken.for_user(self.actor)))
        other = await login(str(AccessToken.for_user(self.other)))
        pending = socket()
        await pending.connect()
        self.assertEqual(len(self.layer.groups[events.personal_group(self.user.pk)]), 2)
        create = database_sync_to_async(create_notification)
        item = await create(recipient=self.user, actor=self.actor, **CONTENT)
        assert item is not None
        expected = {
            "type": "notification.created",
            "notification_id": item.pk,
            "event_type": "order_created",
            "entity_type": "order",
            "entity_id": "42",
        }
        for client in (first, second):
            self.assertEqual(await client.receive_json_from(), expected)
        read = database_sync_to_async(mark_notification_as_read)
        await read(recipient=self.user, notification_id=item.pk)
        await read(recipient=self.user, notification_id=item.pk)
        await create(recipient=self.user, actor=self.actor, **CONTENT)
        for _ in range(2):
            await database_sync_to_async(mark_all_as_read)(recipient=self.user)
        for client in (first, second):
            self.assertEqual(
                await client.receive_json_from(),
                {"type": "notification.read", "notification_id": item.pk},
            )
            self.assertEqual(
                (await client.receive_json_from())["type"], "notification.created"
            )
            self.assertEqual(
                await client.receive_json_from(), {"type": "notifications.read_all"}
            )
        for client in (first, second, actor, other, pending):
            self.assertTrue(await client.receive_nothing(timeout=0.03))
            await client.disconnect()
        self.assertFalse(self.layer.groups)
        self._logger_success(
            "Personal events",
            "Two tabs received changes exactly once and other users received none",
        )
