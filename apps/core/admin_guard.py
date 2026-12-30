"""Brute-force guard for the Django admin login (no extra dependency).

Failed logins are counted per client IP in the cache (signals.py). After
ADMIN_LOGIN_MAX_FAILURES failures within ADMIN_LOGIN_LOCKOUT_SECONDS, further
login POSTs from that IP get HTTP 429 without the password being checked,
until the window has passed. A successful login clears the counter.
"""

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.urls import NoReverseMatch, reverse

from .security import client_ip, hash_ip
from .security_events import security_event


def _key(ip: str) -> str:
    return f"endlessh:admin_login_fail:{hash_ip(ip)[:24]}"


def _window() -> int:
    return int(getattr(settings, "ADMIN_LOGIN_LOCKOUT_SECONDS", 900))


def _max_failures() -> int:
    return int(getattr(settings, "ADMIN_LOGIN_MAX_FAILURES", 5))


def register_failure(ip: str) -> int:
    key = _key(ip)
    cache.add(key, 0, _window())
    try:
        return cache.incr(key)
    except ValueError:
        cache.add(key, 1, _window())
        return 1


def clear_failures(ip: str) -> None:
    cache.delete(_key(ip))


def is_locked(ip: str) -> bool:
    return (cache.get(_key(ip)) or 0) >= _max_failures()


class AdminLoginGuardMiddleware:
    """Answers 429 to admin login POSTs from an IP with too many failures."""

    def __init__(self, get_response):
        self.get_response = get_response
        self._login_path = None

    def _path(self):
        if self._login_path is None:
            try:
                self._login_path = reverse("admin:login")
            except NoReverseMatch:
                self._login_path = ""
        return self._login_path

    def __call__(self, request):
        if request.method == "POST" and self._path() and request.path == self._path():
            ip = client_ip(request)
            if ip and is_locked(ip):
                security_event(
                    "auth.login.failure",
                    ip=ip,
                    detail={"reason": "locked", "known_account": None},
                )
                response = HttpResponse(
                    "Too many failed logins. Try again later.",
                    status=429,
                    content_type="text/plain",
                )
                response["Retry-After"] = str(_window())
                return response
        return self.get_response(request)
