"""Strict checks loaded only by make test-notifications-integration."""

import pytest
from django.db import connection
from pytest_django import DjangoDbBlocker


@pytest.fixture(scope="session", autouse=True)
def verify_postgresql_17(
    django_db_setup: None, django_db_blocker: DjangoDbBlocker
) -> None:
    if connection.vendor != "postgresql":
        pytest.exit(f"Expected PostgreSQL, got {connection.vendor}", returncode=1)
    with django_db_blocker.unblock(), connection.cursor() as cursor:
        cursor.execute("SHOW server_version_num")
        version = int(cursor.fetchone()[0])
    if version // 10000 != 17:
        pytest.exit(
            f"Expected PostgreSQL 17, got server version {version}", returncode=1
        )
    print(f"Django test database verified: PostgreSQL {version}")


def pytest_collectreport(report: pytest.CollectReport) -> None:
    if report.skipped:
        pytest.exit(f"Integration collection skipped: {report.nodeid}", returncode=1)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.skipped:
        pytest.exit(f"Integration test skipped: {report.nodeid}", returncode=1)
