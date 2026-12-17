import os
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent

ENV_FILE = Path(
    os.getenv(
        "ENV_FILE",
        str(BASE_DIR / "credentials" / ".env"),
    )
)


class Settings(BaseSettings):
    """Load runtime settings from environment variables and the configured dotenv file."""

    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: str
    DB_HOST: str
    DB_PORT: int = 5432

    DB_SSL_MODE: str | None = None
    DB_SSL_ROOT_CERT: str | None = None

    MIXITY_STARTUP_MODE: Literal["backend", "daphne"] = "backend"
    # libpq uses a two-second minimum for connect_timeout.
    DAPHNE_DB_CONNECT_TIMEOUT: int = Field(default=2, ge=2, le=10)
    DAPHNE_DB_STATEMENT_TIMEOUT_MS: int = Field(default=2000, ge=2, le=10_000)
    DAPHNE_DB_LOCK_TIMEOUT_MS: int = Field(default=500, ge=1, lt=10_000)

    DJANGO_DEBUG: bool = True
    DJANGO_SEED_DATA: bool = True
    DJANGO_SECRET_KEY: str
    DJANGO_ALLOWED_HOSTS: str = ""
    DJANGO_CSRF_TRUSTED_ORIGINS: str = ""

    NOTIFICATIONS_REDIS_URL: str = "redis://127.0.0.1:6379/0"
    NOTIFICATIONS_REDIS_PREFIX: str = "mixity"
    NOTIFICATIONS_WS_ORIGINS: str | None = None

    SECURE_HSTS_INCLUDE_SUBDOMAINS: bool = False
    SECURE_HSTS_PRELOAD: bool = False

    CLAMAV_ENABLED: bool = False
    CLAMAV_HOST: str = "clamav"
    CLAMAV_PORT: int = 3310
    CLAMAV_TIMEOUT: int = 10

    VITE_API_URL: str = "/api"

    SEED_USERS_FILE: str | None = None

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("DAPHNE_DB_LOCK_TIMEOUT_MS")
    @classmethod
    def validate_lock_timeout(cls, value: int, info: ValidationInfo) -> int:
        statement_timeout = info.data.get("DAPHNE_DB_STATEMENT_TIMEOUT_MS")
        if statement_timeout is not None and value >= statement_timeout:
            raise ValueError("must be shorter than DAPHNE_DB_STATEMENT_TIMEOUT_MS")
        return value

    @property
    def allowed_hosts(self) -> list[str]:
        """Return the nonempty host names configured for Django."""
        return [
            host.strip()
            for host in self.DJANGO_ALLOWED_HOSTS.split(",")
            if host.strip()
        ]

    @property
    def csrf_trusted_origins(self) -> list[str]:
        """Return the nonempty origins trusted for CSRF checks."""
        return [
            origin.strip()
            for origin in self.DJANGO_CSRF_TRUSTED_ORIGINS.split(",")
            if origin.strip()
        ]


project_settings = Settings()  # type: ignore[call-arg]
