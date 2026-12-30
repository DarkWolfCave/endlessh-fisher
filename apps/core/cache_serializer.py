"""Signed pickle serializer for Django's Redis cache.

Django's RedisCache stores values as pickle. Whoever can write to Redis could
then plant a pickle payload and run code in the web container on the next
cache read. This serializer prefixes every pickle with an HMAC (key derived
from SECRET_KEY) and refuses to unpickle anything without a valid tag: a
planted value is treated as a cache miss.

Why not JSON: several views cache model instances (species dex, leaderboard,
catch ticker) that templates use with attribute access and model methods.
JSON would turn them into dicts and break those templates.

Integers stay unpickled (like Django's RedisSerializer) so cache.incr() keeps
working atomically; int() on untrusted data is harmless.
"""

import hashlib
import hmac
import logging
import pickle

from django.conf import settings

logger = logging.getLogger(__name__)

_PREFIX = b"s1:"
_MAC_LEN = 64  # hex sha256


class SignedPickleSerializer:
    def __init__(self, protocol=None):
        self.protocol = pickle.HIGHEST_PROTOCOL if protocol is None else protocol

    @staticmethod
    def _key() -> bytes:
        return hmac.new(
            settings.SECRET_KEY.encode(), b"endlessh-fisher:cache", hashlib.sha256
        ).digest()

    def _mac(self, payload: bytes) -> bytes:
        return hmac.new(self._key(), payload, hashlib.sha256).hexdigest().encode()

    def dumps(self, obj):
        if type(obj) is int:
            return obj
        payload = pickle.dumps(obj, self.protocol)
        return _PREFIX + self._mac(payload) + b":" + payload

    def loads(self, data):
        try:
            return int(data)
        except (ValueError, TypeError):
            pass
        if not isinstance(data, (bytes, bytearray)) or not data.startswith(_PREFIX):
            logger.warning("cache: unsigned value refused (treated as miss)")
            return None
        start = len(_PREFIX)
        mac = bytes(data[start:start + _MAC_LEN])
        payload = bytes(data[start + _MAC_LEN + 1:])
        if data[start + _MAC_LEN:start + _MAC_LEN + 1] != b":" or not hmac.compare_digest(
            mac, self._mac(payload)
        ):
            logger.warning("cache: value with bad signature refused (treated as miss)")
            return None
        return pickle.loads(payload)  # noqa: S301 - integrity checked above
