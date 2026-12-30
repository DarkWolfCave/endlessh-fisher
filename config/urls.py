"""URL configuration for Endlessh Fisher."""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

# Validated in production settings (required, non-default, ends with "/").
admin_url = settings.ADMIN_URL

urlpatterns = [
    path(admin_url, admin.site.urls),
    # API endpoints
    path("api/v1/", include("apps.aquarium.api.urls")),
    path("api/v1/achievements/", include("apps.achievements.api.urls")),
    # HTMX partials
    path("htmx/", include("apps.aquarium.urls_htmx")),
    path("htmx/notifications/", include("apps.notifications.urls_htmx")),
    # Template views
    path("", include("apps.aquarium.urls")),
    path("achievements/", include("apps.achievements.urls")),
    path("nachrichten/", include("apps.notifications.urls")),
]
