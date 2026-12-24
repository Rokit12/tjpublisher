import uuid

from django.conf import settings
from django.db.models import Sum

from .models import CartItem


def owner(request, create=False):
    if request.user.is_authenticated:
        return f"u:{request.user.pk}"
    if create and "cart" not in request.session:
        request.session["cart"] = uuid.uuid4().hex
    return f"s:{request.session['cart']}" if "cart" in request.session else ""


def count(request):
    key = owner(request)
    return CartItem.objects.filter(owner=key).aggregate(n=Sum("qty"))["n"] or 0 if key else 0


def contents(request):
    items = []
    for item in CartItem.objects.filter(owner=owner(request) or "-", book__status="approved", book__author__is_active=True).select_related("book__author", "book__category"):
        item.unit = item.book.price_of(item.format)
        if item.unit:
            item.price = item.unit * item.qty
            items.append(item)
    hard = any(i.format == "hard" for i in items)
    delivery = settings.DELIVERY_FEE if hard else 0
    return {"lines": items, "hard": hard, "soft": any(i.format == "soft" for i in items), "delivery": delivery, "total": delivery + sum(i.price for i in items)}


def merge(guest, user):
    """Books added before logging in move into the account's cart."""
    if not guest:
        return
    for item in CartItem.objects.filter(owner=guest):
        mine, created = CartItem.objects.get_or_create(owner=f"u:{user.pk}", book=item.book, format=item.format, defaults={"qty": item.qty, "added_at": item.added_at})
        if not created and item.qty > mine.qty:
            mine.qty = item.qty
            mine.save()
    CartItem.objects.filter(owner=guest).delete()
