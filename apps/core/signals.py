"""Login logging for the Django admin (the only login of the app)."""

from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from .admin_guard import clear_failures, register_failure
from .security import client_ip
from .security_events import security_event


@receiver(user_logged_in, dispatch_uid="endlessh_fisher_login_success")
def on_login_success(sender, request, user, **kwargs):
    ip = client_ip(request) if request is not None else None
    if ip:
        clear_failures(ip)
    security_event("auth.login.success", user_id=user.pk, ip=ip)
    if user.is_staff or user.is_superuser:
        security_event("auth.admin.login", user_id=user.pk, ip=ip)


@receiver(user_login_failed, dispatch_uid="endlessh_fisher_login_failure")
def on_login_failure(sender, credentials, request=None, **kwargs):
    ip = client_ip(request) if request is not None else None
    if ip:
        register_failure(ip)
    # The typed username is not logged (people type passwords into it);
    # only whether it belongs to an existing account.
    username = (credentials or {}).get("username") or ""
    known = None
    if username:
        known = (
            get_user_model()
            .objects.filter(**{get_user_model().USERNAME_FIELD: username[:150]})
            .values_list("pk", flat=True)
            .first()
        )
    security_event(
        "auth.login.failure",
        user_id=known,
        ip=ip,
        detail={"reason": "credentials", "known_account": known is not None},
    )
