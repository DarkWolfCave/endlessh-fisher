"""
Production settings for Endlessh Fisher project.
"""

import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401, F403

DEBUG = False

# Placeholders from .env.example / old defaults that must never run in production.
_PLACEHOLDER_KEYS = {
    "",
    "insecure-dev-key-change-in-production",
    "change-me-to-a-random-string",
    "dev-secret-key-not-for-production",
}


def _require_secret_key() -> str:
    """Fail fast instead of signing sessions/CSRF with a known key."""
    key = os.environ.get("SECRET_KEY", "")
    if key in _PLACEHOLDER_KEYS or len(key) < 32:
        raise ImproperlyConfigured(
            "SECRET_KEY must be set to a random value of at least 32 characters, e.g. "
            "python -c \"import secrets; print(secrets.token_urlsafe(50))\""
        )
    return key


def _require_admin_url() -> str:
    """The admin must live on a non-guessable path ending in '/'."""
    url = os.environ.get("ADMIN_URL", "")
    if not url or url in ("admin/", "/", "your-secret-admin-path/") or not url.endswith("/"):
        raise ImproperlyConfigured(
            "ADMIN_URL must be set to a random path ending in '/', e.g. 'x8f2k9admin/'"
        )
    return url.lstrip("/")


SECRET_KEY = _require_secret_key()

ALLOWED_HOSTS = os.environ.get("ALLOWED_HOSTS", "").split(",")

# Security settings for reverse proxy
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True

# TLS: auto-detect from TRAEFIK_TLS env var (default: true)
_USE_TLS = os.environ.get("TRAEFIK_TLS", "true").lower() not in ("false", "0", "no")
_SCHEME = "https" if _USE_TLS else "http"

CSRF_TRUSTED_ORIGINS = [
    f"{_SCHEME}://{host.strip()}" for host in ALLOWED_HOSTS
]

# Session & CSRF cookies — secure flag only with TLS
SESSION_COOKIE_SECURE = _USE_TLS
CSRF_COOKIE_SECURE = _USE_TLS
SESSION_COOKIE_HTTPONLY = True

# HSTS (only meaningful with TLS)
SECURE_HSTS_SECONDS = 31536000 if _USE_TLS else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = _USE_TLS
SECURE_HSTS_PRELOAD = _USE_TLS

# Admin URL (obfuscated, required)
ADMIN_URL = _require_admin_url()

# Logging
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "apps.collector": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "celery": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        # Refused (unsigned/forged) cache values, see apps/core/cache_serializer.py
        "apps.core": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
