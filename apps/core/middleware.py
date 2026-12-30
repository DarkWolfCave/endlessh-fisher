"""Per-client request rate limit for anonymous visitors.

Every page polls a handful of HTMX partials (about 20 requests per minute per
open tab), so the read limit is generous; it only stops floods that would tie
up the few gunicorn threads. State-changing requests (POST etc.) get a much
tighter limit. Logged-in staff are not limited. Limits are per client IP
(see apps.core.security.client_ip and TRUSTED_PROXIES).
"""

from django.conf import settings
from django.http import HttpResponse

from .security import client_ip, rate_limited

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_EXEMPT_PREFIXES = ("/api/v1/health/",)


class RateLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if self._limited(request):
            response = HttpResponse(
                "Too many requests. Slow down.", status=429, content_type="text/plain"
            )
            response["Retry-After"] = "60"
            return response
        return self.get_response(request)

    def _limited(self, request) -> bool:
        if not getattr(settings, "RATE_LIMIT_ENABLED", True):
            return False
        if request.path.startswith(_EXEMPT_PREFIXES):
            return False
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and user.is_staff:
            return False
        ip = client_ip(request)
        if not ip:
            return False
        if request.method in _SAFE_METHODS:
            return rate_limited("read", ip, settings.RATE_LIMIT_READ_PER_MINUTE, 60)
        return rate_limited("write", ip, settings.RATE_LIMIT_WRITE_PER_MINUTE, 60)
