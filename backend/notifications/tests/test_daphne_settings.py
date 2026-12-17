"""Exercise production database configuration without connecting to a database."""

import os
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app_settings import Settings
from backend.settings import _database_settings


def _settings(**overrides: str) -> Settings:
    env = {
        "DJANGO_SECRET_KEY": "test-key",
        "DB_NAME": "test-db",
        "DB_HOST": "db.invalid",
        "DB_USER": "test-user",
        "DB_PASSWORD": "test-password",
        "DB_SSL_MODE": "verify-full",
        "DB_SSL_ROOT_CERT": "/test/ca.pem",
        **overrides,
    }
    with patch.dict(os.environ, env, clear=True):
        return Settings(_env_file=None)  # type: ignore[call-arg]


def test_backend_and_migrations_keep_existing_postgres_options() -> None:
    default = _database_settings(_settings(), testing=False)
    backend = _settings(
        MIXITY_STARTUP_MODE="backend",
        DAPHNE_DB_CONNECT_TIMEOUT="3",
        DAPHNE_DB_STATEMENT_TIMEOUT_MS="1500",
        DAPHNE_DB_LOCK_TIMEOUT_MS="300",
    )
    assert _database_settings(backend, testing=False) == default
    assert default["OPTIONS"] == {
        "sslmode": "verify-full",
        "sslrootcert": "/test/ca.pem",
        "connect_timeout": 10,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
        "application_name": "django-dev",
    }


@pytest.mark.parametrize(
    ("overrides", "connect", "options"),
    [
        ({}, 2, "-c statement_timeout=2000 -c lock_timeout=500"),
        (
            {
                "DAPHNE_DB_CONNECT_TIMEOUT": "3",
                "DAPHNE_DB_STATEMENT_TIMEOUT_MS": "1500",
                "DAPHNE_DB_LOCK_TIMEOUT_MS": "300",
            },
            3,
            "-c statement_timeout=1500 -c lock_timeout=300",
        ),
    ],
)
def test_daphne_only_changes_session_timeouts(
    overrides: dict[str, str], connect: int, options: str
) -> None:
    config = _settings(MIXITY_STARTUP_MODE="daphne", **overrides)
    expected = _database_settings(_settings(), testing=False)
    expected["OPTIONS"].update(connect_timeout=connect, options=options)
    assert _database_settings(config, testing=False) == expected


def test_daphne_keeps_sqlite_test_settings() -> None:
    config = _settings(MIXITY_STARTUP_MODE="daphne")
    assert _database_settings(config, testing=True) == {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        "OPTIONS": {},
        "CONN_HEALTH_CHECKS": True,
        "CONN_MAX_AGE": 0,
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("MIXITY_STARTUP_MODE", "unknown"),
        ("DAPHNE_DB_CONNECT_TIMEOUT", "1"),
        ("DAPHNE_DB_CONNECT_TIMEOUT", "11"),
        ("DAPHNE_DB_STATEMENT_TIMEOUT_MS", "0"),
        ("DAPHNE_DB_STATEMENT_TIMEOUT_MS", "10001"),
        ("DAPHNE_DB_LOCK_TIMEOUT_MS", "0"),
        ("DAPHNE_DB_LOCK_TIMEOUT_MS", "2000"),
        ("DAPHNE_DB_LOCK_TIMEOUT_MS", "2001"),
        ("DAPHNE_DB_LOCK_TIMEOUT_MS", "100 -c statement_timeout=0"),
    ],
)
def test_invalid_daphne_settings_are_rejected(key: str, value: str) -> None:
    with pytest.raises(ValidationError, match=key):
        _settings(**{"MIXITY_STARTUP_MODE": "daphne", key: value})
