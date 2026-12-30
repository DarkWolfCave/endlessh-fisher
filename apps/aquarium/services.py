"""Aquarium business logic - fish classification, score calculation, live pond."""

import hashlib
import math
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from apps.aquarium.models import CaughtBot, FishSpecies, Server
from apps.collector.influx_client import query_active_bots, query_bot_connections
from apps.core.security import hash_ip
from apps.core.templatetags.game_tags import get_country_name, get_rarity_name


def classify_fish(trapped_seconds: float) -> FishSpecies | None:
    """Classify a bot into a fish species based on trapped duration.

    Iterates species ordered by min_trapped_seconds (ascending).
    Returns the matching species or None if no match.
    """
    species_list = FishSpecies.objects.all().order_by("min_trapped_seconds")
    result = None
    for species in species_list:
        if trapped_seconds >= species.min_trapped_seconds:
            result = species
        else:
            break
    return result


def calculate_score(species: FishSpecies | None, trapped_seconds: float) -> int:
    """Calculate score: species.points + log2(trapped_seconds + 1)."""
    base_points = species.points if species else 1
    time_bonus = int(math.log2(trapped_seconds + 1))
    return base_points + time_bonus


# --- Fish emoji mapping ---

FISH_EMOJI = {
    "plankton": "\U0001F9A0",       # microbe
    "sardine": "\U0001F41F",        # fish
    "anchovy": "\U0001F41F",        # fish
    "trout": "\U0001F41F",          # fish
    "pike": "\U0001F988",           # shark
    "salmon": "\U0001F420",         # tropical fish
    "tuna": "\U0001F420",           # tropical fish
    "swordfish": "\U0001F42C",      # dolphin shape
    "marlin": "\U0001F42C",         # dolphin shape
    "whale-shark": "\U0001F40B",    # whale
    "kraken": "\U0001F419",         # octopus
    "leviathan": "\U0001F409",      # dragon
}


def _get_fish_emoji(species) -> str:
    """Map species to an emoji for pond visualization."""
    if not species:
        return FISH_EMOJI["plankton"]
    return FISH_EMOJI.get(species.slug, "\U0001F41F")


def _calculate_fish_size(trapped_seconds: float) -> str:
    """Calculate CSS size class based on trap time."""
    if trapped_seconds < 60:
        return "xs"
    if trapped_seconds < 300:
        return "sm"
    if trapped_seconds < 1800:
        return "md"
    if trapped_seconds < 14400:
        return "lg"
    if trapped_seconds < 86400:
        return "xl"
    return "xxl"


def _hash_ip(ip: str) -> str:
    """Keyed hash of the IP for display (see apps.core.security.hash_ip)."""
    return hash_ip(ip)


def _compute_fish_position(fish_id: str) -> dict:
    """Compute deterministic position and animation for a fish.

    Uses SHA256 of fish_id to generate stable values that survive HTMX swaps.
    """
    h = int.from_bytes(hashlib.sha256(fish_id.encode()).digest()[:4], "big")
    return {
        "pos_top": 15 + (h % 55),
        "pos_left": 5 + ((h >> 8) % 85),
        "swim_dir": "right" if h % 2 == 0 else "left",
        "swim_speed": 12 + ((h >> 16) % 12),
    }


# --- Live Pond ---

def get_pond_fish(force_refresh: bool = False) -> dict:
    """Build live pond data: currently active bots as fish.

    Returns dict with fish list, total_active count, and last_updated timestamp.
    Cached 30 seconds in Redis. Use force_refresh=True to bypass cache read
    (used by cache warming task).
    """
    cache_key = "endlessh:live_pond"
    if not force_refresh:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

    active_bots = query_active_bots()
    servers = {s.host_identifier: s for s in Server.objects.filter(is_active=True)}
    species_list = list(FishSpecies.objects.order_by("min_trapped_seconds"))

    # Country data from DB (trapped_time metric lacks country tag)
    active_fps = [f"{b['host']}:{b['ip']}" for b in active_bots]
    country_map = dict(
        CaughtBot.objects.filter(influx_fingerprint__in=active_fps)
        .values_list("influx_fingerprint", "country_code")
    )

    # Fallback: query InfluxDB open_count for country of bots not yet in DB
    missing_fps = [fp for fp in active_fps if fp not in country_map]
    if missing_fps:
        missing_ips = {fp.split(":", 1)[1] for fp in missing_fps}
        try:
            influx_conns = query_bot_connections("-5m")
            for conn in influx_conns:
                if conn["ip"] in missing_ips and conn.get("country"):
                    fp = f"{conn['host']}:{conn['ip']}"
                    if fp not in country_map:
                        country_map[fp] = conn["country"]
        except Exception:
            pass  # Graceful fallback — country stays empty

    lang = settings.GAME_LANGUAGE
    fish = []
    for bot in active_bots:
        host = bot["host"]
        if host not in servers:
            continue

        server = servers[host]
        trapped = bot["trapped_seconds"]

        # Classify using cached species list
        species = None
        for sp in species_list:
            if trapped >= sp.min_trapped_seconds:
                species = sp
            else:
                break

        fingerprint = f"{host}:{bot['ip']}"
        country_code = country_map.get(fingerprint, "")
        country = get_country_name(country_code)
        ip_hash = _hash_ip(bot["ip"])

        fish_id = f"{host}:{ip_hash[:16]}"
        pos = _compute_fish_position(fish_id)

        ip_display = bot["ip"] if settings.SHOW_REAL_IP else ip_hash[:12]

        # Language-aware species name
        if species:
            species_name = species.name_de if lang == "de" else species.name
        else:
            species_name = "Plankton"

        rarity = species.rarity if species else "common"

        fish.append({
            "id": fish_id,
            "ip_hash": ip_display,
            "country": country,
            "server_slug": server.slug,
            "server_name": server.name,
            "server_theme": server.pond_theme,
            "trapped_seconds": trapped,
            "last_seen": bot["last_seen"],
            "species_name": species_name,
            "species_slug": species.slug if species else "plankton",
            "species_emoji": _get_fish_emoji(species),
            "rarity": rarity,
            "rarity_de": get_rarity_name(rarity),
            "rarity_color": species.rarity_color if species else "#9CA3AF",
            "points": species.points if species else 1,
            "size": _calculate_fish_size(trapped),
            "pos_top": pos["pos_top"],
            "pos_left": pos["pos_left"],
            "swim_dir": pos["swim_dir"],
            "swim_speed": pos["swim_speed"],
        })

    # Sort by trapped_seconds desc (biggest fish first) and limit display
    fish.sort(key=lambda f: f["trapped_seconds"], reverse=True)
    display_fish = fish[:50]

    result = {
        "fish": display_fish,
        "total_active": len(display_fish),
        "last_updated": timezone.now().isoformat(),
    }
    cache.set(cache_key, result, 30)
    return result


# --- Rare Fish Alerts ---

def check_rare_fish_alerts(mark_seen: bool = True) -> list[dict]:
    """Check for new rare fish catches (epic+) since last alert check.

    Returns at most 3 alert dicts. Uses Redis to avoid duplicate alerts.
    With mark_seen=False the alerts are returned but stay pending.
    """
    cache_key = "endlessh:rare_alert_seen"
    seen_ids = set(cache.get(cache_key) or [])

    rare_rarities = ["epic", "legendary", "mythic"]
    recent_rare = (
        CaughtBot.objects
        .filter(
            species__rarity__in=rare_rarities,
            first_seen__gte=timezone.now() - timedelta(minutes=10),
        )
        .select_related("species", "server")
        .exclude(id__in=[s for s in seen_ids if isinstance(s, int)])
        .order_by("-trapped_seconds")[:3]
    )

    alerts = []
    new_seen = set(seen_ids)
    lang = settings.GAME_LANGUAGE

    for catch in recent_rare:
        sp = catch.species
        alerts.append({
            "id": catch.id,
            "species_name": sp.name_de if lang == "de" else sp.name,
            "species_emoji": _get_fish_emoji(sp),
            "rarity": sp.rarity,
            "rarity_de": get_rarity_name(sp.rarity),
            "rarity_color": sp.rarity_color,
            "server_name": catch.server.name,
            "trapped_seconds": catch.trapped_seconds,
            "country": get_country_name(catch.country_code),
            "ip_hash": catch.ip_hash[:8],
            "is_live": False,
        })
        new_seen.add(catch.id)

    # Also check live pond for fish that reached epic+ threshold
    pond_data = get_pond_fish()
    for fish in pond_data.get("fish", []):
        if fish["rarity"] in rare_rarities:
            alert_key = f"live:{fish['id']}"
            if alert_key not in seen_ids:
                alerts.append({
                    "id": alert_key,
                    "species_name": fish["species_name"],
                    "species_emoji": fish["species_emoji"],
                    "rarity": fish["rarity"],
                    "rarity_color": fish["rarity_color"],
                    "server_name": fish["server_name"],
                    "trapped_seconds": fish["trapped_seconds"],
                    "country": fish.get("country", ""),
                    "ip_hash": fish["ip_hash"],
                    "is_live": True,
                })
                new_seen.add(alert_key)

    if mark_seen and new_seen != seen_ids:
        cache.set(cache_key, list(new_seen), 1800)

    # Deduplicate by ip_hash (same bot on multiple servers → 1 alert)
    unique = {}
    for alert in alerts:
        h = alert["ip_hash"][:8]
        if h not in unique or alert["trapped_seconds"] > unique[h]["trapped_seconds"]:
            unique[h] = alert
    return list(unique.values())[:3]
