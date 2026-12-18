"""Simulate the VPS with disposable files, mocked programs and HTTPS responses."""

import contextlib
import io
import itertools
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import release

OLD, NEW = "a" * 40, "b" * 40
PREVIOUS = {"backend": "sha256:" + "1" * 64, "frontend": "sha256:" + "2" * 64}
CURRENT = {
    "backend": "sha256:" + "3" * 64,
    "frontend": "sha256:" + "4" * 64,
    "redis": "sha256:" + "5" * 64,
}
CURRENT["daphne"] = CURRENT["backend"]


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.callback(os.chdir, Path.cwd())
        os.chdir(tmp)
        stack.enter_context(patch.dict(os.environ, {}, clear=True))
        stack.enter_context(patch.object(release, "STATE", tmp))
        self.output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(contextlib.redirect_stderr(self.output))
        for name in (
            ".env.docker",
            "credentials/seed_users.json",
            "repairs/seals/mishenkin.png",
            "credentials/notifications/app.env",
            "credentials/notifications/redis_password",
        ):
            path = Path("backend") / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic")
        self.free = stack.enter_context(patch("release.shutil.disk_usage")).return_value
        self.free.free = 20 * 2**30
        stack.enter_context(patch("release.time.monotonic", side_effect=itertools.count(0, 300)))
        stack.enter_context(patch("release.subprocess.run", side_effect=self.command))
        self.health = stack.enter_context(patch("release.public_health"))
        self.calls = []
        self.head = OLD
        self.old = PREVIOUS.copy()
        self.running = PREVIOUS.copy()
        self.break_command = lambda cmd: False
        self.unhealthy = None
        self.db = "orders"
        self.dump = b"PGDMP synthetic"
        self.toc = "1; 0 42 TABLE DATA public django_migrations mixity"

    def command(self, args, **kwargs):
        self.calls.append(args)
        if self.break_command(args):
            raise subprocess.CalledProcessError(1, args, stderr=b"private diagnostics")
        value = ""
        if args[:2] == ("git", "rev-parse"):
            value = self.head if args[-1] == "HEAD" else NEW
        elif args[:2] == ("git", "checkout"):
            self.head = args[-1]
        elif args[-1] == "json":
            env = {
                "DB_HOST": "db",
                "DB_NAME": "orders",
                "NOTIFICATIONS_REDIS_URL": "redis://:synthetic@redis:6379/0",
            }
            backend = {"environment": env, "image": f"mixity-backend:{NEW}"}
            value = json.dumps(
                {
                    "services": {
                        "backend": backend,
                        "daphne": backend,
                        "frontend": {"image": f"mixity-frontend:{NEW}"},
                    }
                }
            )
        elif args[-1] == "POSTGRES_DB":
            value = self.db
        elif args[-1] == "--services":
            value = "\n".join(self.old)
        elif "--images" in args:
            value = "redis:7.4.12-alpine"
        elif "ps" in args:
            value = "id-" + args[-1]
        elif "{{.Image}}" in args:
            value = self.running[args[-1][3:]]
        elif "{{.State.Health.Status}}" in args:
            value = "unhealthy" if args[-1] == self.unhealthy else "healthy"
        elif "{{.Id}}" in args:
            if args[-1].startswith("mixity-retained-"):
                value = "sha256:" + args[-1].split(":")[1]
            else:
                value = CURRENT[args[-1].split(":")[0].removeprefix("mixity-")]
        elif "pg_dump -Fc" in args[-1]:
            kwargs["stdout"].write(self.dump)
        elif "pg_restore" in args:
            self.assertEqual(kwargs["stdin"].read(), self.dump)
            self.assertFalse(any(arg.startswith("--dbname") for arg in args))
            value = self.toc
        elif "up" in args:
            service = args[-1]
            self.assertIn("--no-build", args)
            self.assertIn("--no-deps", args)
            self.assertIn("never", args)
            if self.head == OLD:
                overlay = json.loads(Path(args[5]).read_text())
                tag = overlay["services"][service]["image"]
                self.assertIn(("docker", "image", "tag", self.old[service], tag), self.calls)
                self.running[service] = self.old[service]
            else:
                self.running[service] = CURRENT[service]
        elif "stop" in args:
            for service in release.SOCKETS:
                self.running.pop(service, None)
        return subprocess.CompletedProcess(args, 0, stdout=value.encode())

    def tearDown(self):
        for args in self.calls:
            self.assertFalse(set(args) & {"down", "prune", "rm", "--volumes", "--remove-orphans"})
            if "up" in args:
                self.assertIn(args[-1], CURRENT)
        self.assertNotIn("private diagnostics", self.output.getvalue())

    def test_exact_release_and_backup_order(self):
        release.deploy(NEW)
        self.assertEqual(self.head, NEW)
        self.assertEqual(self.running, CURRENT)
        self.assertIn(("git", "fetch", "--no-tags", "origin", NEW), self.calls)
        self.assertNotIn("origin/master", str(self.calls))
        self.assertEqual(os.environ["MIXITY_BACKEND_TAG"], NEW)
        self.assertEqual(os.environ["MIXITY_FRONTEND_TAG"], NEW)
        self.assertEqual([a[-2:] for a in self.calls if "build" in a], [release.APPS])
        steps = [a for a in self.calls if "pg_restore" in a or "up" in a]
        self.assertIn("--list", steps[0])
        self.assertIn("--file=/dev/null", steps[1])
        self.assertEqual(steps[2][-1], "backend")
        self.assertEqual(next(Path.cwd().glob("*/database.dump")).read_bytes(), self.dump)
        self.assertTrue(any(a[-2:] == ("migrate", "--check") for a in self.calls))
        self.assertEqual([call.args for call in self.health.call_args_list], [(False,), (True,)])

    def test_preflight_stops_before_checkout(self):
        with self.assertRaises(release.ReleaseError):
            release.deploy("origin/master")
        self.free.free = 1
        with self.assertRaisesRegex(release.ReleaseError, "GiB"):
            release.deploy(NEW)
        Path("backend/credentials/notifications/redis_password").unlink()
        with self.assertRaisesRegex(release.ReleaseError, "redis_password"):
            release.deploy(NEW)
        self.assertFalse(any("checkout" in a or "up" in a for a in self.calls))

    def test_wrong_database_aborts_before_build(self):
        self.db = "another_database"
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertIn("backup source", self.output.getvalue())
        self.assertFalse(any("build" in a or "up" in a for a in self.calls))

    def test_invalid_archive_never_starts_applications(self):
        for self.dump, self.toc in [(b"", ""), (b"partial", "wrong database")]:
            with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
                release.deploy(NEW)
            self.assertEqual(self.head, OLD)
            self.assertFalse(any("up" in a for a in self.calls))
            self.assertFalse(list(Path.cwd().glob("*/database.dump")))

    def test_build_or_archive_validation_command_failure(self):
        for failure in ("build", "pg_dump -Fc", "--file=/dev/null"):
            self.break_command = lambda cmd: failure in cmd or (
                failure == "pg_dump -Fc" and failure in cmd[-1]
            )
            with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
                release.deploy(NEW)
            self.assertEqual(self.head, OLD)
            self.assertFalse(any("up" in a for a in self.calls))

    def test_failed_upgrade_restores_legacy_images_without_rebuild(self):
        self.break_command = lambda cmd: "up" in cmd and cmd[-1] == "daphne"
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertEqual(self.head, OLD)
        self.assertEqual(self.running, PREVIOUS)
        self.assertEqual(sum("build" in a for a in self.calls), 1)
        self.assertTrue(any(a[-3:] == ("stop", "daphne", "redis") for a in self.calls))
        self.health.assert_called_once_with(False)

    def test_explicit_redis_health_failure_triggers_rollback(self):
        self.unhealthy = "id-redis"
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertIn("Unhealthy service: redis", self.output.getvalue())
        self.assertEqual(self.running, PREVIOUS)
        self.assertEqual(self.head, OLD)

    def test_stop_failure_still_restores_apps_and_reports_incomplete_rollback(self):
        self.break_command = lambda cmd: "stop" in cmd or (
            self.head == NEW and cmd[-1] == "--check"
        )
        with self.assertRaisesRegex(release.ReleaseError, "ROLLBACK FAILED"):
            release.deploy(NEW)
        self.assertEqual(self.head, OLD)
        self.assertTrue(PREVIOUS.items() <= self.running.items())
        self.assertNotIn("Rollback verified", self.output.getvalue())

    def test_failed_handshake_restores_notification_stack(self):
        self.old.update(redis="sha256:" + "6" * 64, daphne=PREVIOUS["backend"])
        self.running.update(self.old)
        self.health.side_effect = [None, release.ReleaseError("bad handshake"), None, None]
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertEqual(self.running, self.old)
        self.assertEqual([c.args for c in self.health.call_args_list], [(False,), (True,)] * 2)
        self.assertFalse(any("stop" in a for a in self.calls))

    def test_failed_rollback_is_never_reported_as_verified(self):
        self.health.side_effect = release.ReleaseError("API offline")
        with self.assertRaisesRegex(release.ReleaseError, "ROLLBACK FAILED"):
            release.deploy(NEW)
        self.assertNotIn("Rollback verified", self.output.getvalue())

    def test_owner_rollback_checks_live_release_before_replacing_it(self):
        release.deploy(NEW)
        directory = next(Path.cwd().glob("*/deployed.json")).parent
        self.running["frontend"] = PREVIOUS["frontend"]
        with self.assertRaisesRegex(release.ReleaseError, "image changed"):
            release.manual_rollback(directory)
        self.assertEqual(self.head, NEW)
        self.running["frontend"] = CURRENT["frontend"]
        release.manual_rollback(directory)
        self.assertEqual(self.head, OLD)
        self.assertEqual(self.running, PREVIOUS)
        self.assertEqual(sum("build" in a for a in self.calls), 1)


class PublicProbeTests(unittest.TestCase):
    @patch("release.http.client.HTTPSConnection")
    def test_reject_spa_and_invalid_upgrade(self, https):
        response = https.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b"<html>SPA</html>"
        with self.assertRaises(ValueError):
            release.public_health(False)
        response.status = 101
        response.getheader.side_effect = {"Connection": "Upgrade", "Upgrade": "websocket"}.get
        with self.assertRaises(release.ReleaseError):
            release.public_health(True)

    @patch("release.os.urandom", return_value=b"the sample nonce")
    @patch("release.http.client.HTTPSConnection")
    def test_valid_rfc_handshake_without_credentials(self, https, random):
        conn = https.return_value
        conn.getresponse.return_value = Mock(
            status=101,
            getheader={
                "Connection": "Upgrade",
                "Upgrade": "websocket",
                "Sec-WebSocket-Accept": "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=",
            }.get,
        )
        release.public_health(True)
        self.assertEqual(conn.request.call_args.args, ("GET", "/ws/notifications/"))
        headers = conn.request.call_args.kwargs["headers"]
        self.assertEqual(headers["Origin"], "https://app.mixity.ru")
        self.assertFalse({"Authorization", "Cookie"} & headers.keys())
        conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
