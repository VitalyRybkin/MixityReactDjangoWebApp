"""Read-only ASGI consumer. Redis receive starts only after JWT authentication."""

import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any
from urllib.parse import urlsplit

from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import AccessToken

from notifications.services.events import DISPATCH_TYPE, personal_group

logger = logging.getLogger(__name__)
AUTH_TIMEOUT = 5.0
MAX_AUTH_BYTES = 8192
# Autobahn reserves 1009 and 1011 for the transport. Use private application
# codes for the corresponding consumer failures.
AUTH_TOO_LARGE = 4409
SOCKET_UNAVAILABLE = 4511
Message = dict[str, Any]
Receive = Callable[[], Coroutine[Any, Any, Message]]
Send = Callable[[Message], Awaitable[None]]


class CloseSocket(Exception):
    def __init__(self, code: int):
        self.code = code


def origin_allowed(scope: Message) -> bool:
    values = [value for key, value in scope["headers"] if key.lower() == b"origin"]
    if len(values) != 1 or scope.get("query_string"):
        return False
    try:
        origin = values[0].decode("ascii")
        if origin not in settings.NOTIFICATIONS_WS_ORIGINS:
            return False
        if not re.fullmatch(r"https?://[a-zA-Z0-9.\[\]:-]+", origin):
            return False
        URLValidator(schemes=["http", "https"])(origin)
        return urlsplit(origin).port != 0 and not origin.endswith(":")
    except (ValueError, ValidationError):
        return False


def unique_fields(pairs: list[tuple[str, Any]]) -> Message:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate authentication field")
    return fields


def parse_auth(message: Message) -> bytes:
    text = message.get("text")
    if not isinstance(text, str):
        raise CloseSocket(4400)
    if len(text) > MAX_AUTH_BYTES or len(text.encode()) > MAX_AUTH_BYTES:
        raise CloseSocket(AUTH_TOO_LARGE)
    try:
        data = json.loads(text, object_pairs_hook=unique_fields)
    except (ValueError, RecursionError):
        raise CloseSocket(4400) from None
    if (
        not isinstance(data, dict)
        or data.keys() != {"type", "token"}
        or data["type"] != "authenticate"
        or not isinstance(data["token"], str)
        or not data["token"].isascii()
        or not data["token"]
    ):
        raise CloseSocket(4400)
    return data["token"].encode("ascii")


def resolve_user(token: AccessToken) -> int:
    try:
        user = JWTAuthentication().get_user(token)
    except (ValueError, TypeError, OverflowError):
        raise AuthenticationFailed() from None
    if not user.is_active or not api_settings.USER_AUTHENTICATION_RULE(user):
        raise AuthenticationFailed()
    return int(user.pk)


@database_sync_to_async
def authenticate(raw: bytes) -> tuple[AccessToken, int]:
    token = JWTAuthentication().get_validated_token(raw)
    if not isinstance(token, AccessToken):
        raise AuthenticationFailed()
    return token, resolve_user(token)


async def send_frame(send: Send, message: Message) -> bool:
    # ASGI can report a closed peer before websocket.disconnect arrives.
    try:
        await send(message)
    except OSError:
        return False
    return True


async def stream(
    layer: Any, channel: str, token: AccessToken, user_id: int, send: Send
) -> None:
    remaining = min(token["exp"] - time.time(), settings.NOTIFICATIONS_MAX_AGE)
    if remaining <= 0:
        raise CloseSocket(4401)
    lifetime = asyncio.timeout(remaining)
    try:
        async with lifetime:
            if not await send_frame(
                send, {"type": "websocket.send", "text": '{"type":"authenticated"}'}
            ):
                return
            while True:
                event = await layer.receive(channel)
                if (
                    event.get("type") != DISPATCH_TYPE
                    or event.get("recipient_id") != user_id
                ):
                    continue
                if (
                    await database_sync_to_async(resolve_user)(token) != user_id
                    or time.time() >= token["exp"]
                ):
                    raise CloseSocket(4401)
                if not await send_frame(
                    send, {"type": "websocket.send", "text": event["text"]}
                ):
                    return
    except TimeoutError:
        if lifetime.expired():
            raise CloseSocket(4401) from None
        raise CloseSocket(SOCKET_UNAVAILABLE) from None


async def notifications_socket(scope: Message, receive: Receive, send: Send) -> None:
    if (await receive())["type"] != "websocket.connect":
        return
    if not origin_allowed(scope):
        await send_frame(send, {"type": "websocket.close", "code": 4403})
        return
    if not await send_frame(send, {"type": "websocket.accept"}):
        return
    layer = None
    group = channel = None
    tasks: list[asyncio.Task[Any]] = []

    async def session(raw: bytes, deadline: float) -> None:
        nonlocal layer, group, channel
        async with asyncio.timeout_at(deadline):
            token, user_id = await authenticate(raw)
            layer = get_channel_layer()
            channel = await layer.new_channel()
            group = personal_group(user_id)
            await layer.group_add(group, channel)
        await stream(layer, channel, token, user_id, send)

    try:
        deadline = asyncio.get_running_loop().time() + AUTH_TIMEOUT
        async with asyncio.timeout_at(deadline):
            first = await receive()
        if first["type"] == "websocket.disconnect":
            return
        raw = parse_auth(first)
        # Keep listening for disconnects even during authentication and group_add.
        client = asyncio.create_task(receive())
        active = asyncio.create_task(session(raw, deadline))
        tasks.extend([client, active])
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if active.done():
            await active
            return
        active.cancel()
        if client.result()["type"] != "websocket.disconnect":
            raise CloseSocket(4400)
    except CloseSocket as exc:
        await send_frame(send, {"type": "websocket.close", "code": exc.code})
    except AuthenticationFailed:
        await send_frame(send, {"type": "websocket.close", "code": 4401})
    except TimeoutError:
        await send_frame(send, {"type": "websocket.close", "code": 4408})
    except Exception as exc:
        logger.warning("Notification socket unavailable (%s)", type(exc).__name__)
        await send_frame(send, {"type": "websocket.close", "code": SOCKET_UNAVAILABLE})
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if layer is not None and group and channel:
            try:
                async with asyncio.timeout(1):
                    await layer.group_discard(group, channel)
            except Exception as exc:
                logger.warning(
                    "Notification group cleanup failed (%s)", type(exc).__name__
                )
