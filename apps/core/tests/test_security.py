"""Security helpers and middleware (security-kit audit 2026-12-24)."""

import hashlib
import json
import os
import pickle
import subprocess
import sys
from io import StringIO
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from apps.core.cache_serializer import SignedPickleSerializer
from apps.core.security import InputSanitizer, client_ip, hash_ip, rate_limited

POND = {"fish": [], "total_active": 0, "last_updated": "2026-01-01T00:00:00+00:00"}
BASE_DIR = Path(__file__).resolve().parents[3]


class HashIpTests(SimpleTestCase):
    def test_not_plain_sha256(self):
        ip = "203.0.113.7"
        self.assertNotEqual(hash_ip(ip), hashlib.sha256(ip.encode()).hexdigest())
        self.assertEqual(len(hash_ip(ip)), 64)

    def test_deterministic_and_distinct(self):
        self.assertEqual(hash_ip("203.0.113.7"), hash_ip("203.0.113.7"))
        self.assertNotEqual(hash_ip("203.0.113.7"), hash_ip("203.0.113.8"))

    def test_depends_on_secret_key(self):
        before = hash_ip("203.0.113.7")
        with override_settings(SECRET_KEY="another-secret-key-for-this-test-only-0123"):
            self.assertNotEqual(hash_ip("203.0.113.7"), before)
        self.assertEqual(hash_ip("203.0.113.7"), before)


class SanitizeTests(SimpleTestCase):
    def test_strips_tags_and_cuts(self):
        self.assertEqual(InputSanitizer.sanitize_string("<b>hi</b> there", 5), "hi th")

    def test_no_half_tag_after_cut(self):
        # The cut lands inside "<script", which must not survive as text
        out = InputSanitizer.sanitize_string("abc <script>alert(1)</script>", 7)
        self.assertNotIn("<", out)
        out = InputSanitizer.sanitize_string("x" * 10 + "<scr", 14)
        self.assertNotIn("<", out)

    def test_large_input_is_bounded_before_strip_tags(self):
        big = "<a>" * 1_000_000  # 3 MB
        with mock.patch("apps.core.security.strip_tags", wraps=__import__(
            "django.utils.html", fromlist=["strip_tags"]).strip_tags) as st:
            InputSanitizer.sanitize_string(big, 200)
        self.assertLessEqual(len(st.call_args[0][0]), 200 * 4 + 64)

    def test_plain_less_than_kept(self):
        self.assertEqual(InputSanitizer.sanitize_string("a < b", 50), "a < b")


class ClientIpTests(SimpleTestCase):
    PROXY = ["172.18.0.200/32"]

    def setUp(self):
        self.rf = RequestFactory()

    def _req(self, xff, remote):
        return self.rf.get("/", HTTP_X_FORWARDED_FOR=xff, REMOTE_ADDR=remote)

    @override_settings(TRUSTED_PROXIES=[])
    def test_default_never_trusts_header(self):
        self.assertEqual(client_ip(self._req("198.51.100.9", "10.0.0.2")), "10.0.0.2")

    @override_settings(TRUSTED_PROXIES=PROXY)
    def test_direct_client_cannot_forge(self):
        # Direct access (socket peer is not the proxy): forged header ignored
        self.assertEqual(client_ip(self._req("198.51.100.9", "203.0.113.66")), "203.0.113.66")

    @override_settings(TRUSTED_PROXIES=PROXY)
    def test_via_trusted_proxy_takes_rightmost_untrusted(self):
        req = self._req("1.2.3.4, 198.51.100.9", "172.18.0.200")
        self.assertEqual(client_ip(req), "198.51.100.9")  # forged first entry ignored

    @override_settings(TRUSTED_PROXIES=["172.18.0.0/16"])
    def test_chain_of_trusted_proxies_skipped(self):
        req = self._req("198.51.100.9, 172.18.0.7", "172.18.0.200")
        self.assertEqual(client_ip(req), "198.51.100.9")

    @override_settings(TRUSTED_PROXIES=PROXY)
    def test_garbage_header_falls_back(self):
        self.assertEqual(client_ip(self._req("not-an-ip", "172.18.0.200")), "172.18.0.200")

    @override_settings(TRUSTED_PROXIES=PROXY)
    def test_ipv6_client_through_ipv4_proxy(self):
        self.assertEqual(client_ip(self._req("2001:db8::5", "172.18.0.200")), "2001:db8::5")

    def test_invalid_cidr_fails_at_startup(self):
        r = subprocess.run(
            [sys.executable, "-c", "import config.settings.base"],
            cwd=BASE_DIR, env={**os.environ, "TRUSTED_PROXIES": "not-a-net"},
            capture_output=True, text=True,
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("TRUSTED_PROXIES", r.stderr)


class RateLimitHelperTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_limit(self):
        hits = [rate_limited("t", "198.51.100.1", 3, 60) for _ in range(5)]
        self.assertEqual(hits, [False, False, False, True, True])
        self.assertFalse(rate_limited("t", "198.51.100.2", 3, 60))  # per client


class SignedPickleSerializerTests(SimpleTestCase):
    def setUp(self):
        self.s = SignedPickleSerializer()

    def test_roundtrip(self):
        value = {"a": [1, (2.5, 3)], "b": "x"}
        self.assertEqual(self.s.loads(self.s.dumps(value)), value)

    def test_int_stays_raw_for_incr(self):
        self.assertEqual(self.s.dumps(5), 5)
        self.assertEqual(self.s.loads(b"5"), 5)

    def test_unsigned_pickle_is_never_loaded(self):
        class Boom:
            def __reduce__(self):
                return (os.system, ("echo PWNED",))

        payload = pickle.dumps(Boom())
        with mock.patch("os.system") as system:
            self.assertIsNone(self.s.loads(payload))
        system.assert_not_called()

    def test_tampered_value_refused(self):
        data = bytearray(self.s.dumps({"x": 1}))
        data[-2] ^= 0x01
        self.assertIsNone(self.s.loads(bytes(data)))

    def test_other_key_refused(self):
        data = self.s.dumps({"x": 1})
        with override_settings(SECRET_KEY="different-key-different-key-different-key"):
            self.assertIsNone(self.s.loads(data))

    def test_configured_in_settings(self):
        from django.conf import settings
        import importlib

        base = importlib.import_module("config.settings.base")
        self.assertEqual(
            base.CACHES["default"]["OPTIONS"]["serializer"],
            "apps.core.cache_serializer.SignedPickleSerializer",
        )
        self.assertTrue(settings.SECRET_KEY)


def _import_production(env: dict) -> subprocess.CompletedProcess:
    full_env = {k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", "ADMIN_URL")}
    full_env.update(env)
    return subprocess.run(
        [sys.executable, "-c", "import config.settings.production"],
        cwd=BASE_DIR, env=full_env, capture_output=True, text=True,
    )


class ProductionFailFastTests(SimpleTestCase):
    GOOD_KEY = "k" * 50

    def test_missing_secret_key_fails(self):
        r = _import_production({"ADMIN_URL": "x8f2k9admin/"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SECRET_KEY", r.stderr)

    def test_placeholder_secret_key_fails(self):
        r = _import_production(
            {"SECRET_KEY": "change-me-to-a-random-string", "ADMIN_URL": "x8f2k9admin/"}
        )
        self.assertNotEqual(r.returncode, 0)

    def test_default_admin_url_fails(self):
        for url in ("", "admin/", "secret-no-slash"):
            r = _import_production({"SECRET_KEY": self.GOOD_KEY, "ADMIN_URL": url})
            self.assertNotEqual(r.returncode, 0, url)
            self.assertIn("ADMIN_URL", r.stderr)

    def test_valid_config_loads(self):
        r = _import_production({"SECRET_KEY": self.GOOD_KEY, "ADMIN_URL": "x8f2k9admin/"})
        self.assertEqual(r.returncode, 0, r.stderr)


@mock.patch("apps.core.context_processors.get_cached_stats", return_value={})
@mock.patch("apps.core.context_processors._get_active_traps", return_value=0)
class MiddlewareTests(TestCase):
    def setUp(self):
        cache.clear()
        cache.set("endlessh:live_pond", POND, 300)

    @override_settings(RATE_LIMIT_WRITE_PER_MINUTE=3)
    def test_write_rate_limit(self, *_):
        codes = [
            self.client.post("/htmx/collect-treasure/", {"treasure_id": "x"}).status_code
            for _ in range(5)
        ]
        self.assertEqual(codes[-1], 429)
        self.assertNotIn(429, codes[:3])

    @override_settings(RATE_LIMIT_READ_PER_MINUTE=2)
    def test_read_rate_limit_and_health_exempt(self, *_):
        for _ in range(2):
            self.client.get("/api/v1/species/")
        self.assertEqual(self.client.get("/api/v1/species/").status_code, 429)
        self.assertEqual(self.client.get("/api/v1/health/").status_code, 200)

    def test_csp_header(self, *_):
        resp = self.client.get("/api/v1/health/")
        csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("object-src 'none'", csp)

    def test_large_body_rejected(self, *_):
        resp = self.client.post(
            "/htmx/collect-treasure/",
            data="treasure_id=" + "a" * (300 * 1024),
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(resp.status_code, 400)


class AdminLoginGuardTests(TestCase):
    def setUp(self):
        cache.clear()
        cache.set("endlessh:live_pond", POND, 300)
        self.user = get_user_model().objects.create_superuser("boss", "", "right-pass-123")
        from django.urls import reverse

        self.url = reverse("admin:login")

    def _login(self, password, ip="198.51.100.20"):
        return self.client.post(
            self.url, {"username": "boss", "password": password, "next": "/"},
            REMOTE_ADDR=ip,
        )

    def _events(self, out: str) -> list[dict]:
        return [json.loads(line) for line in out.splitlines() if '"type":"security"' in line]

    def test_lockout_after_failures(self):
        with mock.patch("sys.stdout", new_callable=StringIO) as out:
            for _ in range(5):
                self.assertEqual(self._login("wrong").status_code, 200)
            # Locked: even the right password is not checked any more
            self.assertEqual(self._login("right-pass-123").status_code, 429)
            # Another client is not affected
            self.assertEqual(self._login("right-pass-123", ip="198.51.100.21").status_code, 302)
        events = self._events(out.getvalue())
        failures = [e for e in events if e["event"] == "auth.login.failure"]
        self.assertEqual(len(failures), 6)
        self.assertEqual(failures[-1]["detail"]["reason"], "locked")
        self.assertTrue(failures[0]["detail"]["known_account"])
        for e in events:
            self.assertEqual(e["app"], "endlessh-fisher")
            self.assertNotIn("198.51.100.20", json.dumps(e))
            self.assertNotIn("wrong", json.dumps(e))
            self.assertEqual(len(e["ip_hmac"]), 32)

    def test_success_logged_and_clears_counter(self):
        with mock.patch("sys.stdout", new_callable=StringIO) as out:
            for _ in range(4):
                self._login("wrong")
            self.assertEqual(self._login("right-pass-123").status_code, 302)
            self.client.logout()
            self._login("wrong")
            self.assertEqual(self._login("right-pass-123").status_code, 302)  # counter was reset
        names = [e["event"] for e in self._events(out.getvalue())]
        self.assertIn("auth.login.success", names)
        self.assertIn("auth.admin.login", names)

    @override_settings(TRUSTED_PROXIES=["172.18.0.200/32"])
    def test_forged_xff_does_not_bypass_lockout(self):
        for i in range(5):
            self.client.post(self.url, {"username": "boss", "password": "wrong"},
                             REMOTE_ADDR="198.51.100.30",
                             HTTP_X_FORWARDED_FOR=f"203.0.113.{i}")
        resp = self.client.post(self.url, {"username": "boss", "password": "right-pass-123"},
                                REMOTE_ADDR="198.51.100.30",
                                HTTP_X_FORWARDED_FOR="203.0.113.99")
        self.assertEqual(resp.status_code, 429)

    def test_unknown_user_logged_without_username(self):
        with mock.patch("sys.stdout", new_callable=StringIO) as out:
            self.client.post(self.url, {"username": "hunter2-typo", "password": "x"},
                             REMOTE_ADDR="198.51.100.22")
        line = out.getvalue()
        self.assertIn('"known_account":false', line)
        self.assertNotIn("hunter2-typo", line)
