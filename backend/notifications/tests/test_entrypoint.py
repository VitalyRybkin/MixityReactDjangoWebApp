"""Exercise the shared image entrypoint with only stub commands on PATH."""

import os
import subprocess
from pathlib import Path

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"
MIGRATE = "manage.py migrate --noinput"
SEED = "manage.py seed_data --allow-non-debug"
COLLECT = "manage.py collectstatic --noinput"


def run_entrypoint(tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    stubs = {
        "python": 'echo "$*" >> calls\nexit "${PYTHON_EXIT:-0}"',
        # Check that exec preserves the parent PID and argument boundaries.
        "server": 'printf "%s\\n" "$PPID" "$@" >> calls',
    }
    for name, body in stubs.items():
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o700)
    return subprocess.run(
        ["/bin/sh", ENTRYPOINT, "server", "one argument", "--flag"],
        cwd=tmp_path,
        env={"PATH": str(tmp_path), **env},
        capture_output=True,
        text=True,
        timeout=5,
    )


@pytest.mark.parametrize(
    ("env", "initialization"),
    [
        ({}, [MIGRATE, COLLECT]),
        (
            {"MIXITY_STARTUP_MODE": "backend", "DJANGO_SEED_DATA": "True"},
            [MIGRATE, SEED, COLLECT],
        ),
        ({"MIXITY_STARTUP_MODE": "daphne", "DJANGO_SEED_DATA": "True"}, []),
    ],
)
def test_startup(
    tmp_path: Path, env: dict[str, str], initialization: list[str]
) -> None:
    result = run_entrypoint(tmp_path, **env)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "calls").read_text().splitlines() == [
        *initialization,
        str(os.getpid()),
        "one argument",
        "--flag",
    ]


@pytest.mark.parametrize("mode", ["", "daphen"])
def test_invalid_mode(tmp_path: Path, mode: str) -> None:
    result = run_entrypoint(tmp_path, MIXITY_STARTUP_MODE=mode)
    assert result.returncode != 0
    assert "MIXITY_STARTUP_MODE" in result.stderr
    assert not (tmp_path / "calls").exists()


def test_migration_failure_stops_startup(tmp_path: Path) -> None:
    result = run_entrypoint(tmp_path, PYTHON_EXIT="7", DJANGO_SEED_DATA="1")
    assert result.returncode == 7
    assert (tmp_path / "calls").read_text().splitlines() == [MIGRATE]
