"""endlessh restart must not shrink caught fish (CM TODO #11666)."""

from datetime import timedelta
from unittest import TestCase as PlainTestCase
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from apps.aquarium.models import CaughtBot, Server
from apps.aquarium.services import classify_fish
from apps.collector.counters import keep_highest
from apps.collector.tasks import sync_bot_data


class KeepHighestTests(PlainTestCase):
    def test_new_bot_takes_latest(self):
        self.assertEqual(keep_highest(None, 42.0), 42.0)

    def test_growing_counter_is_taken(self):
        self.assertEqual(keep_highest(100.0, 160.0), 160.0)

    def test_reset_keeps_stored(self):
        self.assertEqual(keep_highest(86_400.0, 30.0), 86_400.0)

    def test_missing_latest_counts_as_zero(self):
        self.assertEqual(keep_highest(None, None), 0)
        self.assertEqual(keep_highest(5, None), 5)


class SyncResetTests(TestCase):
    def setUp(self):
        self.server = Server.objects.create(slug="t", name="t", host_identifier="vps-test")
        self.fp = "vps-test:203.0.113.7"

    def _sync(self, trapped: float, open_count: int):
        conn = {
            "ip": "203.0.113.7", "host": "vps-test", "country": "Germany", "geohash": "u33",
            "local_port": "22", "time": timezone.now(), "open_count": open_count,
        }
        with mock.patch("apps.collector.tasks.query_bot_connections", return_value=[conn]), \
             mock.patch("apps.collector.tasks.query_trapped_times", return_value={self.fp: trapped}), \
             mock.patch("apps.aquarium.challenge_service.evaluate_daily_challenges"):
            sync_bot_data.apply()
        return CaughtBot.objects.get(influx_fingerprint=self.fp)

    def test_counter_reset_does_not_shrink_fish(self):
        before = self._sync(trapped=2 * 86_400.0, open_count=12)
        self.assertEqual(before.trapped_seconds, 2 * 86_400.0)
        first_seen = before.first_seen

        after = self._sync(trapped=45.0, open_count=1)  # endlessh restarted
        self.assertEqual(after.trapped_seconds, 2 * 86_400.0)
        self.assertEqual(after.connection_count, 12)
        self.assertEqual(after.species, classify_fish(2 * 86_400.0))
        self.assertEqual(after.first_seen, first_seen)

    def test_counter_growth_still_updates(self):
        self._sync(trapped=100.0, open_count=1)
        bot = self._sync(trapped=400.0, open_count=3)
        self.assertEqual(bot.trapped_seconds, 400.0)
        self.assertEqual(bot.connection_count, 3)

    def test_first_seen_estimate_unchanged_for_new_bot(self):
        bot = self._sync(trapped=3600.0, open_count=1)
        self.assertAlmostEqual(
            (bot.last_seen - bot.first_seen).total_seconds(), 3600.0, delta=1,
        )
        self.assertLess(bot.first_seen, timezone.now() - timedelta(minutes=59))
