"""Recompute all stored IP hashes with the current key (run after a SECRET_KEY change)."""

from django.core.cache import cache
from django.core.management.base import BaseCommand

from apps.aquarium.ip_rehash import rehash_caught_bots
from apps.aquarium.models import CaughtBot
from apps.core.security import hash_ip


class Command(BaseCommand):
    help = "Recompute CaughtBot.ip_hash from ip_address with the current SECRET_KEY."

    def handle(self, *args, **options):
        changed = rehash_caught_bots(CaughtBot, hash_ip)
        cache.delete_many([
            "endlessh:live_pond", "endlessh:game_stats", "endlessh:ticker_catches",
            "endlessh:bestenliste", "endlessh:rare_alert_seen",
        ])
        self.stdout.write(self.style.SUCCESS(f"Rehashed {changed} caught bots."))
