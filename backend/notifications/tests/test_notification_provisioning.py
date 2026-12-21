"""Use an isolated copy of the provisioning workflow and a fake Bitwarden CLI."""

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[3]
PASSWORD = """Synthetic! /:@$HOME%20?&=+\\'#"кириллица"""
FIELDS = {
    "REDIS_PASSWORD": PASSWORD,
    "NOTIFICATIONS_REDIS_PREFIX": "mixity_prod",
    "NOTIFICATIONS_WS_ORIGINS": "https://app.mixity.ru",
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    scripts = tmp_path / "backend/scripts"
    scripts.mkdir(parents=True)
    for name in ("generate-docker-env.sh", "generate_notifications_env.py"):
        shutil.copy(ROOT / "backend/scripts" / name, scripts)
    # No vault, no inherited session, no command-line credentials.
    bw = tmp_path / "bw"
    bw.write_text("""#!/bin/sh
set -eu
test "$BW_SESSION" = mock-session
case "$*" in
    sync) exit 0 ;;
    'get item mixity-notifications-prod') cat item.json ;;
    *) exit 1 ;;
esac
""")
    bw.chmod(0o700)
    return tmp_path


def provision(project: Path, fields: dict[str, str]) -> int:
    item = {"fields": [{"name": k, "value": v} for k, v in fields.items()]}
    (project / "item.json").write_text(json.dumps(item))
    result = subprocess.run(
        [sys.executable, "backend/scripts/generate_notifications_env.py"],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=10,
        env={
            "PATH": f"{project}:{os.environ['PATH']}",
            "BW_SESSION": "mock-session",
        },
    )
    assert "Synthetic" not in result.stdout + result.stderr
    assert "mock-session" not in result.stdout + result.stderr
    return result.returncode


def test_private_files_and_url_encoding(project: Path) -> None:
    assert provision(project, FIELDS) == 0
    private = project / "backend/credentials/notifications"
    assert stat.S_IMODE(private.stat().st_mode) == 0o700
    assert {p.name for p in private.iterdir()} == {"redis_password", "app.env"}
    for path in private.iterdir():
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    raw = (private / "redis_password").read_text()
    assert raw == PASSWORD
    env = (private / "app.env").read_text().splitlines()
    assert len(env) == 3
    url = urlsplit(env[0].split("=", 1)[1].strip("'"))
    assert (url.scheme, url.hostname, url.port, url.path) == (
        "redis",
        "redis",
        6379,
        "/0",
    )
    assert url.password and unquote(url.password) == raw
    assert "$" not in env[0]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("REDIS_PASSWORD", ""),
        ("REDIS_PASSWORD", "short"),
        ("REDIS_PASSWORD", PASSWORD + "\n"),
        ("NOTIFICATIONS_REDIS_PREFIX", "wrong"),
        ("NOTIFICATIONS_WS_ORIGINS", "*"),
    ],
)
def test_invalid_item_preserves_previous_files(
    project: Path, field: str, value: str
) -> None:
    private = project / "backend/credentials/notifications"
    private.mkdir(parents=True)
    for name in ("redis_password", "app.env"):
        (private / name).write_text("previous")
    assert provision(project, {**FIELDS, field: value}) != 0
    for name in ("redis_password", "app.env"):
        assert (private / name).read_text() == "previous"


def test_compose_topology_and_secret_isolation(project: Path) -> None:
    if (
        not shutil.which("docker")
        or subprocess.run(
            ["docker", "compose", "version"], capture_output=True
        ).returncode
    ):
        pytest.skip("Compose CLI required for static validation")
    assert provision(project, FIELDS) == 0
    shutil.copy(ROOT / "docker-compose.yml", project)
    (project / "backend/.env.docker").write_text(
        "DB_HOST=db\nDJANGO_SECRET_KEY=synthetic\n"
    )
    # Keep expanded synthetic configuration out of the test output.
    result = subprocess.run(
        ["docker", "compose", "-p", "mixity-test", "config", "--format", "json"],
        cwd=project,
        env={
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
            "MIXITY_BACKEND_TAG": "test-tag",
            "MIXITY_FRONTEND_TAG": "test-tag",
        },
        check=True,
        capture_output=True,
        timeout=15,
    )
    config = json.loads(result.stdout)
    services = config["services"]
    backend, daphne, redis = (services[name] for name in ("backend", "daphne", "redis"))
    assert backend["image"] == daphne["image"] == "mixity-backend:test-tag"
    assert services["frontend"]["image"] == "mixity-frontend:test-tag"
    assert "build" in backend and "build" not in daphne
    assert backend["environment"]["MIXITY_STARTUP_MODE"] == "backend"
    assert daphne["environment"]["MIXITY_STARTUP_MODE"] == "daphne"
    assert not daphne.get("volumes") and not redis.get("volumes")
    assert not daphne.get("ports") and not redis.get("ports")
    assert set(backend["depends_on"]) == {"db", "clamav"}
    assert set(services["frontend"]["depends_on"]) == {"backend"}
    assert set(daphne["depends_on"]) == {"db", "redis", "backend"}
    assert all(
        v["condition"] == "service_healthy" for v in daphne["depends_on"].values()
    )
    assert config["networks"]["notification_network"]["internal"]
    assert set(redis["networks"]) == {"notification_network"}
    assert (
        set(backend["networks"])
        == set(daphne["networks"])
        == {"mixity_network", "notification_network"}
    )
    assert redis["secrets"][0]["source"] == "redis_password"
    assert set(redis["environment"]) == {"REDIS_MAXMEMORY"}
    for name, service in services.items():
        env = service.get("environment", {})
        if name in {"backend", "daphne"}:
            url = urlsplit(env["NOTIFICATIONS_REDIS_URL"])
            assert url.password and unquote(url.password) == PASSWORD
            assert env["NOTIFICATIONS_REDIS_PREFIX"] == "mixity_prod"
            assert env["NOTIFICATIONS_WS_ORIGINS"] == FIELDS["NOTIFICATIONS_WS_ORIGINS"]
            assert env["DB_HOST"] == "db"
            assert env["DJANGO_SECRET_KEY"] == "synthetic"
        else:
            assert not any(key.startswith("NOTIFICATIONS_") for key in env)
    assert set(config["volumes"]) == {
        "postgres_data",
        "django_media",
        "django_static",
        "clamav_db",
    }
