"""Simulate the VPS with disposable files, mocked programs and HTTPS responses."""

import contextlib
import hashlib
import io
import itertools
import json
import os
import subprocess
import sys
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
        self.stopped = set()
        self.container_ids = {}
        self.mounted_password = b"synthetic"
        self.urls = {name: "redis://:synthetic@redis:6379/0" for name in ("backend", "daphne")}
        self.break_command = lambda cmd: False
        self.unhealthy = None
        self.db = "orders"
        self.dump = b"PGDMP synthetic"
        self.toc = "1; 0 42 TABLE DATA public django_migrations mixity"
        self.build_timeouts = []
        self.timeout_command = lambda cmd: False

    def command(self, args, **kwargs):
        self.calls.append(args)
        if "build" in args:
            self.assertEqual(self.head, NEW)
            self.assertEqual(os.environ["MIXITY_BACKEND_TAG"], NEW)
            self.assertEqual(os.environ["MIXITY_FRONTEND_TAG"], NEW)
            self.build_timeouts.append(kwargs["timeout"])
            if self.timeout_command(args):
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        if self.break_command(args):
            raise subprocess.CalledProcessError(1, args, stderr=b"private diagnostics")
        value = ""
        if args[:2] == ("git", "rev-parse"):
            value = self.head if args[-1] == "HEAD" else NEW
        elif args[:2] == ("git", "checkout"):
            self.head = args[-1]
        elif args[-1] == "json":
            env = {"DB_HOST": "db", "DB_NAME": "orders"}
            apps = {
                name: {
                    "environment": dict(env, NOTIFICATIONS_REDIS_URL=url),
                    "image": f"mixity-backend:{NEW}",
                }
                for name, url in self.urls.items()
            }
            value = json.dumps(
                {
                    "services": {
                        **apps,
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
            name = args[-1]
            if name not in self.stopped or "--all" in args:
                value = self.container_ids.get(name, "id-" + name)
        elif "com.docker.compose.oneoff" in args[-2]:
            value = "True" if args[-1] == "oneoff" else "False"
        elif "{{.Image}}" in args:
            value = self.running[args[-1][3:]]
        elif "{{.State.Running}}" in args:
            value = "false" if args[-1][3:] in self.stopped else "true"
        elif "{{.State.Health.Status}}" in args:
            value = "unhealthy" if args[-1] == self.unhealthy else "healthy"
        elif "sha256sum" in args:
            self.assertEqual(args[-3:], ("redis", "sha256sum", "/run/secrets/redis_password"))
            value = hashlib.sha256(self.mounted_password).hexdigest() + "  " + args[-1]
        elif args[-1] == release.REDIS_PROBE:
            self.assertEqual(args[-6:-4], ("exec", "-T"))
            self.assertLessEqual(kwargs["timeout"], 10)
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
            self.stopped.discard(service)
            self.assertIn("--force-recreate", args)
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
        self.assertNotIn("synthetic", self.output.getvalue())
        self.assertNotIn("synthetic", str(self.calls))

    def previous_notifications(self):
        self.old.update(redis="sha256:" + "6" * 64, daphne=PREVIOUS["backend"])
        self.running.update(self.old)

    def test_only_checkout_relaxes_permissions_on_deploy_and_rollback(self):
        self.addCleanup(os.umask, os.umask(0o077))
        checkouts = []

        def check_mask(args):
            mask = os.umask(0o077)
            os.umask(mask)
            if args[:2] == ("git", "checkout"):
                checkouts.append(args[-1])
                self.assertEqual(mask, 0o022)
            else:
                self.assertEqual(mask, 0o077)
            return False

        self.break_command = check_mask
        release.deploy(NEW)
        directory = next(Path.cwd().glob("*/deployed.json")).parent
        release.manual_rollback(directory)
        self.assertEqual(checkouts, [NEW, OLD])
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        for name in ("database.dump", "previous.json", "images.json", "deployed.json"):
            self.assertEqual((directory / name).stat().st_mode & 0o777, 0o600)

    def test_failed_checkout_restores_callers_umask(self):
        self.addCleanup(os.umask, os.umask(0o027))
        self.break_command = lambda args: args[:2] == ("git", "checkout")
        with self.assertRaisesRegex(release.ReleaseError, "git checkout"):
            release.checkout(NEW)
        self.assertEqual(os.umask(0o077), 0o027)

    def test_corrective_release_and_rollback_include_stopped_containers(self):
        self.previous_notifications()
        self.stopped.update(CURRENT)
        release.deploy(NEW)
        self.assertFalse(self.stopped)
        self.assertEqual(self.running, CURRENT)
        self.stopped.update(CURRENT)
        release.manual_rollback(next(Path.cwd().glob("*/deployed.json")).parent)
        self.assertFalse(self.stopped)
        self.assertEqual(self.running, self.old)
        checks = [a for a in self.calls if a[-1] == release.REDIS_PROBE]
        self.assertEqual([a[-4] for a in checks], ["backend", "daphne"] * 2)
        self.assertTrue(all(a[5].endswith("images.json") for a in checks[2:]))

    def test_missing_ambiguous_or_mismatched_identity_blocks_snapshot(self):
        self.previous_notifications()
        self.stopped.add("daphne")
        for cid in ("", "id-daphne\nid-other"):
            self.container_ids["daphne"] = cid
            with self.assertRaisesRegex(release.ReleaseError, "Expected one container"):
                release.deploy(NEW)
        self.container_ids["daphne"] = "oneoff"
        with self.assertRaisesRegex(release.ReleaseError, "one-off container"):
            release.deploy(NEW)
        self.container_ids.clear()
        for digest in ("", "invalid", CURRENT["backend"]):
            self.running["daphne"] = digest
            with self.assertRaisesRegex(release.ReleaseError, "Invalid container image|images differ"):
                release.deploy(NEW)
        self.assertFalse(any("checkout" in a or "up" in a for a in self.calls))

    def test_stopped_container_still_requires_exact_current_rollback_record(self):
        release.deploy(NEW)
        directory = next(Path.cwd().glob("*/deployed.json")).parent
        self.stopped.add("redis")
        self.container_ids["redis"] = ""
        with self.assertRaisesRegex(release.ReleaseError, "Expected one container"):
            release.manual_rollback(directory)
        self.container_ids.clear()
        self.running["redis"] = PREVIOUS["frontend"]
        with self.assertRaisesRegex(release.ReleaseError, "Current redis image changed"):
            release.manual_rollback(directory)
        (directory / "deployed.json").write_text(json.dumps(PREVIOUS))
        with self.assertRaisesRegex(release.ReleaseError, "Incomplete image"):
            release.manual_rollback(directory)
        self.assertEqual(self.head, NEW)
        self.assertFalse(any("stop" in a for a in self.calls))

    def test_stopped_container_fails_readiness_even_with_healthy_status(self):
        self.previous_notifications()
        for name in self.old:
            self.stopped = {name}
            with self.assertRaisesRegex(release.ReleaseError, f"Service not running: {name}"):
                release.verify(release.COMPOSE, self.old)
        self.health.assert_not_called()

    def test_incomplete_retained_record_cannot_masquerade_as_legacy(self):
        self.previous_notifications()
        release.deploy(NEW)
        path = next(Path.cwd().glob("*/previous.json"))
        record = json.loads(path.read_text())
        record["images"] = PREVIOUS
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(release.ReleaseError, "Retained service identities"):
            release.manual_rollback(path.parent)
        self.assertEqual(self.head, NEW)
        self.assertEqual(self.running, CURRENT)

    def test_wrong_redis_pair_blocks_deploy_and_manual_notification_rollback(self):
        self.previous_notifications()
        self.urls["backend"] = "redis://:synthetic-stale@redis:6379/0"
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertIn("credential files do not match", self.output.getvalue())
        self.assertFalse(any("build" in a or "up" in a for a in self.calls))
        self.urls["backend"] = self.urls["daphne"]
        release.deploy(NEW)
        self.urls["daphne"] = ""
        with self.assertRaisesRegex(release.ReleaseError, "credential files do not match"):
            release.manual_rollback(next(Path.cwd().glob("*/deployed.json")).parent)
        self.assertEqual(self.head, NEW)
        self.assertEqual(self.running, CURRENT)

    def test_old_redis_mount_aborts_release_despite_healthy_redis(self):
        self.mounted_password = b"synthetic-stale"
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertIn("Mounted Redis credential differs", self.output.getvalue())
        self.assertNotIn(hashlib.sha256(self.mounted_password).hexdigest(), self.output.getvalue())
        self.assertEqual(self.running, PREVIOUS)
        self.assertFalse(any(a[-1] == release.REDIS_PROBE for a in self.calls))

    def test_app_redis_failures_trigger_rollback_and_legacy_skips_probes(self):
        for service in ("backend", "daphne"):
            self.break_command = lambda a: a[-1] == release.REDIS_PROBE and a[-4] == service
            with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
                release.deploy(NEW)
            self.assertIn(f"Authenticated Redis check failed for {service}", self.output.getvalue())
            self.assertEqual(self.running, PREVIOUS)
            self.assertFalse(list(Path.cwd().glob("*/deployed.json")))

    def test_redis_failure_on_notification_rollback_is_not_verified(self):
        self.previous_notifications()
        self.break_command = lambda a: a[-1] == release.REDIS_PROBE
        with self.assertRaisesRegex(release.ReleaseError, "ROLLBACK FAILED"):
            release.deploy(NEW)
        self.assertNotIn("Rollback verified", self.output.getvalue())

    def test_exact_release_and_backup_order(self):
        release.deploy(NEW)
        self.assertEqual(self.head, NEW)
        self.assertEqual(self.running, CURRENT)
        self.assertIn(("git", "fetch", "--no-tags", "origin", NEW), self.calls)
        self.assertNotIn("origin/master", str(self.calls))
        self.assertEqual(os.environ["MIXITY_BACKEND_TAG"], NEW)
        self.assertEqual(os.environ["MIXITY_FRONTEND_TAG"], NEW)
        builds = [a for a in self.calls if "build" in a]
        expected_builds = [
            (*release.COMPOSE, "build", "backend"),
            (*release.COMPOSE, "build", "frontend"),
        ]
        self.assertEqual(
            builds,
            expected_builds,
        )
        steps = [a for a in self.calls if "pg_restore" in a or "up" in a]
        for service in ("backend", "frontend"):
            inspect = (
                "docker",
                "image",
                "inspect",
                "--format",
                "{{.Id}}",
                f"mixity-{service}:{NEW}",
            )
            with self.subTest(service=service):
                self.assertLess(self.calls.index(builds[-1]), self.calls.index(inspect))
                self.assertLess(self.calls.index(inspect), self.calls.index(steps[0]))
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

    def test_archive_validation_command_failure(self):
        for failure in ("pg_dump -Fc", "--file=/dev/null"):
            self.break_command = lambda cmd: failure in cmd or (
                failure == "pg_dump -Fc" and failure in cmd[-1]
            )
            with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
                release.deploy(NEW)
            self.assertEqual(self.head, OLD)
            self.assertFalse(any("up" in a for a in self.calls))

    def test_backend_build_failure_prevents_frontend_build_and_activation(self):
        self.break_command = lambda cmd: "build" in cmd and cmd[-1] == "backend"
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertEqual(
            [a for a in self.calls if "build" in a],
            [release.COMPOSE + ("build", "backend")],
        )
        self.assertFalse(any("up" in a for a in self.calls))
        self.assertEqual(self.head, OLD)
        self.assertEqual(self.running, PREVIOUS)

    def test_frontend_build_failure_prevents_activation(self):
        self.break_command = lambda cmd: "build" in cmd and cmd[-1] == "frontend"
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertEqual(
            [a for a in self.calls if "build" in a],
            [release.COMPOSE + ("build", application) for application in release.APPS],
        )
        self.assertFalse(any("up" in a for a in self.calls))
        self.assertEqual(self.head, OLD)
        self.assertEqual(self.running, PREVIOUS)

    def test_exhausted_build_budget_skips_frontend_and_activation(self):
        release.time.monotonic.side_effect = itertools.count(0, 900)
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertIn("build deadline exceeded", self.output.getvalue())
        self.assertEqual([a[-1] for a in self.calls if "build" in a], ["backend"])
        self.assertFalse(any("up" in a for a in self.calls))
        self.assertEqual(self.head, OLD)

    def test_builds_share_timeout_deadline_and_timeout_prevents_activation(self):
        self.timeout_command = lambda cmd: "build" in cmd and cmd[-1] == "frontend"
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertEqual(self.build_timeouts, [1500, 1200])
        self.assertIn("TimeoutExpired", self.output.getvalue())
        self.assertFalse(any("up" in a for a in self.calls))
        self.assertEqual(self.head, OLD)
        self.assertEqual(self.running, PREVIOUS)

    def test_failed_upgrade_restores_legacy_images_without_rebuild(self):
        self.break_command = lambda cmd: "up" in cmd and cmd[-1] == "daphne"
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertEqual(self.head, OLD)
        self.assertEqual(self.running, PREVIOUS)
        self.assertEqual(sum("build" in a for a in self.calls), len(release.APPS))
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
        self.previous_notifications()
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
        self.assertEqual(sum("build" in a for a in self.calls), len(release.APPS))


class RedisProbeTests(unittest.TestCase):
    def probe(self, url, ping=True):
        # Execute the exact inline program without installing Redis on the VPS.
        modules = {name: Mock() for name in ("app_settings", "redis", "redis.backoff", "redis.retry")}
        modules["app_settings"].project_settings.NOTIFICATIONS_REDIS_URL = url
        connect = modules["redis"].Redis.from_url
        client = connect.return_value
        client.__enter__ = Mock(return_value=client)
        client.__exit__ = Mock(return_value=False)
        client.ping.side_effect = [ping]
        out = io.StringIO()
        with (
            patch.dict(sys.modules, modules),
            patch("signal.alarm") as alarm,
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            self.assertRaises(SystemExit) as result,
        ):
            exec(release.REDIS_PROBE, {})
        self.assertEqual(out.getvalue(), "")
        alarm.assert_called_once_with(6)
        return result.exception.code, connect

    def test_application_url_authenticated_and_bounded(self):
        url = "redis://:synthetic%23%40%2F@redis:6379/0"
        for ping, expected in ((True, 0), (False, 1), (TimeoutError(url), 1)):
            code, connect = self.probe(url, ping)
            self.assertEqual(code, expected)
            self.assertEqual(connect.call_args.args, (url,))
            self.assertEqual(connect.call_args.kwargs["socket_connect_timeout"], 1)
            self.assertEqual(connect.call_args.kwargs["socket_timeout"], 2)
            connect.return_value.ping.assert_called_once_with()

    def test_never_ping_anonymous_wrong_host_or_timeout_override(self):
        for url in (
            "redis://redis:6379/0",
            "redis://:synthetic@elsewhere:6379/0",
            "redis://:synthetic@redis:6379/0?socket_timeout=500",
        ):
            code, connect = self.probe(url)
            self.assertEqual(code, 1)
            connect.assert_not_called()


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
