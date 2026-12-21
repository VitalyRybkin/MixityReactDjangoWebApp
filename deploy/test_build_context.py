"""Exercise the backend ignore rules without copying any local application data."""

import glob
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

IGNORE = Path(__file__).resolve().parents[1] / "backend/.dockerignore"
REQUIRED = {
    "credentials/ca-cert.crt",
    "entrypoint.sh",
    "manage.py",
    "pyproject.toml",
    "uv.lock",
    "backend/settings.py",
    "backend/wsgi.py",
    "backend/asgi.py",
    "notifications/migrations/0001_initial.py",
}
PRIVATE = {
    prefix + name + suffix
    for prefix in ("", "nested/data/")
    for name in ("db.sqlite3", "archive.sqlite", "orders.db")
    for suffix in ("", "-wal", "-shm", "-journal")
} | {
    "local_settings.py",
    "backend/local_settings.py",
    ".env.docker",
    "credentials/seed_users.json",
    "credentials/notifications/app.env",
    "credentials/notifications/redis_password",
    "nested/credentials/ca-cert.crt",
    "nested/secrets/key",
    "nested/redis.conf",
    "nested/redis_password",
    "nested/redis_secret",
    "nested/redis_credentials",
    "redis.acl",
}


class BuildContextTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.context = Path(tmp.name) / "backend"
        for name in REQUIRED | PRIVATE:
            path = self.context / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic")
        shutil.copyfile(IGNORE, self.context / ".dockerignore")

    def test_synthetic_paths(self):
        # Check the ordered file globs used here even on hosts without Docker.
        included = REQUIRED | PRIVATE
        for rule in IGNORE.read_text().splitlines():
            if not rule or rule.startswith("#"):
                continue
            matches = glob.glob(
                rule.removeprefix("!"), root_dir=self.context, recursive=True, include_hidden=True
            )
            if rule.startswith("!"):
                included.update(matches)
            else:
                included.difference_update(matches)
        self.assertEqual(included, REQUIRED)

    @unittest.skipUnless(
        os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("MIXITY_TEST_BUILDKIT") == "1",
        "set MIXITY_TEST_BUILDKIT=1 on a local Docker host to check Docker's matcher",
    )
    def test_buildkit_copy(self):
        output = self.context.parent / "export"
        (self.context / "Dockerfile").write_text("FROM scratch\nCOPY . /\n")
        subprocess.run(
            [
                "docker",
                "buildx",
                "build",
                "--network=none",
                "--output",
                f"type=local,dest={output}",
                ".",
            ],
            cwd=self.context,
            check=True,
            timeout=60,
        )
        copied = {name for name in REQUIRED | PRIVATE if (output / name).is_file()}
        self.assertEqual(copied, REQUIRED)
