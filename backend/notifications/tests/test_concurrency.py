from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from time import monotonic
from typing import TypeVar
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections, transaction
from django.test import TransactionTestCase

from core.tests.utils import TestLoggerMixin
from notifications.models import Notification
from notifications.services.notification_service import (
    mark_all_as_read,
    mark_notification_as_read,
)
from notifications.tests.test_notifications import CONTENT

T = TypeVar("T")


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locks")
class NotificationConcurrencyTests(TestLoggerMixin, TransactionTestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(username="recipient")
        self.item = Notification.objects.create(recipient=self.user, **CONTENT)

    def read_one(self) -> Notification:
        return mark_notification_as_read(
            recipient=self.user, notification_id=self.item.pk
        )

    def read_all(self) -> int:
        return mark_all_as_read(recipient=self.user)

    def run_contended(
        self, first: Callable[[], Notification | int], second: Callable[[], T]
    ) -> T:
        worker_pid: Queue[int] = Queue()

        def run_second() -> T:
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    worker_pid.put(cursor.fetchone()[0])
                return second()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                result = first()
                self.item.refresh_from_db()
                first_timestamp = self.item.read_at
                self.assertIsNotNone(first_timestamp)
                if isinstance(result, Notification):
                    self.assertEqual(result.read_at, first_timestamp)
                else:
                    self.assertEqual(result, 1)

                # Commit only once PostgreSQL confirms our transaction blocks the worker.
                future = pool.submit(run_second)
                pid = worker_pid.get(timeout=10)
                deadline = monotonic() + 10
                with connection.cursor() as cursor:
                    while monotonic() < deadline:
                        cursor.execute(
                            "SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid]
                        )
                        if cursor.fetchone()[0]:
                            break
                        if future.done():
                            future.result()
                            self.fail(
                                "Second update completed without waiting for the first"
                            )
                    else:
                        self.fail(
                            "Second update did not contend for the notification row"
                        )
            second_result = future.result(timeout=10)

        self.item.refresh_from_db()
        self.assertEqual(self.item.read_at, first_timestamp)
        return second_result

    def test_two_individual_reads(self) -> None:
        self._logger_header("NOTIFICATIONS: TWO INDIVIDUAL READS")
        second = self.run_contended(self.read_one, self.read_one)
        self.assertEqual(second.read_at, self.item.read_at)
        self._logger_success("Row lock", "Both reads returned the first timestamp")

    def test_individual_then_bulk(self) -> None:
        self._logger_header("NOTIFICATIONS: INDIVIDUAL THEN BULK")
        other = Notification.objects.create(recipient=self.user, **CONTENT)
        self.assertEqual(self.run_contended(self.read_one, self.read_all), 1)
        other.refresh_from_db()
        self.assertIsNotNone(other.read_at)
        self._logger_success(
            "Row lock", "Bulk read updated only the remaining notification"
        )

    def test_bulk_then_individual(self) -> None:
        self._logger_header("NOTIFICATIONS: BULK THEN INDIVIDUAL")
        second = self.run_contended(self.read_all, self.read_one)
        self.assertEqual(second.read_at, self.item.read_at)
        self._logger_success(
            "Row lock", "Individual read preserved the bulk read timestamp"
        )
