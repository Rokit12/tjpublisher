from django.conf import settings

from . import cart, site


def store(request):
    user = getattr(request, "user", None)
    signed_in = bool(user and user.is_authenticated)
    return {
        "store_name": settings.STORE_NAME, "company": settings.COMPANY, "simulated": not settings.PAYSTACK_SECRET_KEY, "test_mode": not settings.PAYSTACK_SECRET_KEY.startswith("sk_live_"),
        "policies_approved": settings.POLICIES_APPROVED, "email_connected": bool(settings.EMAIL_HOST),
        "publisher_percent": settings.PUBLISHER_PERCENT, "author_percent": 100 - settings.PUBLISHER_PERCENT,
        "delivery_fee": settings.DELIVERY_FEE, "min_withdrawal": settings.MIN_WITHDRAWAL, "hold_days": settings.HOLD_DAYS,
        "fee_shared": settings.FEE_PAID_BY == "shared", "site": site.read(),
        "checkout_steps": ["Cart", "Account", "Details", "Payment"],
        "staff_sections": ["books", "storefront", "orders", "withdrawals", "finance", "people", "permissions", "activity"],
        "allowed": user.allowed if signed_in else [], "cart_count": cart.count(request) if user else 0,
        "unread": user.notifications.filter(read=False).count() if signed_in else 0,
    }
