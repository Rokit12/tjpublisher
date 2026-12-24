"""Emails and dashboard alerts. Both are saved first, so a mail failure never affects an order."""
import logging
import threading
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone
from django.utils.html import format_html

from .models import Notification, OutgoingEmail, User

logger = logging.getLogger(__name__)
PASSWORD_ACTION = "Set your password"
MAX_ATTEMPTS = 8


def email(to, subject, body, path, action):
    OutgoingEmail.objects.create(
        recipient=to, subject=" ".join(subject.split())[:200], body=body, link=settings.BASE_URL + path, action=action,
        status="queued" if settings.EMAIL_HOST else "not sent",
    )
    if settings.EMAIL_HOST:
        transaction.on_commit(lambda: threading.Thread(target=_send_in_background, daemon=True).start())


def alert_user(user, body, path, subject=None, mail=True):
    Notification.objects.create(user=user, body=body[:400], link=path)
    if mail:
        email(user.email, subject or body, body, path, "Open your dashboard")


def alert_staff(permission, body, subject):
    for user in User.objects.filter(role=User.STAFF, is_active=True):
        if user.can(permission):
            alert_user(user, body, f"/admin/{permission}", subject)


def _send_in_background():
    try:
        send_queued()
    except Exception:
        logger.exception("Sending emails failed")
    finally:
        connection.close()


def send_queued():
    """Send waiting emails. Also run by `manage.py send_emails`, which retries the ones that failed."""
    # An email stuck in "sending" means the server stopped halfway through.
    OutgoingEmail.objects.filter(status="sending", updated_at__lt=timezone.now() - timedelta(minutes=10)).update(status="queued")
    sent = 0
    for message in OutgoingEmail.objects.filter(status="queued").order_by("attempts", "id")[:50]:
        # Claim it first, so two processes never send the same email.
        if not OutgoingEmail.objects.filter(pk=message.pk, status="queued").update(status="sending", attempts=F("attempts") + 1, updated_at=timezone.now()):
            continue
        html = format_html(
            '<div style="font:16px/1.5 Arial,sans-serif;color:#1d1a26;max-width:520px"><p style="font-size:20px;font-weight:bold">{}</p><p>{}</p>'
            '<p><a href="{}" style="background:#c4122f;color:#fff;padding:12px 18px;border-radius:6px;text-decoration:none;display:inline-block">{}</a></p></div>',
            settings.STORE_NAME, message.body, message.link, message.action)
        try:
            mail = EmailMultiAlternatives(message.subject, f"{message.body}\n\n{message.action}: {message.link}\n\n{settings.STORE_NAME}", to=[message.recipient], connection=get_connection())
            mail.attach_alternative(html, "text/html")
            mail.send()
        except Exception as error:
            logger.warning("Email %s failed: %s", message.pk, error)
            OutgoingEmail.objects.filter(pk=message.pk).update(status="failed" if message.attempts + 1 >= MAX_ATTEMPTS else "queued")
            continue
        done = {"status": "sent"}
        if message.action == PASSWORD_ACTION:
            done["link"] = ""  # a password link should not stay readable in the database
        OutgoingEmail.objects.filter(pk=message.pk).update(**done)
        sent += 1
    return sent
