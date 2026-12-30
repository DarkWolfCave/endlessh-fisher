"""HTMX partial views for live-updating dashboard components."""

import ipaddress
import json

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from apps.core.security import client_ip, rate_limited

from .models import CaughtBot
from .services import check_rare_fish_alerts, get_pond_fish
from .treasure_service import collect_treasure, get_active_treasures
from .views import _get_active_traps, get_cached_stats


def stats_bar(request):
    """Live stats bar - polled every 30s. Uses cached aggregations."""
    stats = get_cached_stats()
    stats["active_traps"] = _get_active_traps()
    return render(request, "components/stats_bar.html", stats)


def activity_feed(request):
    """Recent catches - polled every 15s."""
    recent = CaughtBot.objects.select_related("species", "server")[:8]
    return render(request, "components/activity_feed.html", {
        "recent_catches": recent,
    })


def live_pond(request):
    """Live pond - polled every 15s via HTMX when the tab is visible.

    Sets a short-lived ``last_viewed`` marker so ``warm_pond_cache`` knows
    someone is actually watching. When no marker is present, the warmer
    skips its expensive InfluxDB queries.
    """
    cache.set("endlessh:live_pond:last_viewed", True, 120)
    pond_data = get_pond_fish()
    treasures = get_active_treasures(pond_data["total_active"])
    return render(request, "components/live_pond.html", {
        "fish_list": pond_data["fish"],
        "total_active": pond_data["total_active"],
        "last_updated": pond_data["last_updated"],
        "fish_json": json.dumps(pond_data["fish"]),
        "treasures": treasures,
    })


def catch_ticker(request):
    """Scrolling catch ticker - polled every 15s."""
    recent = (
        CaughtBot.objects
        .select_related("species", "server")
        .order_by("-first_seen")[:10]
    )
    return render(request, "components/catch_ticker.html", {
        "ticker_catches": recent,
    })


def rare_alert(request):
    """Rare fish alert toast - polled every 30s.

    Alerts are marked as seen only for real HTMX polls (HX-Request header),
    so crawlers or link prefetchers hitting the URL do not use them up.
    """
    alerts = check_rare_fish_alerts(mark_seen=request.headers.get("HX-Request") == "true")
    return render(request, "components/rare_alert.html", {
        "alerts": alerts,
        "alerts_json": json.dumps(alerts),
    })


@require_POST
def collect_treasure_view(request):
    """Collect a treasure from the pond. Returns JSON."""
    # Cut first, validate in collect_treasure (16 hex chars); no tag
    # stripping on unbounded input needed for an id.
    treasure_id = request.POST.get("treasure_id", "")[:64]
    if not treasure_id:
        return JsonResponse({"error": "Missing treasure_id"}, status=400)

    result = collect_treasure(treasure_id)
    if result is None:
        return JsonResponse({"error": "Treasure not available"}, status=404)

    # Evaluate daily challenges immediately so progress updates on next poll
    from .challenge_service import evaluate_daily_challenges
    evaluate_daily_challenges()

    response = JsonResponse({"success": True, **result})
    response["HX-Trigger"] = "challenges-updated"
    return response


def daily_challenges(request):
    """Daily challenges widget - polled every 60s via HTMX."""
    from .challenge_service import get_today_challenges

    challenges = get_today_challenges()
    return render(request, "components/daily_challenges.html", {
        "challenges": challenges,
    })


def _is_known_bot_ip(ip: str) -> bool:
    """Only IPs the game has seen (caught bots or fish in the live pond)."""
    if CaughtBot.objects.filter(ip_address=ip).exists():
        return True
    return any(f.get("ip_hash") == ip for f in get_pond_fish().get("fish", []))


def ip_lookup(request):
    """IP intelligence lookup — returns HTMX partial or JSON.

    Only available when SHOW_REAL_IP=true, and only for IPs of trapped bots
    (not an open proxy to the lookup services for arbitrary addresses).
    Rate-limited per client (10/min) and globally (30/min) to protect the
    AbuseIPDB quota.
    """
    if not settings.SHOW_REAL_IP:
        return HttpResponseForbidden("IP lookup disabled")

    raw = request.GET.get("ip", "")[:64].strip()
    if not raw:
        return render(request, "components/ip_lookup_result.html", {
            "error": "missing_ip",
        })

    # Validate IP format. Scope IDs ("fe80::1%eth0") are refused: the scope
    # part is free text and would end up in the lookup URLs.
    try:
        if "%" in raw:
            raise ValueError("scope id")
        ip = str(ipaddress.ip_address(raw))  # canonical form only
    except ValueError:
        return render(request, "components/ip_lookup_result.html", {
            "error": "invalid_ip",
        })

    if not _is_known_bot_ip(ip):
        return render(request, "components/ip_lookup_result.html", {
            "error": "invalid_ip",
        })

    # Rate limit: 10 lookups per minute per client, 30 per minute overall
    if rate_limited("ip_lookup", client_ip(request), 10, 60) or rate_limited(
        "ip_lookup_global", "all", 30, 60
    ):
        return render(request, "components/ip_lookup_result.html", {
            "error": "rate_limited",
        })

    from .ip_lookup_service import lookup_ip
    result = lookup_ip(ip)

    # Log lookup for achievement tracking (only for public IPs with data)
    if not result.get("error"):
        _log_ip_lookup(result)

    # Return JSON if requested (for live pond modal)
    if request.headers.get("Accept") == "application/json":
        return JsonResponse(result)

    return render(request, "components/ip_lookup_result.html", {
        "result": result,
    })


def _log_ip_lookup(result: dict) -> None:
    """Log IP lookup result for achievement evaluation."""
    from .models import IPLookupLog

    shodan = result.get("shodan", {})
    abuse = result.get("abuseipdb", {})

    IPLookupLog.objects.update_or_create(
        ip_address=result["ip"],
        defaults={
            "abuse_score": abuse.get("abuse_score", 0) if abuse.get("available") else 0,
            "is_tor": abuse.get("is_tor", False) if abuse.get("available") else False,
            "has_vulns": bool(shodan.get("vulns")) if shodan.get("available") else False,
            "has_dangerous_ports": bool(shodan.get("dangerous_ports")) if shodan.get("available") else False,
        },
    )
