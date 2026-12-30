# Endlessh Fisher - Multi-Stage Dockerfile

# Stage 1: Build Dependencies
FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS builder

WORKDIR /app

RUN apt-get update && apt-get install -y \
    gcc \
    python3-dev \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install strictly from uv.lock (7-day exclude-newer gate, hash-checked, no resolution at build time).
COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN UV_PYTHON_DOWNLOADS=never uv export --frozen --no-dev --no-emit-project --format requirements-txt -o /tmp/requirements.lock.txt \
    && pip install --no-cache-dir --user --require-hashes --no-deps -r /tmp/requirements.lock.txt \
    && rm /tmp/requirements.lock.txt

# Stage 2: Production Image
FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS production

WORKDIR /app

# apt-get upgrade pulls latest Debian patches before installing runtime
# dependencies — addresses base-image patch lag for libssl/openssl/gnutls.
# CACHEBUST wird vom CI mit dem Image-Tag gefuellt, damit dieser Layer NIE aus
# dem Build-Cache kommt. Ohne das laeuft `apt-get upgrade` genau dann nicht, wenn
# Debian gerade einen neuen Fix veroeffentlicht hat - der Layer gilt als
# unveraendert und Docker nimmt das alte Ergebnis. ARG gilt pro Stage.
# Lesson 2026-09-02: CVE-2026-63073 + CVE-2026-75803 (beide Critical) blieben
# so in den Empire-Images, obwohl openssl 3.5.7-1~deb13u2 in Debian-Security lag.
ARG CACHEBUST=dev
RUN echo "cachebust=${CACHEBUST}" >/dev/null \
    && apt-get update && apt-get upgrade -y && apt-get install -y \
    postgresql-client \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN addgroup --gid 1001 appuser && \
    adduser --disabled-password --gecos "" --uid 1001 --gid 1001 appuser

# Copy Python packages from builder
COPY --from=builder --chown=appuser:appuser /root/.local /home/appuser/.local
ENV PATH=/home/appuser/.local/bin:$PATH

# Copy application code
COPY --chown=appuser:appuser . .

# Create directories
RUN mkdir -p /app/static-collected /app/logs && \
    chown -R appuser:appuser /app

USER appuser

# Collect static files
# Build-time values only (production settings refuse placeholders/short keys);
# the real SECRET_KEY/ADMIN_URL come from the runtime environment. No "|| true":
# a failed collectstatic must fail the build, not ship an image without static files.
RUN DJANGO_SETTINGS_MODULE=config.settings.production \
    SECRET_KEY=build-only-collectstatic-key-never-used-at-runtime \
    ADMIN_URL=build-only-admin/ \
    POSTGRES_HOST=localhost \
    python manage.py collectstatic --noinput

# Cleanup
RUN find /app -name "*.pyc" -delete && \
    find /app -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

# Entrypoint handles migrate + seed + setup_servers for web processes
RUN chmod +x /app/entrypoint.sh

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -f http://localhost:8000/api/v1/health/ || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "2", \
     "--worker-class", "gthread", "--worker-tmp-dir", "/dev/shm", \
     "--log-file", "-", "--access-logfile", "-", "--error-logfile", "-", \
     "config.wsgi:application"]

# Stage 3: Development Image
FROM production AS development

USER root
RUN pip install --no-cache-dir django-debug-toolbar ipython
USER appuser

CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
