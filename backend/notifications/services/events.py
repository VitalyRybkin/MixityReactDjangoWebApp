"""Best-effort personal invalidations after the outer database commit."""

import asyncio
import json
import logging
from collections.abc import Iterable
from functools import partial
from typing import NamedTuple

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from notifications.models import Notification

logger = logging.getLogger(__name__)
PUBLISH_TIMEOUT = 1.0
DISPATCH_TYPE = "notification.signal"


def personal_group(user_id: int) -> str:
    return f"notifications.user.{user_id}"


class Signal(NamedTuple):
    recipient_id: int
    text: str


def created(item: Notification) -> Signal:
    return Signal(
        item.recipient_id,
        json.dumps(
            {
                "type": "notification.created",
                "notification_id": item.pk,
                "event_type": str(item.event_type),
                "entity_type": item.entity_type,
                "entity_id": str(item.entity_id),
            }
        ),
    )


def read(recipient_id: int, notification_id: int) -> Signal:
    return Signal(
        recipient_id,
        json.dumps({"type": "notification.read", "notification_id": notification_id}),
    )


def read_all(recipient_id: int) -> Signal:
    return Signal(recipient_id, json.dumps({"type": "notifications.read_all"}))


def after_commit(signals: Iterable[Signal]) -> None:
    batch = tuple(signals)
    if batch:
        transaction.on_commit(partial(_publish, batch))


def _publish(batch: tuple[Signal, ...]) -> None:
    try:
        async_to_sync(_send)(batch)
    except Exception as exc:
        # Redis exceptions can include connection details. Never log the payload or URL.
        logger.warning("Notification publication failed (%s)", type(exc).__name__)


async def _send(batch: tuple[Signal, ...]) -> None:
    # One budget for the entire operation, including fan-out during a Redis outage.
    async with asyncio.timeout(PUBLISH_TIMEOUT):
        layer = get_channel_layer()
        for signal in batch:
            await layer.group_send(
                personal_group(signal.recipient_id),
                {
                    "type": DISPATCH_TYPE,
                    "recipient_id": signal.recipient_id,
                    "text": signal.text,
                },
            )
