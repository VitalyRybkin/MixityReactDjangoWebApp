"""Use real commits and savepoint rollbacks, observing only the external publisher."""

import asyncio
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TransactionTestCase

from core.tests.utils import TestLoggerMixin
from notifications.models import Notification
from notifications.services import events
from notifications.services.notification_service import (
    create_notifications,
    mark_all_as_read,
    mark_notification_as_read,
)
from notifications.tests.test_notifications import CONTENT


class PublicationTests(TestLoggerMixin, TransactionTestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(username="viewer")
        self.other = get_user_model().objects.create_user(username="second")
        self._logger_header(self._testMethodName)

    def test_outer_commit_and_inner_rollback(self) -> None:
        with patch.object(events, "_publish") as publish:
            with transaction.atomic():
                with transaction.atomic():
                    rows = create_notifications(
                        recipients=[self.user, self.user, self.other], **CONTENT
                    )
                original = {item.recipient_id: item.pk for item in rows}
                rows[0].entity_id = "mutated"
                with transaction.atomic():
                    mark_all_as_read(recipient=self.user)
                    create_notifications(recipients=[self.user], **CONTENT)
                    transaction.set_rollback(True)
                publish.assert_not_called()
            publish.assert_called_once()
            signals = publish.call_args.args[0]
            self.assertEqual(len(signals), 2)
            for signal in signals:
                data = json.loads(signal.text)
                self.assertEqual(data["notification_id"], original[signal.recipient_id])
                self.assertEqual(data["entity_id"], CONTENT["entity_id"])
        self.assertEqual(Notification.objects.filter(read_at__isnull=True).count(), 2)
        self._logger_success(
            "Commit", "Persisted IDs and original values survived deferred publication"
        )

    def test_outer_rollback_and_failed_insert(self) -> None:
        with patch.object(events, "_publish") as publish:
            with transaction.atomic():
                create_notifications(recipients=[self.user], **CONTENT)
                transaction.set_rollback(True)
            invalid = CONTENT.copy()
            invalid["title"] = None  # type: ignore[typeddict-item]
            with self.assertRaises(IntegrityError), transaction.atomic():
                create_notifications(recipients=[self.user], **invalid)
            create_notifications(recipients=[], **CONTENT)
            publish.assert_not_called()
        self.assertFalse(Notification.objects.exists())
        self._logger_success(
            "Rollback", "No signals for rolled back, failed or empty inserts"
        )

    def test_read_transitions(self) -> None:
        first, second = Notification.objects.bulk_create(
            [Notification(recipient=self.user, **CONTENT) for _ in range(2)]
        )
        with patch.object(events, "_publish") as publish:
            with transaction.atomic():
                mark_notification_as_read(recipient=self.user, notification_id=first.pk)
                mark_all_as_read(recipient=self.user)
                transaction.set_rollback(True)
            publish.assert_not_called()
            with transaction.atomic():
                for _ in range(2):
                    mark_notification_as_read(
                        recipient=self.user, notification_id=first.pk
                    )
                for _ in range(2):
                    mark_all_as_read(recipient=self.user)
                publish.assert_not_called()
            self.assertEqual(
                [call.args[0] for call in publish.call_args_list],
                [
                    (events.read(self.user.pk, first.pk),),
                    (events.read_all(self.user.pk),),
                ],
            )
        second.refresh_from_db()
        self.assertTrue(second.is_read)
        self._logger_success("Read", "Only committed transitions produced signals")

    def test_batch_timeout(self) -> None:
        async def stall(*args: object) -> None:
            await asyncio.Event().wait()

        with (
            patch.object(events, "PUBLISH_TIMEOUT", 0.05),
            patch.object(
                events.get_channel_layer(), "group_send", side_effect=stall
            ) as send,
            self.assertLogs(events.logger, level="WARNING") as logs,
        ):
            create_notifications(recipients=[self.user, self.other], **CONTENT)
        self.assertIn("TimeoutError", logs.output[0])
        send.assert_awaited_once()
        self.assertEqual(Notification.objects.count(), 2)
        self._logger_success(
            "Timeout", "Batch failed within a single publication budget"
        )
