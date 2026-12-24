import re

from django.conf import settings
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme


class UserError(Exception):
    """A problem to show the person. The middleware sends them back with the message."""


def kes(cents):
    sign, cents = ("-" if cents < 0 else ""), abs(int(cents))
    return f"KES {sign}{cents // 100:,}" + (f".{cents % 100:02d}" if cents % 100 else "")


def text(value, limit):
    return str(value or "").replace("\x00", "").strip()[:limit]


def whole(value):
    """A whole number from a form, or None."""
    value = str(value or "").strip()
    return int(value) if re.fullmatch(r"-?[0-9]{1,9}", value) else None


def phone_of(value):
    match = re.fullmatch(r"(?:\+?254|0)([17][0-9]{8})", re.sub(r"[\s-]", "", str(value or "")))
    return f"0{match[1]}" if match else None


def is_email(value):
    return bool(re.fullmatch(r"[^\s@<>\"']+@[^\s@<>\"']+\.[^\s@<>\"']+", value))


def client_ip(request):
    if settings.TRUST_PROXY:
        chain = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if len(chain) >= settings.TRUST_PROXY:
            return chain[-settings.TRUST_PROXY]
    return request.META.get("REMOTE_ADDR", "")


def limited(key, limit=10, seconds=900):
    """True once `key` has been used more than `limit` times. Counted per server process."""
    key = "limit:" + re.sub(r"[^\w.@:-]", "_", key)[:200]
    cache.add(key, 0, seconds)
    try:
        return cache.incr(key) > limit
    except ValueError:
        return False


def forget_limit(key):
    cache.delete("limit:" + re.sub(r"[^\w.@:-]", "_", key)[:200])


def next_of(value):
    """Where to go after logging in: only ever a page on this site, and not a login page again."""
    value = str(value or "")
    if not value.startswith("/") or len(value) > 300 or re.match(r"/(login|register|logout|reset|forgot)", value):
        return ""
    return value if url_has_allowed_host_and_scheme(value, allowed_hosts=None) else ""


def problem(request, code, message):
    return render(request, "message.html", {"title": "Not found" if code == 404 else "Something went wrong", "text": message}, status=code)


def go(request, to, message=None, error=None):
    from django.contrib import messages
    if message:
        messages.success(request, message)
    if error:
        messages.error(request, error)
    response = redirect(to)
    response.status_code = 303
    return response
