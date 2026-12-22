"""Run from backend with python3 -m unittest scripts.test_dev."""

import os
import signal
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import dev


class LauncherTests(unittest.TestCase):
    def test_missing_command(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "Missing executable"):
            dev.require("/nonexistent/mixity-executable")

    def test_redis_timeout(self) -> None:
        with (
            patch.object(dev, "healthy", return_value=False),
            self.assertRaisesRegex(RuntimeError, "Redis readiness timeout"),
        ):
            dev.Supervisor().wait(dev.services()[0], 0.02)

    def test_read_only(self) -> None:
        with (
            patch.object(dev, "inspect", return_value=("STOPPED", "-")) as probe,
            patch.object(dev.Supervisor, "start") as start,
            patch.object(dev, "send") as send,
        ):
            dev.main("dev-status")
            self.assertEqual(probe.call_count, 4)
            start.assert_not_called()
            send.assert_not_called()

    def test_conflict(self) -> None:
        with socket.socket() as sock:
            sock.bind((dev.HOST, 0))
            sock.listen()
            service = dev.Service("Redis", sock.getsockname()[1], ())
            with (
                patch.object(dev, "preflight"),
                self.assertRaisesRegex(RuntimeError, "OCCUPIED"),
            ):
                dev.Supervisor().run([service])
            with socket.create_connection(sock.getsockname(), timeout=1):
                sock.accept()[0].close()

    def test_lock(self) -> None:
        with open(dev.__file__, "rb") as lock:
            dev.fcntl.flock(lock, dev.fcntl.LOCK_EX)
            with self.assertRaisesRegex(RuntimeError, "Another make dev"):
                dev.Supervisor().run(dev.services())

    def test_reuse(self) -> None:
        with (
            patch.object(dev, "preflight"),
            patch.object(dev, "inspect", return_value=("RUNNING", "123")),
            patch.object(dev, "send") as send,
            patch.object(dev.Supervisor, "start") as start,
        ):
            dev.Supervisor().run(dev.services())
            start.assert_not_called()
            send.assert_not_called()

    def test_partial_start_and_exit(self) -> None:
        for command, error in [
            (("/missing/mixity",), "Django failed"),
            ((sys.executable, "-c", "exit(9)"), "Django exited"),
        ]:
            supervisor = dev.Supervisor()
            items = [
                dev.Service(
                    "Redis", 1, (sys.executable, "-c", "import time; time.sleep(60)")
                ),
                dev.Service("Django", 2, command),
            ]
            with (
                patch.object(dev, "preflight"),
                patch.object(dev, "inspect", return_value=("STOPPED", "-")),
                patch.object(supervisor, "wait"),
                self.assertRaisesRegex(RuntimeError, error),
            ):
                supervisor.run(items)
            for child in supervisor.children.values():
                self.assertIsNotNone(child.poll())
                self.assertFalse(dev.send(child.pid, 0))

    @unittest.skipUnless(
        os.getenv("MIXITY_DEV_INTEGRATION") == "1", "needs installed local services"
    )
    def test_reuse_real_redis_on_startup_failure(self) -> None:
        with tempfile.TemporaryDirectory() as work, socket.socket() as sock:
            sock.bind((dev.HOST, 0))
            port = sock.getsockname()[1]
            sock.close()
            command = tuple(
                str(port) if arg == "6379" else arg for arg in dev.services()[0].command
            )
            redis = dev.Service("Redis", port, (*command, "--dir", work))
            owner = dev.Supervisor()
            try:
                owner.start(redis)
                owner.wait(redis)
                with socket.socket() as free:
                    free.bind((dev.HOST, 0))
                    broken = dev.Service(
                        "Django", free.getsockname()[1], ("/missing/mixity",)
                    )
                with (
                    patch.dict(
                        os.environ, NOTIFICATIONS_REDIS_URL=f"redis://{redis.address}/0"
                    ),
                    self.assertRaisesRegex(RuntimeError, "Django failed"),
                ):
                    dev.Supervisor().run([redis, broken])
                self.assertIsNone(owner.children["Redis"].poll())
                self.assertTrue(dev.healthy(redis))
            finally:
                owner.shutdown()
            self.assertEqual(dev.inspect(redis)[0], "STOPPED")

    @unittest.skipUnless(
        os.getenv("MIXITY_DEV_INTEGRATION") == "1", "needs installed local services"
    )
    def test_real_stack(self) -> None:
        # Keep the application settings and channel layer, isolate database and ports.
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "local_test_settings.py").write_text(
                "from backend.settings import *\nDATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}}\n"
            )
            items = []
            for s in dev.services():
                with socket.socket() as sock:
                    sock.bind((dev.HOST, 0))
                    port = sock.getsockname()[1]
                command = tuple(
                    arg.replace(str(s.port), str(port)) for arg in s.command
                )
                items.append(dev.Service(s.name, port, command, s.cwd))
            env = dict(
                PYTHONPATH=tmp,
                DJANGO_SETTINGS_MODULE="local_test_settings",
                DJANGO_DEBUG="true",
                DJANGO_ALLOWED_HOSTS=dev.HOST,
                NOTIFICATIONS_REDIS_URL=f"redis://{items[0].address}/0",
            )
            with patch.dict(os.environ, env):
                for sig in (signal.SIGINT, signal.SIGTERM):
                    supervisor = dev.Supervisor()
                    original = signal.signal(sig, supervisor.interrupt)
                    ready = []
                    wait = supervisor.wait

                    def verify(s: dev.Service) -> None:
                        wait(s)
                        ready.append(s.name)
                        if s.name == "Vite":
                            with self.assertRaisesRegex(
                                RuntimeError, "Another make dev"
                            ):
                                dev.Supervisor().run(items)
                            os.kill(os.getpid(), sig)

                    try:
                        with (
                            patch.object(supervisor, "wait", verify),
                            self.assertRaises(KeyboardInterrupt),
                        ):
                            supervisor.run(items)
                    finally:
                        signal.signal(sig, original)
                    self.assertEqual(ready, ["Redis", "Django", "Daphne", "Vite"])
                    for s in items:
                        self.assertEqual(dev.inspect(s)[0], "STOPPED")
                    for child in supervisor.children.values():
                        self.assertFalse(dev.send(child.pid, 0))
