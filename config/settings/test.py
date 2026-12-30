"""Test settings: PostgreSQL from env, in-memory cache.

  POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5433 POSTGRES_PASSWORD=... \
  DJANGO_SETTINGS_MODULE=config.settings.test python manage.py test apps
"""

from .base import *  # noqa: F401, F403

SECRET_KEY = "test-secret-key-only-for-the-test-suite-0123456789"
ALLOWED_HOSTS = ["testserver", "localhost"]

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "endlessh-tests",
    }
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# No collectstatic manifest in tests
STORAGES = {
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
