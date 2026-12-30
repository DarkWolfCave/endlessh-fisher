"""
Base settings for Endlessh Fisher project.
Shared between development and production.
"""

import ipaddress
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
# The fallback only serves local development/tests; production.py refuses to
# start without a real value (see _require_secret_key there).
SECRET_KEY = os.environ.get("SECRET_KEY", "insecure-dev-key-change-in-production")

DEBUG = False

ALLOWED_HOSTS = []

# Application definition
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "rest_framework",
    # Local apps
    "apps.core",
    "apps.collector",
    "apps.aquarium",
    "apps.achievements",
    "apps.notifications",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "apps.core.admin_guard.AdminLoginGuardMiddleware",
    "apps.core.middleware.RateLimitMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.game_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Database
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "endlessh_fisher"),
        "USER": os.environ.get("POSTGRES_USER", "endlessh_fisher"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "postgres"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}

# Cache
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": os.environ.get("REDIS_URL", "redis://redis:6379/1"),
        # Pickle with an HMAC tag: a value planted in Redis is never unpickled.
        "OPTIONS": {"serializer": "apps.core.cache_serializer.SignedPickleSerializer"},
    }
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalization
LANGUAGE_CODE = "de-de"
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "static-collected"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# Request body limits: the app only takes tiny form posts (IDs); the admin
# needs a bit more for bulk actions. Django's default is 2.5 MB.
DATA_UPLOAD_MAX_MEMORY_SIZE = 256 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 2000
FILE_UPLOAD_MAX_MEMORY_SIZE = 256 * 1024

# Admin URL (production.py requires a non-default value)
ADMIN_URL = os.environ.get("ADMIN_URL", "admin/")

# Client IP: addresses/CIDRs of the reverse proxies in front of the app,
# comma-separated (e.g. "172.18.0.200/32" or "10.0.0.0/8"). X-Forwarded-For is
# used only for requests coming from one of them. Empty = never trusted, every
# request counts with its socket address (with a proxy in front, all clients
# then share the proxy's rate-limit bucket).
TRUSTED_PROXIES = [
    p.strip() for p in os.environ.get("TRUSTED_PROXIES", "").split(",") if p.strip()
]
for _proxy in TRUSTED_PROXIES:
    try:
        ipaddress.ip_network(_proxy, strict=False)
    except ValueError as exc:
        raise ImproperlyConfigured(f"TRUSTED_PROXIES: invalid address/CIDR {_proxy!r}") from exc

# Per-client rate limits for anonymous visitors (requests per minute).
# One open dashboard tab polls ~20 requests/minute.
RATE_LIMIT_ENABLED = os.environ.get("RATE_LIMIT_ENABLED", "true").lower() in ("true", "1", "yes")
RATE_LIMIT_READ_PER_MINUTE = int(os.environ.get("RATE_LIMIT_READ_PER_MINUTE", "300"))
RATE_LIMIT_WRITE_PER_MINUTE = int(os.environ.get("RATE_LIMIT_WRITE_PER_MINUTE", "30"))

# Admin login brute-force guard (apps/core/admin_guard.py)
ADMIN_LOGIN_MAX_FAILURES = 5
ADMIN_LOGIN_LOCKOUT_SECONDS = 900

# Content Security Policy (Django 6 built-in middleware). No external
# resources are loaded. 'unsafe-inline' is needed for the inline script and
# many inline styles in the templates, 'unsafe-eval' for Alpine.js (standard
# build). The policy still blocks foreign script/style/connect sources,
# plugins, <base> hijacking and framing.
SECURE_CSP = {
    "default-src": ["'self'"],
    "script-src": ["'self'", "'unsafe-inline'", "'unsafe-eval'"],
    "style-src": ["'self'", "'unsafe-inline'"],
    "img-src": ["'self'", "data:"],
    "font-src": ["'self'"],
    "connect-src": ["'self'"],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    "form-action": ["'self'"],
    "frame-ancestors": ["'none'"],
}

# Default primary key field type
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# REST Framework (public API is read-only; anonymous requests are rate
# limited by apps.core.middleware.RateLimitMiddleware)
REST_FRAMEWORK = {
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    # Session only. DRF's default also enables HTTP Basic auth, which would
    # let anyone guess admin passwords via the API, past the admin login
    # guard and without login events. No client of this API uses Basic auth.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
}

# Celery
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://redis:6379/0")
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", "redis://redis:6379/0")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "Europe/Berlin"

# InfluxDB — must be configured via environment variables
INFLUXDB_URL = os.environ.get("INFLUXDB_URL", "")
INFLUXDB_TOKEN = os.environ.get("INFLUXDB_TOKEN", "")
INFLUXDB_ORG = os.environ.get("INFLUXDB_ORG", "")
INFLUXDB_BUCKET = os.environ.get("INFLUXDB_BUCKET", "")

# Game settings
SHOW_REAL_IP = os.environ.get("SHOW_REAL_IP", "false").lower() in ("true", "1", "yes")
GAME_LANGUAGE = os.environ.get("GAME_LANGUAGE", "de").lower()  # "de" or "en"

# IP Intelligence — optional AbuseIPDB API key for threat data
ABUSEIPDB_API_KEY = os.environ.get("ABUSEIPDB_API_KEY", "")
GAME_SCORE_FORMULA = "species_points + log2(trapped_seconds + 1)"
GAME_SYNC_INTERVAL_SECONDS = 300  # 5 minutes
GAME_STATS_AGGREGATE_INTERVAL_SECONDS = 3600  # 1 hour
GAME_ACHIEVEMENT_CHECK_INTERVAL_SECONDS = 600  # 10 minutes
