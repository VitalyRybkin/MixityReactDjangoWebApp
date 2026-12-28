"""Simulate the VPS with disposable files, mocked programs and HTTPS responses."""

import contextlib
import fcntl
import hashlib
import http.server
import io
import itertools
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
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


# (container Image, local inspect Id, platform manifest) from the legacy preflight.
LEGACY = {
    "backend": (
        "sha256:345830061841b429a735dd7fd2dede35a5c19d8199d7c01747d6fcafa6a436dc",
        "sha256:bf05db355ee44417ff07a10a1764cec123ba26bee34fe6287e162ce553052a71",
        "sha256:ea4ef6e88c72c7fd0f23ba94bb559f09f1d230a3753252f46180bc17d330f526",
    ),
    "frontend": (
        "sha256:e1c38daa9b7a13bba771e392cc36a8c4aa57ebc685ef43e9d7b47ea8351c0fce",
        "sha256:ef480f1b51582e47874f5902542e62243a81cecce4f245b50033694ef7d18baf",
        "sha256:563b04f8562ff67903c21f3311104f2b21bd7b724bb00d6dd99887c774b76ecd",
    ),
}


def manifest_summary(digest, arch="amd64", os_name="linux"):
    platform = {"os": os_name, "architecture": arch}
    return {
        "ID": digest,
        "Kind": "image",
        "Available": True,
        "Descriptor": {"digest": digest, "platform": platform},
        "ImageData": {"Platform": platform},
    }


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
            "credentials/seals/mishenkin.png",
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
        stack.enter_context(patch("release.os.getpgrp", return_value=4242))
        self.group_check = stack.enter_context(
            patch("release.os.killpg", side_effect=ProcessLookupError)
        )
        self.health = stack.enter_context(patch("release.public_health"))
        release.manifest_store.cache_clear()
        self.addCleanup(release.manifest_store.cache_clear)
        self.calls = []
        self.raw = {}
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
            value = self.head if args[-1] == "HEAD" else args[-1].removesuffix("^{commit}")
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
            if (name not in CURRENT or name in self.running) and (
                name not in self.stopped or "--all" in args
            ):
                value = self.container_ids.get(name, "id-" + name)
        elif "com.docker.compose.oneoff" in args[-2]:
            value = "True" if args[-1] == "oneoff" else "False"
        elif "{{.Image}}" in args:
            image = self.running[args[-1][3:]]
            value = self.raw.get(image, image)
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
        elif "{{json .DriverStatus}}" in args:
            value = '[["driver-type","io.containerd.snapshotter.v1"]]' if self.raw else "[]"
        elif "{{.Endpoints.docker.Host}}" in args:
            value = self.endpoint
        elif "{{.ID}}" in args:
            value = "test-engine"
        elif "build" in args and self.raw:
            service = args[-1]
            self.names[f"mixity-{service}:{NEW}"] = CURRENT[service]
        elif "tag" in args and self.raw:
            if args[-1] in self.names:
                self.names[args[-1]] = args[-2]
            else:
                self.tags[args[-1]] = args[-2]
        elif "{{.Id}}" in args:
            if self.raw and args[-1] in self.names:
                value = self.names[args[-1]]
            elif self.raw and args[-1] in self.tags:
                value = self.tags[args[-1]]
            elif args[-1].startswith("sha256:"):
                value = args[-1]
            elif args[-1].startswith("mixity-retained-"):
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
            if args[4] == "-f":
                overlay = json.loads(Path(args[5]).read_text())
                tag = overlay["services"][service]["image"]
                self.assertIn(("docker", "image", "tag", self.old[service], tag), self.calls)
                self.running[service] = self.old[service]
                if self.raw:
                    self.refs[self.old[service]] = tag
            elif self.raw and service != "redis":
                app = "backend" if service == "daphne" else service
                self.running[service] = self.names[f"mixity-{app}:{NEW}"]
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

    def containerd(self, legacy=False):
        if legacy:
            self.old = {name: index for name, (_, index, _) in LEGACY.items()}
            self.running = self.old.copy()
        else:
            self.previous_notifications()
        self.endpoint = "unix:///isolated/docker.sock"
        self.daemon = "test-engine"
        self.raw = {}
        self.refs = {}
        self.local = {}
        self.descriptors = {}
        self.names = {}
        self.tags = {}
        for service, image in list(self.old.items()) + list(CURRENT.items()):
            if image in self.raw:
                continue
            name = "mixityreactdjangowebapp-" + service
            if legacy and service in LEGACY and image == LEGACY[service][1]:
                raw, _, digest = LEGACY[service]
            else:
                raw = "sha256:" + hashlib.sha256(image.encode()).hexdigest()
                digest = "sha256:" + hashlib.sha256(raw.encode()).hexdigest()
                name = "local-" + image.split(":")[1]
            self.raw[image] = raw
            self.refs[image] = name
            self.names[name] = image
            self.descriptors[image] = {"digest": digest}
            unknown = manifest_summary("sha256:" + "f" * 64, "unknown", "unknown")
            self.local[image] = {
                "Id": image,
                "Manifests": [unknown, manifest_summary(digest), dict(unknown, Kind="attestation")],
            }
        engine = patch("release.engine_get", side_effect=self.engine)
        self.api = engine.start()
        self.addCleanup(engine.stop)

    def engine(self, endpoint, path, *, missing_ok=False):
        self.assertEqual(endpoint, "/isolated/docker.sock")
        if path == "/version":
            return {"Os": "linux", "Arch": "amd64", "ApiVersion": "1.57"}
        if path == "/v1.57/info":
            return {"ID": self.daemon}
        if path.startswith("/v1.57/containers/"):
            service = path.split("/")[3].removeprefix("id-")
            image = self.running[service]
            return {
                "Image": self.raw[image],
                "Config": {
                    "Image": self.refs[image],
                    "Env": ["synthetic"],
                    "Labels": {"com.docker.compose.service": service},
                },
                "ImageManifestDescriptor": self.descriptors.get(image),
            }
        self.assertTrue(path.endswith("/json?manifests=true"))
        digest = path.split("/")[3]
        if digest not in self.local:
            self.assertTrue(missing_ok)
            return None
        return self.local[digest]

    def test_read_only_preflight_resolves_measured_stopped_legacy_images(self):
        self.containerd(legacy=True)
        self.stopped.update(LEGACY)
        with patch.object(release, "STATE", release.STATE / "unused") as state:
            release.main(["inspect-images"])
            self.assertFalse(state.exists())
        for service, (raw, image, _) in LEGACY.items():
            self.assertIn(f"{service} eligible for retention: {image}", self.output.getvalue())
            self.api.assert_any_call(
                "/isolated/docker.sock", f"/v1.57/images/{raw}/json?manifests=true", missing_ok=True
            )
            self.assertTrue(any(a[-1] == "mixityreactdjangowebapp-" + service for a in self.calls))
        for args in self.calls:
            self.assertEqual(args[0], "docker")
            self.assertTrue(set(args) & {"inspect", "info", "ps", "config"})

    def test_containerd_legacy_upgrade_and_manual_rollback(self):
        self.containerd(legacy=True)
        release.deploy(NEW)
        directory = next(release.STATE.glob("*/previous.json")).parent
        self.assertEqual(json.loads((directory / "previous.json").read_text())["images"], self.old)
        for service, (raw, image, _) in LEGACY.items():
            tag = release.retained_overrides(self.old)["services"][service]["image"]
            self.assertEqual(self.tags[tag], image)
            self.assertFalse(any("tag" in a and raw in a for a in self.calls))
        self.stopped.update(CURRENT)
        release.manual_rollback(directory)
        self.assertEqual(self.running, self.old)
        self.assertEqual(self.head, OLD)

    def test_containerd_notification_automatic_rollback_and_shared_image(self):
        self.containerd()
        self.break_command = lambda args: args[-1] == "--check" and self.head == NEW
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertEqual(self.running, self.old)
        self.running["daphne"] = CURRENT["backend"]
        with self.assertRaisesRegex(release.ReleaseError, "images differ"):
            release.application_images()

    def same_sha_build(self):
        self.containerd()
        self.head = NEW
        for service in release.APPS:
            reference = f"mixity-{service}:{NEW}"
            self.refs[self.old[service]] = reference
            self.names[reference] = self.old[service]

    def assert_tag_change_refused(self, service, trigger, *, after_backup=False):
        tag = f"mixity-{service}:{NEW}"
        previous = self.head

        def move(args):
            if trigger(args):
                self.assertEqual(self.names[tag], CURRENT[service])
                self.names[tag] = self.old[service]
            return False

        self.break_command = move
        if previous == NEW:
            error, state = "ROLLBACK FAILED: Rebuilt tag changed", "rollback_failed"
        else:
            error, state = "Previous application verified", "rolled_back"
        with self.assertRaisesRegex(release.ReleaseError, error):
            release.deploy(NEW)
        self.assertIn(f"Target images changed: {service}", self.output.getvalue())
        self.assertEqual([a[-1] for a in self.calls if "build" in a], list(release.APPS))
        self.assertFalse(any("up" in a or "stop" in a for a in self.calls))
        self.assertFalse(any("tag" in a and a[-1] == tag for a in self.calls))
        self.assertEqual(self.names[tag], self.old[service])
        self.assertEqual(self.running, self.old)
        self.assertEqual(self.head, previous)
        directory = next(release.STATE.glob("*/state.json")).parent
        self.assertEqual(json.loads((directory / "state.json").read_text()), state)
        self.assertEqual((directory / "database.dump").exists(), after_backup)
        self.assertFalse((directory / "activation.json").exists())
        self.assertFalse((directory / "deployed.json").exists())

    def test_same_sha_backend_tag_moves_back_during_successful_frontend_build(self):
        self.same_sha_build()
        self.assert_tag_change_refused("backend", lambda a: a[-2:] == ("build", "frontend"))

    def test_different_sha_frontend_tag_changes_during_redis_pull(self):
        self.containerd()
        self.assert_tag_change_refused("frontend", lambda a: "pull" in a)

    def test_same_sha_frontend_tag_changes_during_backup(self):
        self.same_sha_build()
        self.assert_tag_change_refused(
            "frontend", lambda a: "--file=/dev/null" in a, after_backup=True
        )

    def test_different_sha_backend_tag_changes_during_backup(self):
        self.containerd()
        self.assert_tag_change_refused(
            "backend", lambda a: "--file=/dev/null" in a, after_backup=True
        )

    def test_same_sha_unchanged_application_ids_are_valid(self):
        self.same_sha_build()
        with patch.dict(CURRENT, **PREVIOUS, daphne=PREVIOUS["backend"]):
            release.deploy(NEW)
            self.assertEqual(self.running, CURRENT)
            directory = next(release.STATE.glob("*/state.json")).parent
            self.assertEqual(json.loads((directory / "state.json").read_text()), "completed")
            self.assertEqual(json.loads((directory / "deployed.json").read_text()), CURRENT)

    def test_tag_change_during_activation_fails_running_image_check(self):
        self.containerd()

        def move(args):
            if "up" in args and args[-1] == "backend" and self.head == NEW:
                self.names[f"mixity-frontend:{NEW}"] = self.old["frontend"]
            return False

        self.break_command = move
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertIn("Wrong image for frontend", self.output.getvalue())
        self.assertEqual(self.running, self.old)
        directory = next(release.STATE.glob("*/activation.json")).parent
        self.assertEqual(json.loads((directory / "activation.json").read_text())["images"], CURRENT)
        self.assertFalse((directory / "deployed.json").exists())

    def test_same_sha_frontend_build_failure_permits_inspection_and_retry(self):
        self.same_sha_build()
        self.break_command = lambda args: args[-2:] == ("build", "frontend")
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertIn("Command failed: build", self.output.getvalue())
        self.assertEqual(self.running, self.old)
        self.assertFalse(any("up" in args or "stop" in args for args in self.calls))
        self.assertEqual(
            json.loads(next(release.STATE.glob("*/state.json")).read_text()), "rolled_back"
        )
        release.main(["inspect-images"])
        for name, image in self.old.items():
            self.assertIn(f"{name} eligible for retention: {image}", self.output.getvalue())
        self.break_command = lambda args: False
        release.deploy(NEW)
        self.assertEqual(self.running, CURRENT)

    def assert_rebuild_rolled_back(self, failure):
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertIn(failure, self.output.getvalue())
        self.assertEqual(self.running, self.old)
        self.assertEqual(self.head, NEW)
        self.assertFalse(any("up" in args or "stop" in args for args in self.calls))
        self.assertEqual(
            json.loads(next(release.STATE.glob("*/state.json")).read_text()), "rolled_back"
        )
        self.assertEqual([call.args for call in self.health.call_args_list], [(False,), (True,)])
        self.assertEqual(
            [a[-4] for a in self.calls if a[-1] == release.REDIS_PROBE], ["backend", "daphne"]
        )
        for service in release.APPS:
            tag = f"mixity-{service}:{NEW}"
            self.assertEqual(self.names[tag], self.old[service])
            self.assertIn(("docker", "image", "tag", self.old[service], tag), self.calls)
        release.main(["inspect-images"])

    def test_same_sha_backup_validation_failure_restores_both_tags(self):
        self.same_sha_build()
        self.toc = "missing migrations"
        self.assert_rebuild_rolled_back("Archive lacks the Django migrations table")

    def test_same_sha_disk_failure_after_backup_restores_both_tags(self):
        self.same_sha_build()

        def run_out_of_space(args):
            if "--file=/dev/null" in args:
                self.free.free = 1
            return False

        self.break_command = run_out_of_space
        self.assert_rebuild_rolled_back("GiB available")
        self.assertEqual(next(release.STATE.glob("*/database.dump")).read_bytes(), self.dump)

    def test_same_sha_unexpected_daphne_image_rejected_before_retagging(self):
        self.same_sha_build()

        def replace_daphne(args):
            if args[-2:] == ("build", "frontend"):
                self.running["daphne"] = CURRENT["backend"]
                return True
            return False

        self.break_command = replace_daphne
        with self.assertRaisesRegex(
            release.ReleaseError, "ROLLBACK FAILED: Unexpected image for daphne"
        ):
            release.deploy(NEW)
        self.assertEqual(self.names[f"mixity-backend:{NEW}"], CURRENT["backend"])

    def test_same_sha_rebuild_requires_retained_alias(self):
        self.same_sha_build()
        missing = release.retained_overrides(self.old)["services"]["backend"]["image"]

        def fail(args):
            if args[-2:] == ("build", "frontend"):
                self.tags.pop(missing)
                return True
            return "inspect" in args and args[-1] == missing and missing not in self.tags

        self.break_command = fail
        with self.assertRaisesRegex(
            release.ReleaseError, "ROLLBACK FAILED: Command failed: docker image"
        ):
            release.deploy(NEW)
        self.assertEqual(self.names[f"mixity-backend:{NEW}"], CURRENT["backend"])

    def test_same_sha_rebuild_rejects_ambiguous_prior_manifest(self):
        self.same_sha_build()
        self.local[CURRENT["backend"]]["Manifests"] = self.local[self.old["backend"]]["Manifests"]
        self.break_command = lambda args: args[-2:] == ("build", "frontend")
        with self.assertRaisesRegex(release.ReleaseError, "Cannot distinguish rebuilt images"):
            release.deploy(NEW)
        self.assertEqual(self.names[f"mixity-backend:{NEW}"], CURRENT["backend"])

    def test_same_sha_rebuild_does_not_overwrite_unexpected_tag(self):
        self.same_sha_build()
        tag = f"mixity-backend:{NEW}"

        def move(args):
            if args[-2:] == ("build", "frontend"):
                self.names[tag] = CURRENT["frontend"]
                return True
            return False

        self.break_command = move
        with self.assertRaisesRegex(release.ReleaseError, "Rebuilt tag changed"):
            release.deploy(NEW)
        self.assertEqual(self.names[tag], CURRENT["frontend"])

    def test_different_sha_failed_build_leaves_target_tag_alone(self):
        self.containerd()
        self.break_command = lambda args: args[-2:] == ("build", "frontend")
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertEqual(self.head, OLD)
        self.assertEqual(self.names[f"mixity-backend:{NEW}"], CURRENT["backend"])
        self.assertEqual(release.application_images(), self.old)

    def test_containerd_mixed_recovery_checks_stopped_redis_and_preserves_attempt(self):
        self.containerd()
        self.head = NEW
        directory = self.interrupt()
        self.blocked()
        # The old frontend kept the same SHA reference, now pointing at the rebuild.
        old = self.old["frontend"]
        self.refs[old] = f"mixity-frontend:{NEW}"
        self.stopped.add("redis")
        self.running["redis"] = CURRENT["frontend"]
        self.refused(directory, "Unexpected image for redis")
        self.running["redis"] = self.old["redis"]
        release.recover(directory)
        self.assertEqual(self.running, self.old)
        self.refused(directory, "not awaiting")

    def test_same_sha_rebuild_shared_manifest_is_ambiguous_between_distinct_indexes(self):
        self.containerd()
        self.head = NEW
        directory = self.interrupt()
        old = self.old["frontend"]
        self.refs[old] = f"mixity-frontend:{NEW}"
        self.local[CURRENT["frontend"]]["Manifests"] = self.local[old]["Manifests"]
        self.refused(directory, "Cannot distinguish rebuilt images")

    def test_unavailable_redis_target_fails_before_backup(self):
        self.containerd()
        self.local[CURRENT["redis"]]["Manifests"][1]["Available"] = False
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.assertIn("Unavailable or conflicting", self.output.getvalue())
        self.assertFalse(any("up" in args or "pg_restore" in args for args in self.calls))

    def test_containerd_conflicting_index_descriptor_or_changed_service_label(self):
        self.containerd(legacy=True)
        image = self.local[self.old["backend"]]
        image["Descriptor"] = {"digest": self.old["frontend"]}
        with self.assertRaisesRegex(release.ReleaseError, "image identity changed"):
            release.application_images()
        with self.assertRaisesRegex(release.ReleaseError, "Unexpected Compose service"):
            release.container_image("frontend", "id-backend")

    def test_containerd_changed_latest_or_missing_container_descriptor(self):
        self.containerd(legacy=True)
        image = self.old["backend"]
        self.names[self.refs[image]] = self.old["frontend"]
        with self.assertRaisesRegex(release.ReleaseError, "manifest differs"):
            release.application_images()
        self.names[self.refs[image]] = image
        for descriptor in (
            None,
            {},
            {"digest": LEGACY["backend"][2][:-1]},
            {"digest": LEGACY["backend"][2], "platform": {"os": "linux", "architecture": "arm64"}},
        ):
            self.descriptors[image] = descriptor
            with self.assertRaisesRegex(release.ReleaseError, "Invalid container platform"):
                release.application_images()

    def test_containerd_rejects_ambiguous_unavailable_or_conflicting_manifests(self):
        self.containerd(legacy=True)
        _, image, digest = LEGACY["backend"]
        unknown, valid, attestation = self.local[image]["Manifests"]
        for manifests in (
            [],
            [unknown, attestation],
            [valid, valid],
            [valid, manifest_summary(CURRENT["redis"])],
            [manifest_summary(digest, "arm64")],
            [dict(valid, Available=False)],
            [dict(valid, ID=digest[:-1])],
            [dict(valid, Descriptor={})],
            [dict(valid, Kind="attestation")],
            [dict(valid, Available=1)],
        ):
            with self.subTest(manifests=manifests):
                self.local[image]["Manifests"] = manifests
                with self.assertRaises(release.ReleaseError):
                    release.application_images()

    def test_direct_containerd_id_requires_consistent_manifest_and_needs_no_name(self):
        self.containerd(legacy=True)
        image = self.old["backend"]
        self.raw[image] = image
        self.refs[image] = ""
        self.assertEqual(release.container_image("backend", "id-backend"), image)
        self.descriptors[image] = {"digest": LEGACY["frontend"][2]}
        with self.assertRaisesRegex(release.ReleaseError, "Conflicting direct"):
            release.application_images()

    def test_missing_classic_image_does_not_fall_back_to_a_name(self):
        self.break_command = lambda args: args[-1] == PREVIOUS["backend"]
        with self.assertRaisesRegex(release.ReleaseError, "docker image"):
            release.application_images()

    def test_retention_rejects_tag_change_immediately(self):
        self.containerd(legacy=True)

        def retag(args):
            if args[-1] in self.tags and "inspect" in args:
                self.tags[args[-1]] = self.old["frontend"]
            return False

        self.break_command = retag
        with self.assertRaisesRegex(release.ReleaseError, "Retained tag verification failed"):
            release.deploy(NEW)
        self.assertEqual(sum("tag" in a for a in self.calls), 1)
        self.assertEqual(self.head, OLD)

    def test_mutable_source_moving_during_retention_cannot_change_tag_source(self):
        self.containerd(legacy=True)

        def move(args):
            if "tag" in args:
                self.names[self.refs[self.old["backend"]]] = self.old["frontend"]
            return False

        self.break_command = move
        with self.assertRaisesRegex(release.ReleaseError, "manifest differs"):
            release.deploy(NEW)
        self.assertEqual(set(self.tags.values()), set(self.old.values()))
        self.assertEqual(self.head, OLD)

    def test_wrong_context_or_remote_socket_rejected(self):
        self.containerd(legacy=True)
        self.endpoint = "ssh://example.invalid"
        with self.assertRaisesRegex(release.ReleaseError, "Unix socket"):
            release.application_images()
        self.api.assert_not_called()
        self.endpoint = "unix:///isolated/docker.sock"
        self.daemon = "other"
        with self.assertRaisesRegex(release.ReleaseError, "do not match"):
            release.application_images()

    def interrupt(self, before="frontend"):
        def terminate(args):
            if "up" in args and args[-1] == before:
                # Leave the actual files and mixed stack without unwinding through auto-rollback.
                raise SystemExit(137)
            return False

        self.break_command = terminate
        with self.assertRaises(SystemExit) as stopped:
            release.deploy(NEW)
        self.assertEqual(stopped.exception.code, 137)
        self.break_command = lambda args: False
        self.recovery_start = len(self.calls)
        self.health.reset_mock()
        current = json.loads((release.STATE / "current.json").read_text())
        directory = release.STATE / current["attempt"]
        self.assertFalse((directory / "deployed.json").exists())
        self.assertEqual(json.loads((directory / "activation.json").read_text())["images"], CURRENT)
        self.assertEqual(json.loads((directory / "state.json").read_text()), "activating")
        for path in [release.STATE / "current.json", *directory.iterdir()]:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        return directory

    def refused(self, directory, message):
        begin = len(self.calls)
        with self.assertRaisesRegex(release.ReleaseError, message):
            release.main(["recover", str(directory)])
        for args in self.calls[begin:]:
            self.assertFalse(set(args) & {"checkout", "stop", "up", "build", "pull", "tag"})

    def test_interrupted_mixed_activation_recovers_stopped_services_once(self):
        self.previous_notifications()
        self.old["redis"] = self.running["redis"] = CURRENT["redis"]
        directory = self.interrupt()
        self.assertEqual(self.running, dict(self.old, backend=CURRENT["backend"]))
        self.stopped.update(CURRENT)
        release.main(["recover", str(directory)])
        self.assertEqual(self.head, OLD)
        self.assertEqual(self.running, self.old)
        self.assertFalse(self.stopped)
        self.assertEqual(json.loads((directory / "state.json").read_text()), "recovered")
        self.assertFalse((directory / "deployed.json").exists())
        self.assertEqual((directory / "database.dump").read_bytes(), self.dump)
        calls = self.calls[self.recovery_start :]
        self.assertFalse(any(set(a) & {"build", "pull", "pg_restore"} for a in calls))
        self.assertEqual([a[-1] for a in calls if "up" in a], list(release.APPS + release.SOCKETS))
        self.assertEqual([c.args for c in self.health.call_args_list], [(False,), (True,)])
        self.assertEqual(
            [a[-4] for a in self.calls if a[-1] == release.REDIS_PROBE], ["backend", "daphne"]
        )
        self.refused(directory, "not awaiting")

    def test_legacy_recovery_allows_only_absent_or_target_notification_services(self):
        directory = self.interrupt(before="daphne")
        self.assertNotIn("daphne", self.running)
        self.running["redis"] = CURRENT["frontend"]
        self.refused(directory, "Unexpected image for redis")
        self.running["redis"] = CURRENT["redis"]
        release.recover(directory)
        self.assertEqual(self.running, PREVIOUS)
        self.assertIn((*release.COMPOSE, "stop", "daphne", "redis"), self.calls)
        self.health.assert_called_once_with(False)

    def test_legacy_recovery_before_either_socket_service_exists(self):
        directory = self.interrupt()
        self.assertEqual(set(self.running), set(PREVIOUS))
        release.recover(directory)
        self.assertEqual(self.running, PREVIOUS)

    def test_missing_corrupt_or_substituted_recovery_evidence(self):
        self.previous_notifications()
        directory = self.interrupt()
        for path in [release.STATE / "current.json", *directory.iterdir()]:
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.unlink()
                self.refused(directory, "Missing or unsafe")
                path.write_bytes(b"synthetic")
                path.chmod(0o600)
                self.refused(directory, "Invalid|changed|inconsistent")
                path.write_bytes(original)
        previous = directory / "previous.json"
        data = json.loads(previous.read_text())
        data["previous"] = NEW
        previous.write_text(json.dumps(data))
        self.refused(directory, "does not match")

    def test_unsafe_directory_records_and_compose_override(self):
        directory = self.interrupt()
        alias = release.STATE / "alias"
        alias.symlink_to(directory)
        self.refused(alias, "unsafe recovery directory")
        self.refused(release.STATE, "unsafe recovery directory")
        override = directory / "images.json"
        override.chmod(0o644)
        self.refused(directory, "unsafe recovery file")
        override.chmod(0o600)
        data = json.loads(override.read_text())
        data["services"]["backend"]["command"] = "synthetic"
        override.write_text(json.dumps(data))
        self.refused(directory, "Retained service identities")
        override.unlink()
        override.symlink_to(directory / "activation.json")
        self.refused(directory, "unsafe recovery file")

    def test_wrong_service_image_oneoff_missing_and_ambiguous_stopped_container(self):
        self.previous_notifications()
        directory = self.interrupt()
        self.stopped.add("daphne")
        self.running["daphne"] = CURRENT["frontend"]
        self.refused(directory, "Unexpected image for daphne")
        for value in ("", "oneoff", "id-daphne\nid-other"):
            self.container_ids["daphne"] = value
            self.refused(directory, "Expected one|one-off")

    def test_missing_retained_or_changed_target_image(self):
        directory = self.interrupt()
        self.break_command = lambda args: args[-1].startswith("mixity-retained-")
        self.refused(directory, "docker image")
        self.break_command = lambda args: False
        with patch.dict(CURRENT, frontend=PREVIOUS["frontend"]):
            self.refused(directory, "Target images changed")

    def test_wrong_checkout_dirty_tree_or_different_database_container(self):
        directory = self.interrupt()
        self.head = OLD
        self.refused(directory, "Checkout does not match")
        self.head = NEW
        self.break_command = lambda args: args[:2] == ("git", "diff")
        self.refused(directory, "git diff")
        self.break_command = lambda args: False
        self.container_ids["db"] = "id-other"
        self.refused(directory, "Prerequisite containers changed")

    def test_exclusive_lock_and_lingering_compose_group_both_block_recovery(self):
        directory = self.interrupt()
        with (release.STATE / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.refused(directory, "deployment lock")
        self.group_check.assert_not_called()
        self.group_check.side_effect = None
        self.refused(directory, "process group still present")
        self.group_check.assert_called_once_with(4242, 0)
        self.group_check.side_effect = PermissionError
        self.refused(directory, "process group still present")

    def test_completed_or_automatically_rolled_back_attempt_is_ineligible(self):
        release.deploy(NEW)
        directory = next(release.STATE.glob("*/deployed.json")).parent
        self.refused(directory, "Completed release")
        deployed = directory / "deployed.json"
        original = deployed.read_bytes()
        deployed.unlink()
        self.refused(directory, "not awaiting")
        self.blocked("Missing")
        deployed.write_bytes(original)
        deployed.chmod(0o600)
        self.previous_notifications()
        self.break_command = (
            lambda args: "up" in args and args[-1] == "frontend" and args[4] != "-f"
        )
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        failed = release.STATE / json.loads((release.STATE / "current.json").read_text())["attempt"]
        self.assertEqual(json.loads((failed / "state.json").read_text()), "rolled_back")
        self.refused(failed, "not awaiting")

    def blocked(self, message="Unresolved"):
        def evidence():
            return {p: p.read_bytes() for p in release.STATE.rglob("*") if p.is_file()}

        before = evidence()
        start = len(self.calls)
        with self.assertRaisesRegex(release.ReleaseError, message):
            release.deploy(NEW)
        self.assertEqual(evidence(), before)
        for args in self.calls[start:]:
            self.assertFalse(set(args) & {"checkout", "tag", "build", "up", "stop", "fetch"})

    def test_interruption_before_first_replacement_keeps_recovery_eligible(self):
        self.previous_notifications()
        first = self.interrupt(before="backend")
        self.assertEqual(self.head, NEW)
        self.assertEqual(self.running, self.old)
        self.blocked()
        release.recover(first)
        self.assertEqual(self.head, OLD)
        release.deploy(NEW)
        self.assertEqual(self.running, CURRENT)

    def test_mixed_activation_cannot_be_superseded(self):
        self.previous_notifications()
        first = self.interrupt()
        self.assertEqual(self.running, dict(self.old, backend=CURRENT["backend"]))
        self.blocked()
        release.recover(first)
        self.assertEqual(self.running, self.old)

    def test_same_sha_and_identical_images_require_resolution_between_attempts(self):
        self.head = NEW
        self.running = CURRENT.copy()
        self.old = CURRENT.copy()
        first = self.interrupt()
        self.blocked()
        release.recover(first)
        second = self.interrupt()
        self.assertNotEqual(first, second)
        self.refused(first, "not awaiting")
        self.blocked()
        release.recover(second)
        self.refused(second, "not awaiting")

    def test_interrupted_preparation_requires_owner_review(self):
        with patch("release.backup", side_effect=SystemExit(137)), self.assertRaises(SystemExit):
            release.deploy(NEW)
        directory = next(release.STATE.glob("*/state.json")).parent
        self.assertEqual(json.loads((directory / "state.json").read_text()), "preparing")
        self.blocked()
        self.refused(directory, "not awaiting")

    def test_verified_automatic_and_manual_rollback_allow_next_deployment(self):
        self.previous_notifications()
        self.break_command = lambda args: "up" in args and args[4] != "-f"
        with self.assertRaisesRegex(release.ReleaseError, "Previous application verified"):
            release.deploy(NEW)
        self.break_command = lambda args: False
        release.deploy(NEW)
        release.manual_rollback(next(release.STATE.glob("*/deployed.json")).parent)
        release.deploy(NEW)
        self.assertEqual(self.running, CURRENT)

    def test_failed_automatic_rollback_blocks_deployment(self):
        self.break_command = lambda args: "up" in args
        with self.assertRaisesRegex(release.ReleaseError, "ROLLBACK FAILED"):
            release.deploy(NEW)
        self.break_command = lambda args: False
        self.blocked()
        state = next(release.STATE.glob("*/state.json"))
        self.assertEqual(json.loads(state.read_text()), "rollback_failed")

    def test_interrupted_automatic_rollback_blocks_deployment(self):
        self.break_command = lambda args: "up" in args
        with patch("release.rollback", side_effect=SystemExit(137)), self.assertRaises(SystemExit):
            release.deploy(NEW)
        self.break_command = lambda args: False
        self.blocked()
        state = next(release.STATE.glob("*/state.json"))
        self.assertEqual(json.loads(state.read_text()), "rolling_back")

    def test_historical_records_without_pointer_allow_deployment(self):
        history = release.STATE / (OLD + "-historical")
        history.mkdir()
        (history / "previous.json").write_text("{}")
        (history / "deployed.json").write_text(json.dumps(PREVIOUS))
        release.deploy(NEW)
        self.assertEqual(self.running, CURRENT)

    def test_corrupt_missing_or_inconsistent_current_evidence_blocks_deployment(self):
        release.deploy(NEW)
        pointer = release.STATE / "current.json"
        original = json.loads(pointer.read_text())
        pointer.unlink()
        self.blocked("Missing")
        for value in (
            "{",
            "[]",
            '{"attempt":"../other"}',
            json.dumps(dict(original, outcome="recovered")),
        ):
            pointer.write_text(value)
            pointer.chmod(0o600)
            self.blocked("Invalid|Inconsistent")
        release.atomic_json(pointer, original)
        state = release.STATE / original["attempt"] / "state.json"
        for value in ("recovered", "failed", "unknown", {}):
            release.atomic_json(state, value)
            self.blocked("Unresolved|Inconsistent")

    def test_stale_pointer_cannot_hide_newer_activation(self):
        self.head = NEW
        self.running = CURRENT.copy()
        self.old = CURRENT.copy()
        release.deploy(NEW)
        pointer = release.STATE / "current.json"
        previous = pointer.read_bytes()
        self.interrupt()
        pointer.write_bytes(previous)
        self.blocked()
        pointer.unlink()
        self.blocked()

    def test_interruption_during_recovery_cannot_be_replayed(self):
        self.previous_notifications()
        directory = self.interrupt()
        with patch("release.checkout", side_effect=SystemExit(137)), self.assertRaises(SystemExit):
            release.recover(directory)
        self.assertEqual(self.head, NEW)
        self.assertEqual(json.loads((directory / "state.json").read_text()), "recovering")
        self.blocked()
        self.refused(directory, "not awaiting")

    def test_failed_recovery_preserves_evidence_and_cannot_be_replayed(self):
        self.previous_notifications()
        directory = self.interrupt()
        evidence = {p: p.read_bytes() for p in directory.iterdir() if p.name != "state.json"}
        self.break_command = lambda args: args[-1] == release.REDIS_PROBE
        with self.assertRaisesRegex(release.ReleaseError, "Recovery failed: Authenticated Redis"):
            release.recover(directory)
        self.assertNotIn("Rollback verified", self.output.getvalue())
        self.assertEqual(json.loads((directory / "state.json").read_text()), "recovery_failed")
        self.blocked()
        self.assertEqual(evidence, {p: p.read_bytes() for p in evidence})
        self.assertFalse((directory / "deployed.json").exists())
        self.refused(directory, "not awaiting")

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
            with self.assertRaisesRegex(
                release.ReleaseError, "Invalid container image|images differ"
            ):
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
        pull = next(a for a in self.calls if "pull" in a)
        before_backup = self.calls[self.calls.index(pull) : self.calls.index(steps[0])]
        after_backup = self.calls[self.calls.index(steps[1]) : self.calls.index(steps[2])]
        for build in builds:
            service = build[-1]
            inspect = (
                "docker",
                "image",
                "inspect",
                "--format",
                "{{.Id}}",
                f"mixity-{service}:{NEW}",
            )
            with self.subTest(service=service):
                self.assertEqual(self.calls[self.calls.index(build) + 1], inspect)
                self.assertIn(inspect, before_backup)
                self.assertIn(inspect, after_backup)
        self.assertIn("--list", steps[0])
        self.assertIn("--file=/dev/null", steps[1])
        self.assertEqual(steps[2][-1], "backend")
        self.assertEqual(next(Path.cwd().glob("*/database.dump")).read_bytes(), self.dump)
        self.assertTrue(any(a[-2:] == ("migrate", "--check") for a in self.calls))
        self.assertEqual([call.args for call in self.health.call_args_list], [(False,), (True,)])

    def test_legacy_seal_alone_does_not_pass_preflight(self):
        seal = Path("backend/credentials/seals/mishenkin.png")
        legacy = Path("backend/repairs/seals/mishenkin.png")
        legacy.parent.mkdir(parents=True, exist_ok=True)
        seal.rename(legacy)
        with self.assertRaisesRegex(release.ReleaseError, "credentials/seals/mishenkin"):
            release.credentials()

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


class EngineTransportTests(unittest.TestCase):
    def test_unix_socket_get_only_and_not_found_is_distinct_from_engine_failure(self):
        requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                requests.append(self.path)
                code = {"/version": 200, "/missing": 404}.get(self.path, 500)
                self.send_response(code)
                self.end_headers()
                self.wfile.write(b'{"ApiVersion":"1.57"}' if code == 200 else b"private")

        with tempfile.TemporaryDirectory() as root:
            endpoint = str(Path(root) / "engine.sock")
            with socketserver.UnixStreamServer(endpoint, Handler) as server:
                thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
                thread.start()
                try:
                    self.assertEqual(
                        release.engine_get(endpoint, "/version"), {"ApiVersion": "1.57"}
                    )
                    self.assertIsNone(release.engine_get(endpoint, "/missing", missing_ok=True))
                    with self.assertRaisesRegex(release.ReleaseError, "inspection failed"):
                        release.engine_get(endpoint, "/missing")
                    with self.assertRaisesRegex(release.ReleaseError, "inspection failed") as error:
                        release.engine_get(endpoint, "/error", missing_ok=True)
                    self.assertNotIn("private", str(error.exception))
                finally:
                    server.shutdown()
                    thread.join(timeout=2)
        self.assertEqual(requests, ["/version", "/missing", "/missing", "/error"])


class ReleaseProcessTests(unittest.TestCase):
    def test_group_one_is_never_an_eligible_deployment_group(self):
        with self.assertRaisesRegex(release.ReleaseError, "Invalid release process group"):
            release.require_quiescent(1)

    def test_group_blocks_until_last_process_exits(self):
        with subprocess.Popen(
            [sys.executable, "-I", "-c", "import sys; sys.stdin.read()"],
            stdin=subprocess.PIPE,
            start_new_session=True,
        ) as process:
            with self.assertRaisesRegex(release.ReleaseError, "process group still present"):
                release.require_quiescent(process.pid)
            process.communicate(timeout=10)
        release.require_quiescent(process.pid)

    def test_workflow_stdin_and_recovery_cli_fail_closed_in_empty_checkout(self):
        script = Path(release.__file__).resolve()
        with tempfile.TemporaryDirectory() as root:
            for args, expected in (
                (["-I", "-u", "-", NEW], "Missing, unreadable or empty file"),
                ([str(script), "recover", root], "unsafe recovery directory"),
            ):
                result = subprocess.run(
                    [sys.executable, *args],
                    cwd=root,
                    env={"HOME": root, "PATH": ""},
                    input=script.read_bytes(),
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn(expected, result.stderr.decode())
                self.assertNotIn(b"Traceback", result.stderr)

    def test_interrupted_atomic_write_leaves_previous_state_intact(self):
        with tempfile.TemporaryDirectory() as root:
            state = Path(root) / "state.json"
            release.atomic_json(state, "recovering")
            with patch("release.os.replace", side_effect=OSError), self.assertRaises(OSError):
                release.atomic_json(state, "recovered")
            self.assertEqual(release.read_record(state), "recovering")
            self.assertEqual(list(state.parent.iterdir()), [state])


class RedisProbeTests(unittest.TestCase):
    def probe(self, url, ping=True):
        # Execute the exact inline program without installing Redis on the VPS.
        modules = {
            name: Mock() for name in ("app_settings", "redis", "redis.backoff", "redis.retry")
        }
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
