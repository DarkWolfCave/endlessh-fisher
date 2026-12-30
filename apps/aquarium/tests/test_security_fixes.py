"""Aquarium fixes from the security-kit audit 2026-12-24 (#93 #94 #96 #97 #98)."""

import hashlib
import importlib
from datetime import timedelta
from unittest import mock

from django.apps import apps as django_apps
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.achievements.models import Achievement, AchievementCategory
from apps.aquarium import treasure_service
from apps.aquarium.ip_rehash import rehash_caught_bots
from apps.aquarium.models import CaughtBot, FishSpecies, Server
from apps.aquarium.services import check_rare_fish_alerts
from apps.core.security import hash_ip

POND = {"fish": [], "total_active": 0, "last_updated": "2026-01-01T00:00:00+00:00"}


def _clock(ts: float):
    """Fake clock for treasure_service only (the cache keeps real time)."""
    fake = mock.Mock()
    fake.time.return_value = ts
    return mock.patch("apps.aquarium.treasure_service.time", fake)


def _bot(server, ip, fp, **kw):
    now = timezone.now()
    return CaughtBot.objects.create(
        server=server, ip_address=ip, ip_hash=kw.pop("ip_hash", hash_ip(ip)),
        first_seen=now, last_seen=now, influx_fingerprint=fp, **kw,
    )


class PondActivityTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_one_sample_per_window(self):
        for _ in range(50):
            treasure_service.record_pond_activity(3)
        data = cache.get(treasure_service._ACTIVITY_KEY)
        self.assertEqual(data["total"], 1)
        self.assertEqual(len(data["ring"]), 1)

    def test_next_window_adds_sample(self):
        with _clock(1_000_000.0):
            treasure_service.record_pond_activity(1)
        with _clock(1_000_020.0):
            treasure_service.record_pond_activity(2)
        data = cache.get(treasure_service._ACTIVITY_KEY)
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["buckets"], {"1": 1, "2": 1})

    def test_hard_cap(self):
        with mock.patch.object(treasure_service, "_ACTIVITY_MAX_SAMPLES", 3):
            for i in range(6):
                with _clock(2_000_000.0 + i * 20):
                    treasure_service.record_pond_activity(i)
        data = cache.get(treasure_service._ACTIVITY_KEY)
        self.assertEqual(len(data["ring"]), 3)
        self.assertEqual(data["total"], 3)
        self.assertEqual(sum(data["buckets"].values()), 3)
        self.assertEqual([v for _, v in data["ring"]], [3, 4, 5])


class IpHashTests(TestCase):
    def setUp(self):
        self.server = Server.objects.create(slug="s", name="S", host_identifier="hp-1")

    def test_rehash_from_plain_sha256_keeps_unique_counts(self):
        ips = ["203.0.113.1", "203.0.113.2", "203.0.113.1", "2001:db8::1"]
        for i, ip in enumerate(ips):
            _bot(self.server, ip, f"hp-1:{i}", ip_hash=hashlib.sha256(ip.encode()).hexdigest())
        before = CaughtBot.objects.values("ip_hash").distinct().count()

        changed = rehash_caught_bots(CaughtBot, hash_ip)

        self.assertEqual(changed, 4)
        self.assertEqual(CaughtBot.objects.values("ip_hash").distinct().count(), before)
        for bot in CaughtBot.objects.all():
            self.assertEqual(bot.ip_hash, hash_ip(bot.ip_address))
        self.assertEqual(rehash_caught_bots(CaughtBot, hash_ip), 0)  # idempotent

    def test_migration_0009_forwards_and_backwards(self):
        _bot(self.server, "203.0.113.9", "hp-1:x",
             ip_hash=hashlib.sha256(b"203.0.113.9").hexdigest())
        mig = importlib.import_module("apps.aquarium.migrations.0009_rehash_ip_with_hmac")
        mig.forwards(django_apps, None)
        self.assertEqual(CaughtBot.objects.get().ip_hash, hash_ip("203.0.113.9"))
        mig.backwards(django_apps, None)
        self.assertEqual(CaughtBot.objects.get().ip_hash,
                         hashlib.sha256(b"203.0.113.9").hexdigest())

    def test_sync_writes_keyed_hash(self):
        from apps.collector.tasks import _hash_ip
        self.assertEqual(_hash_ip("203.0.113.5"), hash_ip("203.0.113.5"))


@mock.patch("apps.core.context_processors.get_cached_stats", return_value={})
@mock.patch("apps.core.context_processors._get_active_traps", return_value=0)
class ApiExposureTests(TestCase):
    def setUp(self):
        cache.clear()
        self.active = Server.objects.create(slug="on", name="On", host_identifier="secret-host")
        self.inactive = Server.objects.create(
            slug="off", name="Off", host_identifier="old-host", is_active=False
        )
        species = FishSpecies.objects.create(
            slug="t-sp", name="T", name_de="T", min_trapped_seconds=0, rarity="common"
        )
        _bot(self.active, "203.0.113.3", "secret-host:203.0.113.3", species=species)

    def test_catches_without_ip_hash(self, *_):
        data = self.client.get("/api/v1/catches/").json()
        self.assertNotIn("ip_hash", data["results"][0])

    def test_servers_without_host_identifier(self, *_):
        body = self.client.get("/api/v1/servers/").content.decode()
        self.assertNotIn("secret-host", body)
        self.assertNotIn("host_identifier", body)

    def test_inactive_server_detail_hidden(self, *_):
        self.assertEqual(self.client.get("/api/v1/servers/off/").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/servers/on/").status_code, 200)

    def test_bad_int_params_do_not_500(self, *_):
        self.assertEqual(self.client.get("/api/v1/catches/latest/?limit=abc").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/stats/daily/?days=-5").status_code, 200)

    def test_dashboard_stats_cached(self, *_):
        self.client.get("/api/v1/dashboard/")
        with self.assertNumQueries(0):
            self.assertEqual(self.client.get("/api/v1/dashboard/").json()["total_catches"], 1)


@mock.patch("apps.core.context_processors.get_cached_stats", return_value={})
@mock.patch("apps.core.context_processors._get_active_traps", return_value=0)
class SecretAchievementTests(TestCase):
    def setUp(self):
        cache.clear()
        cat = AchievementCategory.objects.create(slug="c", name="C", name_de="C")
        Achievement.objects.create(
            slug="hidden-one", category=cat, name="Hidden Thing", name_de="Verstecktes Ding",
            description="Do the secret", description_de="Mach das Geheime",
            metric="total_catches", threshold=1, rarity="epic", is_secret=True,
        )

    def test_api_masks_locked_secret(self, *_):
        body = self.client.get("/api/v1/achievements/").content.decode()
        self.assertNotIn("Verstecktes Ding", body)
        self.assertNotIn("Mach das Geheime", body)
        self.assertNotIn("hidden-one", body)

    def test_detail_masks_locked_secret(self, *_):
        cache.set("endlessh:live_pond", POND, 300)
        body = self.client.get("/achievements/hidden-one/").content.decode()
        self.assertNotIn("Verstecktes Ding", body)
        self.assertNotIn("Mach das Geheime", body)

    def test_ack_with_admin_session(self, *_):
        from django.contrib.auth import get_user_model
        admin = get_user_model().objects.create_superuser("boss", "", "right-pass-123")
        self.client.force_login(admin)
        resp = self.client.post("/api/v1/achievements/ack/", {"slug": "hidden-one"},
                                content_type="application/json")
        self.assertEqual(resp.status_code, 200)

    def test_basic_auth_not_accepted(self, *_):
        import base64
        from django.contrib.auth import get_user_model
        get_user_model().objects.create_superuser("boss", "", "right-pass-123")
        token = base64.b64encode(b"boss:right-pass-123").decode()
        resp = self.client.post("/api/v1/achievements/ack/", {"slug": "hidden-one"},
                                content_type="application/json",
                                HTTP_AUTHORIZATION=f"Basic {token}")
        self.assertIn(resp.status_code, (401, 403))

    def test_ack_requires_admin(self, *_):
        resp = self.client.post("/api/v1/achievements/ack/", {"slug": "hidden-one"},
                                content_type="application/json")
        self.assertIn(resp.status_code, (401, 403))


@override_settings(SHOW_REAL_IP=True)
class IpLookupTests(TestCase):
    def setUp(self):
        cache.clear()
        cache.set("endlessh:live_pond", POND, 300)
        server = Server.objects.create(slug="s", name="S", host_identifier="hp")
        _bot(server, "8.8.4.4", "hp:8.8.4.4")

    def _get(self, ip):
        return self.client.get("/htmx/ip-lookup/", {"ip": ip})

    @mock.patch("apps.aquarium.ip_lookup_service.lookup_ip")
    def test_scope_id_refused(self, lookup):
        resp = self._get("2606:4700::1%x&maxAgeInDays=1")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["error"], "invalid_ip")
        lookup.assert_not_called()

    @mock.patch("apps.aquarium.ip_lookup_service.lookup_ip")
    def test_unknown_ip_refused(self, lookup):
        self.assertEqual(self._get("1.1.1.1").context["error"], "invalid_ip")
        lookup.assert_not_called()

    @mock.patch("apps.aquarium.ip_lookup_service.lookup_ip",
                return_value={"ip": "8.8.4.4", "error": "x"})
    def test_known_ip_and_per_client_limit(self, lookup):
        for _ in range(10):
            self._get("8.8.4.4")
        self.assertEqual(lookup.call_count, 10)
        self.assertEqual(self._get("8.8.4.4").context["error"], "rate_limited")

    def test_lookup_service_encodes_and_clamps(self):
        from apps.aquarium import ip_lookup_service as svc
        self.assertFalse(svc._is_public_ip("2606:4700::1%x"))
        self.assertEqual(svc._as_percent("250"), 100)
        self.assertEqual(svc._as_percent("evil"), 0)
        with override_settings(ABUSEIPDB_API_KEY="k"), \
                mock.patch("urllib.request.urlopen", side_effect=OSError) as op:
            svc._fetch_abuseipdb("2606:4700::1")
        self.assertIn("ipAddress=2606%3A4700%3A%3A1&", op.call_args[0][0].full_url)


class TreasureAndAlertTests(TestCase):
    def setUp(self):
        cache.clear()
        cache.set("endlessh:live_pond", POND, 300)

    def test_invalid_treasure_id_rejected(self):
        self.assertIsNone(treasure_service.collect_treasure("<script>"))
        self.assertIsNone(treasure_service.collect_treasure("a" * 64))
        cache.set(treasure_service._CACHE_KEY, [{"id": "<b>x</b>"}], 30)
        self.assertIsNone(treasure_service.collect_treasure("<b>x</b>"))

    def test_rare_alert_not_consumed_without_htmx(self):
        species = FishSpecies.objects.create(
            slug="kraken-t", name="K", name_de="K", min_trapped_seconds=999_999,
            rarity="mythic",
        )
        server = Server.objects.create(slug="s2", name="S2", host_identifier="hp2")
        _bot(server, "203.0.113.50", "hp2:x", species=species,
             trapped_seconds=1_000_000)
        CaughtBot.objects.update(first_seen=timezone.now() - timedelta(minutes=1))

        self.assertEqual(len(check_rare_fish_alerts(mark_seen=False)), 1)
        self.assertEqual(len(check_rare_fish_alerts(mark_seen=False)), 1)  # still pending
        self.client.get("/htmx/rare-alert/")  # crawler, no HX-Request
        self.assertEqual(len(check_rare_fish_alerts(mark_seen=False)), 1)
        self.client.get("/htmx/rare-alert/", HTTP_HX_REQUEST="true")
        self.assertEqual(len(check_rare_fish_alerts(mark_seen=False)), 0)


@mock.patch("apps.core.context_processors.get_cached_stats", return_value={})
@mock.patch("apps.core.context_processors._get_active_traps", return_value=0)
class SchatzkammerTests(TestCase):
    def test_renders_with_bounded_queries(self, *_):
        cache.clear()
        with self.assertNumQueries(12):  # was 11 + one per recent collection
            self.assertEqual(self.client.get("/schatzkammer/").status_code, 200)
