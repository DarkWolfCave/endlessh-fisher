"""Input sanitization, keyed IP hashing, client IP and rate-limit helpers."""

import hashlib
import hmac
import ipaddress
import re
import time

from django.conf import settings
from django.core.cache import cache
from django.utils.html import strip_tags

# Removes a tag fragment left open at the end after a cut ("text <scr").
_OPEN_TAG_TAIL = re.compile(r"<[A-Za-z/!?][^>]*$")

_ip_hash_key: tuple[str, bytes] | None = None


def _ip_key() -> bytes:
    """Sub-key for IP hashing, derived from SECRET_KEY (no extra secret).

    Cached per SECRET_KEY value so tests that override the setting get a
    fresh key.
    """
    global _ip_hash_key
    secret = settings.SECRET_KEY
    if _ip_hash_key is None or _ip_hash_key[0] != secret:
        _ip_hash_key = (
            secret,
            hmac.new(secret.encode(), b"endlessh-fisher:ip-hash", hashlib.sha256).digest(),
        )
    return _ip_hash_key[1]


class InputSanitizer:
    """Sanitize user input to prevent XSS and injection attacks."""

    MAX_NAME_LENGTH = 200
    MAX_DESCRIPTION_LENGTH = 10_000

    @classmethod
    def sanitize_string(cls, value: str, max_length: int = MAX_NAME_LENGTH) -> str:
        """Bound the input first, then strip tags, then cut to max_length.

        strip_tags is costly on large input, so it only ever sees a bounded
        slice. A tag cut open by either slice is removed, so no half tag
        ("<scr") survives.
        """
        if not value:
            return ""
        bounded = str(value)[: max_length * 4 + 64]
        cleaned = _OPEN_TAG_TAIL.sub("", strip_tags(bounded))
        return _OPEN_TAG_TAIL.sub("", cleaned[:max_length])

    @classmethod
    def hash_ip(cls, ip_address: str) -> str:
        """Keyed HMAC-SHA256 of an IP address (64 hex chars).

        A plain SHA-256 of an IPv4 address can be reversed by trying all
        4.3 billion addresses. The HMAC key comes from SECRET_KEY, so the
        hash cannot be reversed without it. Rotating SECRET_KEY changes every
        hash: run ``manage.py rehash_ips`` afterwards.
        """
        return hmac.new(_ip_key(), str(ip_address).encode(), hashlib.sha256).hexdigest()


def hash_ip(ip_address: str) -> str:
    """Shortcut for InputSanitizer.hash_ip."""
    return InputSanitizer.hash_ip(ip_address)


_trusted_cache: tuple[tuple[str, ...], tuple] | None = None


def _trusted_networks() -> tuple:
    """TRUSTED_PROXIES as ip_network objects (parsed once per setting value)."""
    global _trusted_cache
    raw = tuple(getattr(settings, "TRUSTED_PROXIES", ()) or ())
    if _trusted_cache is None or _trusted_cache[0] != raw:
        _trusted_cache = (raw, tuple(ipaddress.ip_network(n, strict=False) for n in raw))
    return _trusted_cache[1]


def _is_trusted(ip, networks) -> bool:
    return any(ip.version == net.version and ip in net for net in networks)


def client_ip(request) -> str:
    """Client IP; X-Forwarded-For counts only when sent by a trusted proxy.

    TRUSTED_PROXIES is a list of addresses/CIDRs of the reverse proxies in
    front of the app. The header is used only if the socket peer
    (REMOTE_ADDR) is one of them; then it is read from the right, skipping
    further trusted proxies, and the first other address is the client.
    Empty list (default) = the header is never trusted, REMOTE_ADDR counts.
    A client that connects directly cannot forge its address this way.
    """
    remote = request.META.get("REMOTE_ADDR", "") or ""
    networks = _trusted_networks()
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if not networks or not xff:
        return remote
    try:
        if not _is_trusted(ipaddress.ip_address(remote), networks):
            return remote
    except ValueError:
        return remote
    for hop in reversed([h.strip() for h in xff.split(",") if h.strip()]):
        try:
            ip = ipaddress.ip_address(hop)
        except ValueError:
            return remote  # malformed chain: do not guess
        if not _is_trusted(ip, networks):
            return str(ip)
    return remote


def rate_limited(scope: str, ident: str, limit: int, window: int) -> bool:
    """Fixed-window counter in the cache. True if this hit exceeds the limit.

    Atomic (cache.add + cache.incr), so parallel requests cannot slip past.
    ``ident`` is hashed before it becomes part of a cache key.
    """
    bucket = int(time.time() // window)
    key = f"endlessh:rl:{scope}:{hash_ip(ident)[:24]}:{bucket}"
    cache.add(key, 0, window + 5)
    try:
        count = cache.incr(key)
    except ValueError:  # key expired between add and incr
        cache.add(key, 1, window + 5)
        count = 1
    return count > limit
