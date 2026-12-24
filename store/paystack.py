import hashlib
import hmac
from urllib.parse import quote

import requests
from django.conf import settings


class PaystackError(Exception):
    """definite: Paystack answered and refused, so nothing was charged or sent."""

    def __init__(self, message, definite=False):
        super().__init__(message)
        self.definite = definite


def _call(method, path, body=None):
    try:
        response = requests.request(method, f"https://api.paystack.co{path}", json=body, timeout=20, headers={"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"})
        data = response.json()
    except (requests.RequestException, ValueError):
        raise PaystackError("Paystack could not be reached") from None
    if not response.ok or not data.get("status"):
        raise PaystackError(data.get("message") or "Paystack refused the request", 400 <= response.status_code < 500)
    return data["data"]


def initialize(checkout):
    return _call("POST", "/transaction/initialize", {
        "email": checkout.email, "amount": checkout.total, "currency": "KES", "reference": checkout.ref,
        "callback_url": f"{settings.BASE_URL}/pay/return",
    })


def verify(ref):
    return _call("GET", f"/transaction/verify/{quote(ref, safe='')}")


def create_recipient(name, phone):
    return _call("POST", "/transferrecipient", {"type": "mobile_money", "name": name, "account_number": phone, "bank_code": "MPESA", "currency": "KES"})


def transfer(withdrawal, recipient):
    return _call("POST", "/transfer", {
        "source": "balance", "amount": withdrawal.amount, "currency": "KES", "recipient": recipient,
        "reference": withdrawal.ref, "reason": "Author earnings",
    })


def verify_transfer(ref):
    return _call("GET", f"/transfer/verify/{quote(ref, safe='')}")


def valid_signature(raw, signature):
    if not settings.PAYSTACK_SECRET_KEY or not signature:
        return False
    mine = hmac.new(settings.PAYSTACK_SECRET_KEY.encode(), raw, hashlib.sha512).hexdigest()
    return hmac.compare_digest(mine.encode(), signature.encode())
