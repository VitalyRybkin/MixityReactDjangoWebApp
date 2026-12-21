"""Exercise the pre-notification ORM against a still-migrated PostgreSQL database."""

from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.migrations.loader import MigrationLoader
from django.test import TransactionTestCase

from notifications.models import Notification
from notifications.tests.test_notifications import CONTENT


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL foreign keys")
class LegacyRollbackTests(TransactionTestCase):
    def test_existing_rows_allow_legacy_writes_but_prevent_user_deletion(self) -> None:
        users = get_user_model().objects
        recipient = users.create_user(username="legacy-recipient")
        actor = users.create_user(username="legacy-actor")
        item = Notification.objects.create(recipient=recipient, actor=actor, **CONTENT)

        # Render only the legacy model relationships. Leave the database,
        # including the notification table and migration history, untouched.
        loader = MigrationLoader(connection)
        leaves = [
            node for node in loader.graph.leaf_nodes() if node[0] != "notifications"
        ]
        legacy = loader.project_state(nodes=leaves).apps
        self.assertNotIn("notifications", legacy.app_configs)
        legacy_users = legacy.get_model(settings.AUTH_USER_MODEL).objects

        for user in (recipient, actor):
            with self.subTest(username=user.username):
                account = legacy_users.get(pk=user.pk)
                account.is_active = False
                account.save(update_fields=["is_active"])
                self.assertFalse(users.get(pk=user.pk).is_active)

                # The legacy collector cannot cascade or clear these references.
                # Let the outer transaction commit so deferred constraints run.
                with self.assertRaises(IntegrityError) as error, transaction.atomic():
                    account.delete()
                self.assertEqual(
                    getattr(error.exception.__cause__, "sqlstate"), "23503"
                )
                self.assertTrue(users.filter(pk=user.pk, is_active=False).exists())

        item.refresh_from_db()
        self.assertEqual((item.recipient_id, item.actor_id), (recipient.pk, actor.pk))
