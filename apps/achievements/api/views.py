"""DRF API views for achievements."""

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from apps.achievements.models import Achievement, UnlockedAchievement


@api_view(["GET"])
def achievement_list(request):
    """All achievements with unlock status."""
    achievements = Achievement.objects.filter(is_active=True).select_related(
        "category", "unlock_record"
    )
    data = []
    for a in achievements:
        unlock = getattr(a, "unlock_record", None)
        hidden = a.is_secret and unlock is None  # secret until unlocked
        data.append({
            "slug": None if hidden else a.slug,
            "name_de": "Geheim" if hidden else a.name_de,
            "description_de": "???" if hidden else a.description_de,
            "category": a.category.name_de,
            "rarity": a.rarity,
            "points": a.points,
            "is_secret": a.is_secret,
            "unlocked": unlock is not None,
            "unlocked_at": unlock.unlocked_at if unlock else None,
        })
    return Response(data)


@api_view(["GET"])
def pending_toasts(request):
    """Unnotified achievement unlocks for toast notifications."""
    pending = UnlockedAchievement.objects.filter(notified=False).select_related(
        "achievement", "achievement__category"
    )
    data = [
        {
            "slug": ua.achievement.slug,
            "name_de": ua.achievement.name_de,
            "description_de": ua.achievement.description_de,
            "rarity": ua.achievement.rarity,
            "points": ua.achievement.points,
            "category": ua.achievement.category.name_de,
            "unlocked_at": ua.unlocked_at,
        }
        for ua in pending
    ]
    return Response(data)


@api_view(["POST"])
@permission_classes([IsAdminUser])
def acknowledge_toast(request):
    """Mark achievement notification as seen (admin only: changes global state).

    The permission check runs before the body is parsed.
    """
    slug = request.data.get("slug") if hasattr(request.data, "get") else None
    if not slug or not isinstance(slug, str):
        return Response({"error": "slug required"}, status=400)

    updated = UnlockedAchievement.objects.filter(
        achievement__slug=slug, notified=False
    ).update(notified=True)

    return Response({"acknowledged": updated > 0})
