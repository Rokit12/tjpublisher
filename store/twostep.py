"""Two-step login with an authenticator app (TOTP, RFC 6238)."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

import segno
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction
from django.utils.crypto import salted_hmac

from .models import User

STEP = 30
RECENT = 10 * 60  # how long a code counts for sensitive actions


def _box():
    # Encrypted with a key made from SECRET_KEY, so a copy of the database alone does not reveal the codes.
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"two-step:" + settings.SECRET_KEY.encode()).digest()))


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret, step):
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    start = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[start:start + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def matching_step(secret, code):
    """The time step a code belongs to, allowing for a clock 30 seconds out."""
    now = int(time.time()) // STEP
    return next((s for s in (now, now - 1, now + 1) if hmac.compare_digest(code_at(secret, s), code)), None)


def qr(user, secret):
    label = quote(f"{settings.STORE_NAME}:{user.email}")
    return segno.make(f"otpauth://totp/{label}?secret={secret}&issuer={quote(settings.STORE_NAME)}", micro=False).svg_inline(omitsize=True, border=4, light="#fff", dark="#1d1a26")


def _hash(code):
    return salted_hmac("store.recovery-code", code.replace("-", "").upper()).hexdigest()


def turn_on(user, secret):
    codes = [f"{c[:5]}-{c[5:]}" for c in (base64.b32encode(secrets.token_bytes(7)).decode()[:10] for _ in range(8))]
    User.objects.filter(pk=user.pk).update(totp_secret=_box().encrypt(secret.encode()).decode(), totp_step=0, recovery_codes=[_hash(c) for c in codes])
    return codes


def turn_off(user):
    User.objects.filter(pk=user.pk).update(totp_secret="", totp_step=0, recovery_codes=[])


@transaction.atomic
def check(user, code):
    """True for a fresh app code or an unused recovery code. Each works once."""
    user = User.objects.select_for_update().get(pk=user.pk)
    code = "".join(str(code or "").split())[:20]
    if not user.totp_secret:
        return False
    if code.isascii() and code.isdigit() and len(code) == 6:
        try:
            step = matching_step(_box().decrypt(user.totp_secret.encode()).decode(), code)
        except InvalidToken:  # SECRET_KEY was changed: recovery codes stop working too, so use reset_two_step
            return False
        if step is None or step <= user.totp_step:
            return False
        user.totp_step = step
        user.save(update_fields=["totp_step"])
        return True
    if (hashed := _hash(code)) in user.recovery_codes:
        user.recovery_codes = [c for c in user.recovery_codes if c != hashed]
        user.save(update_fields=["recovery_codes"])
        return True
    return False
