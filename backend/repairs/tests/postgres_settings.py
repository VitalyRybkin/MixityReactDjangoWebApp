"""Opt-in PostgreSQL settings for the Repairs integration tests."""

from app_settings import project_settings
from backend.settings import *  # noqa: F401,F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": project_settings.DB_NAME,
        "USER": project_settings.DB_USER,
        "PASSWORD": project_settings.DB_PASSWORD,
        "HOST": project_settings.DB_HOST,
        "PORT": project_settings.DB_PORT,
        "OPTIONS": {
            "sslmode": project_settings.DB_SSL_MODE,
            "sslrootcert": project_settings.DB_SSL_ROOT_CERT,
        },
    }
}
