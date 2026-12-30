"""Shared notification state: anonymous visitors may not delete (#97)."""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from apps.notifications.models import Notification
from apps.notifications.services import create_notification


def _notif(**kw):
    return create_notification(category="treasure", title="T", title_de="T", **kw)


class NotificationAccessTests(TestCase):
    def setUp(self):
        cache.clear()
        # pond data for the context processor (no InfluxDB in tests)
        cache.set("endlessh:live_pond", {"fish": [], "total_active": 0, "last_updated": ""}, 300)
        self.n = _notif()

    def test_anonymous_cannot_delete(self):
        r = self.client.post("/htmx/notifications/delete/", {"notification_id": self.n.id})
        self.assertEqual(r.status_code, 403)
        r = self.client.post("/htmx/notifications/delete-all/")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Notification.objects.count(), 1)

    def test_staff_can_delete(self):
        admin = get_user_model().objects.create_superuser("boss", "", "pw-123456")
        self.client.force_login(admin)
        r = self.client.post("/htmx/notifications/delete/", {"notification_id": self.n.id})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Notification.objects.count(), 0)

    def test_mark_read_still_public(self):
        r = self.client.post("/htmx/notifications/mark-read/", {"notification_id": self.n.id})
        self.assertEqual(r.status_code, 200)
        self.n.refresh_from_db()
        self.assertTrue(self.n.is_read)

    def test_bad_id(self):
        r = self.client.post("/htmx/notifications/mark-read/", {"notification_id": "<b>1"})
        self.assertEqual(r.status_code, 400)

    def test_toasts_not_consumed_without_htmx(self):
        self.client.get("/htmx/notifications/toasts/")
        self.n.refresh_from_db()
        self.assertFalse(self.n.toast_shown)
        self.client.get("/htmx/notifications/toasts/", HTTP_HX_REQUEST="true")
        self.n.refresh_from_db()
        self.assertTrue(self.n.toast_shown)

    def test_create_notification_no_half_tags(self):
        n = _notif(message="x" * 495 + "<script>alert(1)</script>")
        self.assertNotIn("<", n.message)
