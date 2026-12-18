"""Exercise the timer entrypoint and probes without Docker, SMTP or public requests."""

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import monitor

SECRET = "synthetic-private-value"


class ProbeTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(monitor, "SAMPLES", self.root / "sample.json"))
        stack.enter_context(patch.object(monitor, "RELEASES", self.root))
        stack.enter_context(patch.object(monitor.time, "time", return_value=1000))
        self.probe = stack.enter_context(patch.object(monitor, "public_health"))
        self.tool = stack.enter_context(patch.object(monitor, "docker", side_effect=self.docker))
        self.info = (
            "run_id:first\r\nused_memory:42\r\nmaxmemory:100\r\n" "maxmemory_policy:noeviction\r\n"
        )
        self.logs = SECRET
        self.limit = 200

    def docker(self, *args, **kwargs):
        if args[0] == "exec":
            return self.info
        if args[0] == "inspect":
            return str(self.limit)
        if args[0] == "info":
            return str(self.root)
        if args[0] == "image":
            return "mixity-retained-backend abc\nmixity-retained-frontend abc\nother xyz"
        if args[0] == "logs":
            return self.logs
        raise AssertionError(args)

    def report(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            monitor.main("backend-id", "redis-id")
        self.assertNotIn(SECRET, out.getvalue())
        self.assertNotIn(SECRET, monitor.SAMPLES.read_text())
        return out.getvalue()

    def test_api_and_wss_independent(self):
        self.probe.side_effect = [None, RuntimeError(SECRET)]
        result = self.report()
        self.assertIn("OK Public HTTPS API", result)
        self.assertIn("DEGRADED Public WSS", result)
        self.assertNotIn("CRITICAL", result)
        self.probe.side_effect = [OSError(SECRET), None]
        self.assertIn("CRITICAL Public HTTPS API", self.report())

    def test_redis_limits_and_new_rejections_only(self):
        self.assertIn("OK Redis used_memory=42 maxmemory=100 container_limit=200", self.report())
        self.info += "errorstat_OOM:count=2\ncmdstat_zadd:calls=1,rejected_calls=3,failed_calls=0\n"
        self.assertIn("OOM=2, rejected write commands=3", self.report())
        self.assertNotIn("DEGRADED", self.report())
        self.info = self.info.replace("first", "second").replace("count=2", "count=1")
        self.assertIn("OOM=1", self.report())
        self.info = self.info.replace("memory:42", "memory:82")
        self.assertIn("WARNING Redis", self.report())
        self.info = self.info.replace("memory:82", "memory:91")
        self.assertIn("DEGRADED Redis", self.report())
        self.info = self.info.replace("memory:91", "memory:40")
        self.limit = 100
        self.assertIn("DEGRADED Redis", self.report())

    def test_publication_warning_count_and_cursor(self):
        self.logs += (
            "\n2026-12-18 10:11:12,123 WARNING notifications.services.events: "
            "Notification publication failed (TimeoutError)\n"
        )
        self.assertIn("DEGRADED Notification publication failures: 1", self.report())
        self.assertEqual(json.loads(monitor.SAMPLES.read_text())["until"], 1000)
        self.logs = "unrelated Notification publication failed (TimeoutError)"
        monitor.time.time.return_value = 1100
        self.assertNotIn("publication failures", self.report())
        self.tool.assert_any_call(
            "logs", "--since", "1000", "--until", "1100", "--tail", "5000", "backend-id", logs=True
        )

    def test_probe_errors_do_not_leak_or_advance_cursor(self):
        self.tool.side_effect = OSError(SECRET)
        result = self.report()
        self.assertIn("WARNING Unable to inspect Redis", result)
        self.assertIn("WARNING Unable to inspect publication log", result)
        self.assertNotIn("until", json.loads(monitor.SAMPLES.read_text()))

    def test_storage_and_retained_ids(self):
        release = self.root / "release"
        release.mkdir()
        (release / "database.dump").write_bytes(b"dump")
        (release / "database.partial").write_bytes(b"part")
        with patch.object(monitor.shutil, "disk_usage") as disk:
            disk.return_value.used = 99
            disk.return_value.free = 1
            result = self.report()
        self.assertIn("Retained Docker image IDs: 1", result)
        self.assertIn("including partial files: 8 bytes", result)
        self.assertIn("below deployment free-space threshold", result)


class MonitorScriptTests(unittest.TestCase):
    def run_monitor(self, *, legacy=False, failed="", report="OK Public WSS ready"):
        script = (Path(__file__).resolve().parents[1] / "scripts/monitor.sh").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "scripts/send_alert.py").touch()
            (root / "monitor.env").touch()
            script = script.replace("/opt/MixityReactDjangoWebApp", tmp)
            script = script.replace("/etc/mixity/monitor.env", str(root / "monitor.env"))
            stubs = r"""
df() { printf 'header\nfs 1 1 1 10%% /\n'; }
curl() { return 0; }
find() { echo '0 backup'; }
stat() { date +%s; }
docker() {
    case "$*" in
        "compose config --services") printf '%s\n' "$SERVICES_FIXTURE" ;;
        "compose ps -q "*) echo "$4" ;;
        *State.Running*) echo true ;;
        *State.Health*) if [ "$4" = "$FAILED" ]; then echo unhealthy; else echo healthy; fi ;;
        *) echo "unexpected docker command" >&2; return 1 ;;
    esac
}
python3() {
    if [ "$1" = deploy/monitor.py ]; then
        echo called > probe
        echo "$REPORT_FIXTURE"
    else
        echo "$2" > subject
        cat > body
    fi
}
"""
            services = "db\nbackend\nfrontend" + ("" if legacy else "\nredis\ndaphne")
            proc = subprocess.run(
                ["bash"],
                input=stubs + script,
                text=True,
                capture_output=True,
                env={
                    "PATH": os.environ["PATH"],
                    "FAILED": failed,
                    "SERVICES_FIXTURE": services,
                    "REPORT_FIXTURE": report,
                },
                timeout=5,
            )
            self.assertEqual(proc.stderr, "")
            subject = (root / "subject").read_text().strip() if (root / "subject").exists() else ""
            self.assertEqual((root / "probe").exists(), not legacy)
            return proc.returncode, subject, proc.stdout

    def test_legacy_and_healthy_runs_have_no_alert(self):
        for legacy in (True, False):
            self.assertEqual(self.run_monitor(legacy=legacy)[:2], (0, ""))

    def test_socket_services_are_degraded_independently(self):
        for service in ("redis", "daphne"):
            code, subject, output = self.run_monitor(failed=service)
            self.assertEqual(code, 0)
            self.assertIn("[Mixity DEGRADED]", subject)
            self.assertIn(f"'{service}' health=unhealthy", output)
            self.assertIn("Critical: 0", output)

    def test_core_alert_takes_precedence(self):
        for service in ("backend", "db"):
            code, subject, output = self.run_monitor(failed=service, report="DEGRADED WSS failed")
            self.assertEqual(code, 1)
            self.assertEqual(subject, "[Mixity CRITICAL] Production monitoring")
            self.assertIn("DEGRADED: Notification delivery: WSS failed", output)
