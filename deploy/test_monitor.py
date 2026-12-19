"""Exercise the timer entrypoint and probes without Docker, SMTP or public requests."""

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

import monitor

SECRET = "synthetic-private-value"
RUN_ID = "a" * 40
PUBLICATION = (
    "\n2026-12-18 10:11:12,123 WARNING notifications.services.events: "
    "Notification publication failed (TimeoutError)\n"
)


class ProbeTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(monitor, "SAMPLES", self.root / "sample.json"))
        stack.enter_context(patch.object(monitor, "RELEASES", self.root))
        stack.enter_context(patch.object(monitor.time, "time", return_value=1000))
        self.probe = stack.enter_context(patch.object(monitor, "public_health"))
        self.app_redis = stack.enter_context(patch.object(monitor, "check_app_redis"))
        self.tool = stack.enter_context(patch.object(monitor, "docker", side_effect=self.docker))
        self.info = (
            f"run_id:{RUN_ID}\r\nused_memory:42\r\nmaxmemory:100\r\nmaxmemory_policy:noeviction\r\n"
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

    def report(self, *healthy_apps):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            monitor.main("backend-id", "redis-id", *healthy_apps)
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

    def test_application_redis_checks_are_independent_and_sanitized(self):
        self.app_redis.side_effect = [RuntimeError(SECRET), None]
        result = self.report("backend", "daphne")
        self.assertIn("DEGRADED Redis connectivity from backend failed", result)
        self.assertIn("OK Redis connectivity from daphne", result)
        self.assertNotIn("CRITICAL", result)
        self.assertEqual(self.app_redis.call_args_list, [call("backend"), call("daphne")])

    def test_application_checks_wait_for_healthy_redis(self):
        with contextlib.redirect_stdout(io.StringIO()):
            monitor.main("backend-id", "", "backend", "daphne")
        self.app_redis.assert_not_called()

    def test_redis_invalid_run_id_is_not_persisted_or_reported(self):
        self.info = self.info.replace(RUN_ID, SECRET)
        self.assertIn("WARNING Unable to inspect Redis", self.report())
        self.assertNotIn("redis", monitor.load_samples())

    def test_redis_limits_and_new_rejections_only(self):
        self.assertIn("OK Redis used_memory=42 maxmemory=100 container_limit=200", self.report())
        self.info += "errorstat_OOM:count=2\ncmdstat_zadd:calls=1,rejected_calls=3,failed_calls=0\n"
        self.assertIn("OOM=2, rejected write commands=3", self.report())
        self.assertTrue(monitor.acknowledge(monitor.load_samples()["batch"]))
        self.assertNotIn("DEGRADED", self.report())
        self.info = self.info.replace(RUN_ID, "b" * 40).replace("count=2", "count=1")
        self.assertIn("OOM=1", self.report())
        self.info = self.info.replace("memory:42", "memory:82")
        self.assertIn("WARNING Redis", self.report())
        self.info = self.info.replace("memory:82", "memory:91")
        self.assertIn("DEGRADED Redis", self.report())
        self.info = self.info.replace("memory:91", "memory:40")
        self.limit = 100
        self.assertIn("DEGRADED Redis", self.report())

    def test_publication_warning_count_and_cursor(self):
        self.logs += PUBLICATION
        self.assertIn("DEGRADED Notification publication failures: 1", self.report())
        self.assertEqual(json.loads(monitor.SAMPLES.read_text())["until"], 1000)
        self.assertTrue(monitor.acknowledge(monitor.load_samples()["batch"]))
        self.logs = "unrelated Notification publication failed (TimeoutError)"
        monitor.time.time.return_value = 1100
        self.assertNotIn("publication failures", self.report())
        self.tool.assert_any_call(
            "logs", "--since", "1000", "--until", "1100", "--tail", "5000", "backend-id", logs=True
        )

    def test_unacknowledged_observations_accumulate_across_restarts_and_probe_errors(self):
        self.logs += PUBLICATION
        self.info += "cmdstat_zadd:rejected_calls=3\n"
        self.report()
        first = monitor.load_samples()["batch"]
        self.info = self.info.replace("calls=3", "calls=4")
        self.logs = PUBLICATION * 2
        monitor.time.time.return_value = 1100
        self.report()
        self.assertFalse(monitor.acknowledge(first))
        self.info = self.info.replace(RUN_ID, "b" * 40).replace("calls=4", "calls=1")
        self.logs = ""
        self.report()
        self.tool.side_effect = OSError(SECRET)
        result = self.report()
        self.assertIn("Notification publication failures: 3", result)
        self.assertIn("rejected write commands=5", result)
        self.assertEqual(monitor.load_samples()["pending"], {"publications": 3, "rejected": 5})
        self.assertTrue(monitor.acknowledge(monitor.load_samples()["batch"]))
        self.assertNotIn("DEGRADED", self.report())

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
    def run_monitor(
        self,
        *,
        legacy=False,
        failed="",
        starting="",
        discovery_failure=False,
        report="OK Public WSS ready",
        smtp_failure=False,
        state=None,
        logs="",
    ):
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
        "compose config --services")
            if [ "$DISCOVERY_FAILURE" = True ]; then echo "$SECRET" >&2; return 1; fi
            printf '%s\n' "$SERVICES_FIXTURE" ;;
        "compose ps -q "*) echo "$4" ;;
        *State.Running*) echo true ;;
        *State.Health*)
            if [ "$4" = "$FAILED" ]; then echo unhealthy
            elif [ "$4" = "$STARTING" ]; then echo starting
            else echo healthy; fi ;;
        *) echo "unexpected docker command" >&2; return 1 ;;
    esac
}
python3() {
    if [ "$1" = deploy/monitor.py ]; then
        echo "$*" >> probe
        if [ -f deploy/monitor.py ]; then command python3 "$@"; else echo "$REPORT_FIXTURE"; fi
    else
        echo "$2" > subject
        cat > body
        if [ "$SMTP_FAILURE" = True ]; then echo "$SECRET" >&2; return 1; fi
    fi
}
"""
            if state:
                # Exercise the real probe and acknowledgement CLI with local fixtures.
                (root / "deploy").mkdir()
                (root / "deploy/monitor.py").write_text(Path(monitor.__file__).read_text())
                (root / "deploy/release.py").write_text(
                    "from pathlib import Path\nSTATE = Path.cwd()\n"
                    "def public_health(websocket): pass\ndef check_app_redis(service): pass\n"
                )
                docker = root / "docker"
                docker.write_text(
                    """#!/bin/sh
case "$1" in
    inspect) echo 200 ;;
    exec)
        echo "run_id:$RUN_ID"
        echo used_memory:42
        echo maxmemory:100
        echo maxmemory_policy:noeviction
        echo cmdstat_zadd:rejected_calls=2 ;;
    logs) printf '%s' "$LOGS" ;;
    info) pwd ;;
    image) : ;;
    *) exit 1 ;;
esac
"""
                )
                docker.chmod(0o700)
            services = "db\nbackend\nfrontend" + ("" if legacy else "\nredis\ndaphne")
            proc = subprocess.run(
                ["bash"],
                input=stubs + script,
                text=True,
                capture_output=True,
                env={
                    "PATH": tmp + os.pathsep + os.environ["PATH"],
                    "SECRET": SECRET,
                    "RUN_ID": RUN_ID,
                    "DISCOVERY_FAILURE": str(discovery_failure),
                    "SMTP_FAILURE": str(smtp_failure),
                    "STARTING": starting,
                    "LOGS": logs,
                    "MIXITY_MONITOR_STATE": str(state or root / "state.json"),
                    "FAILED": failed,
                    "SERVICES_FIXTURE": services,
                    "REPORT_FIXTURE": report,
                },
                timeout=5,
            )
            expected = "WARNING: Failed to send alert email.\n" if smtp_failure else ""
            self.assertEqual(proc.stderr, expected)
            self.assertNotIn(SECRET, proc.stdout)
            subject = (root / "subject").read_text().strip() if (root / "subject").exists() else ""
            self.assertEqual((root / "probe").exists(), not legacy)
            if not legacy:
                self.probe_args = (root / "probe").read_text().splitlines()[0].split()[3:]
            if subject:
                self.body = (root / "body").read_text()
                self.assertNotIn(SECRET, self.body)
                self.assertNotIn("BATCH", self.body)
            return proc.returncode, subject, proc.stdout

    def test_smtp_failure_retries_quiet_transients_until_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "monitor.json"
            code, subject, _ = self.run_monitor(
                smtp_failure=True, state=state, logs=SECRET + PUBLICATION
            )
            self.assertEqual(code, 0)
            self.assertIn("[Mixity DEGRADED]", subject)
            self.assertNotIn(SECRET, state.read_text())
            self.assertEqual(
                json.loads(state.read_text())["pending"], {"publications": 1, "rejected": 2}
            )
            code, subject, _ = self.run_monitor(state=state, failed="db")
            self.assertEqual(code, 1)
            self.assertIn("[Mixity CRITICAL]", subject)
            self.assertIn("publication failures: 1", self.body)
            self.assertIn("rejected write commands=2", self.body)
            self.assertNotIn("pending", json.loads(state.read_text()))
            self.assertEqual(self.run_monitor(state=state)[:2], (0, ""))

    def test_discovery_failure_alerts_and_keeps_probes_active(self):
        code, subject, output = self.run_monitor(discovery_failure=True)
        self.assertEqual(code, 0)
        self.assertIn("[Mixity DEGRADED]", subject)
        self.assertIn("Cannot determine configured notification services", output)
        self.assertIn("'redis' is healthy", output)
        self.assertIn("'daphne' is healthy", output)
        self.assertIn("Public WSS ready", output)
        self.assertEqual(self.probe_args, ["backend", "daphne"])

    def test_starting_apps_are_warning_only_and_skip_connectivity(self):
        self.assertEqual(self.run_monitor(starting="daphne")[:2], (0, ""))
        self.assertEqual(self.probe_args, ["backend"])
        self.assertEqual(self.run_monitor(starting="backend")[:2], (0, ""))
        self.assertEqual(self.probe_args, ["daphne"])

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
