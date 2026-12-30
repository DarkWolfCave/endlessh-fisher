"""
Security events as ONE JSON line on stdout.

Schema (same for every app of the operator, so one log query/alert covers all):
  {"type":"security","event":"<name>","app":"endlessh-fisher","user_id":..,
   "actor_id":..,"ip_hmac":"<hmac>","ts":"<iso>","detail":{...}}

Events here (the Django admin is the only login):
  auth.login.success   any successful admin login
  auth.login.failure   wrong credentials, or blocked by the brute-force guard
                       (detail.reason = "credentials" | "locked")
  auth.admin.login     successful login of a staff/superuser account

Never in the line: usernames typed at the login form, passwords, tokens,
plain IPs. The IP is an HMAC with a sub-key derived from Django's SECRET_KEY
(no extra secret). Same IP -> same value, so "admin login from a new IP"
alerts work, but the IP cannot be read back without the key. Rotating
SECRET_KEY changes every ip_hmac.
"""

import hashlib
import hmac
import json
import sys
from datetime import datetime, timezone
from typing import Any, Optional

from django.conf import settings

APP = "endlessh-fisher"

_ip_key: Optional[tuple[str, bytes]] = None


def ip_hmac(ip: Optional[str]) -> Optional[str]:
    """HMAC-SHA256 of the client IP (first 32 hex chars), None without IP/key."""
    global _ip_key
    if not ip:
        return None
    key = getattr(settings, "SECRET_KEY", "") or ""
    if not key:
        return None  # never a weaker hash
    if _ip_key is None or _ip_key[0] != key:
        _ip_key = (key, hmac.new(key.encode(), b"security-event:ip", hashlib.sha256).digest())
    return hmac.new(_ip_key[1], ip.encode(), hashlib.sha256).hexdigest()[:32]


def security_event(
    event: str,
    user_id: Any = None,
    actor_id: Any = None,
    ip: Optional[str] = None,
    detail: Optional[dict] = None,
) -> None:
    """Write one security event line. Never raises."""
    try:
        line = {
            "type": "security",
            "event": event,
            "app": APP,
            "user_id": str(user_id) if user_id else None,
            "actor_id": str(actor_id) if actor_id else None,
            "ip_hmac": ip_hmac(ip),
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "detail": detail or {},
        }
        sys.stdout.write(json.dumps(line, separators=(",", ":"), default=str) + "\n")
        sys.stdout.flush()
    except Exception:  # noqa: BLE001 - logging must never break a request
        pass
