import json
import logging
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.http import FileResponse, HttpResponse
from django.shortcuts import render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from store import cart as basket
from store import money, paystack
from store.audit import log
from store.mail import alert_user, email
from store.models import Book, CartItem, Checkout, Withdrawal
from store.utils import clean_name, client_ip, go, is_email, kes, limited, phone_of, problem, text, whole

logger = logging.getLogger(__name__)
MAX_ORDER = 1_000_000 * 100


def shopping_page(request):
    """Where "Continue shopping" goes: the book list, with its filters, or the author page the reader added from."""
    came_from = request.headers.get("Referer", "")
    if not url_has_allowed_host_and_scheme(came_from, {request.get_host()}):
        return "/books"
    url = urlsplit(came_from)
    if len(url.query) > 500 or not re.fullmatch(r"/books|/authors/\d+", url.path):
        return "/books"
    return url.path + (f"?{url.query}" if url.query else "")


@require_http_methods(["GET", "HEAD", "POST"])
def cart(request):
    if request.method != "POST":
        return render(request, "cart.html", {"title": "Your cart", "cart": basket.contents(request), "shop_url": request.session.get("shop_url", "/books")})

    kind = "hard" if request.POST.get("format") == "hard" else "soft"
    book = Book.objects.on_sale().filter(pk=whole(request.POST.get("book")) or 0).first()
    if not book or not book.price_of(kind):
        return problem(request, 404, "That book is not available in this format.")
    owner = basket.owner(request, create=True)
    item = CartItem.objects.filter(owner=owner, book=book, format=kind).first()
    if not item and CartItem.objects.filter(owner=owner).count() >= 50:
        return go(request, "/cart", error="Your cart is full. Check out first.")
    qty = min(20, max(1, whole(request.POST.get("qty")) or 1))
    if not item:
        CartItem.objects.get_or_create(owner=owner, book=book, format=kind, defaults={"qty": 1 if kind == "soft" else qty})
    elif kind == "hard" and not request.POST.get("buy"):
        CartItem.objects.filter(pk=item.pk).update(qty=min(20, item.qty + qty))
    if request.POST.get("buy"):
        return go(request, "/checkout")
    request.session["shop_url"] = shopping_page(request)
    return go(request, "/cart", f'"{book.title}" is already in your cart' if item and kind == "soft" else f'"{book.title}" added to your cart')


@require_POST
def update(request):
    items = CartItem.objects.filter(owner=basket.owner(request) or "-", book_id=whole(request.POST.get("book")) or 0, format=request.POST.get("format"))
    qty = 0 if request.POST.get("remove") else min(20, whole(request.POST.get("qty")) or 0)
    if qty > 0:
        items.filter(format="hard").update(qty=qty)
        return go(request, "/cart", "Cart updated.")
    items.delete()
    return go(request, "/cart", "Removed from your cart.")


@require_http_methods(["GET", "HEAD", "POST"])
def checkout(request):
    cart = basket.contents(request)
    user = request.user if request.user.is_authenticated else None
    if not cart["lines"]:
        return go(request, "/cart", "Your cart is empty.")

    def show(form, error=None, code=200):
        return render(request, "checkout.html", {"title": "Checkout", "cart": cart, "form": form, "error": error}, status=code)

    if request.method != "POST":
        if not user and not request.GET.get("guest"):
            return render(request, "checkout_account.html", {"title": "Checkout", "cart": cart})
        last = user and user.checkouts.exclude(phone="").order_by("-id").first()
        return show({"name": user.name if user else "", "email": user.email if user else "", "phone": last.phone if last else "", "address": last.address if last else ""})

    if limited(f"buy|{client_ip(request)}", 100):
        return problem(request, 429, "Too many orders from this connection. Wait 15 minutes and try again.")
    form = {"name": clean_name(request.POST.get("name")), "email": text(request.POST.get("email"), 120).lower(), "phone": text(request.POST.get("phone"), 20), "address": text(request.POST.get("address"), 300)}
    if whole(request.POST.get("total")) != cart["total"]:
        return show(form, "A price or your cart changed. Check the new total, then continue.", 400)
    if cart["total"] > MAX_ORDER:
        return show(form, f"Orders can be up to {kes(MAX_ORDER)}. Please contact us about a larger one.", 400)
    if not form["name"] or not is_email(form["email"]):
        return show(form, "Enter your name, without links or symbols, and a valid email address.", 400)
    if limited(f"order-email|{form['email']}", 10, 3600):
        return show(form, "Too many unpaid orders for this email. Try again in an hour.", 429)
    if cart["hard"] and (not phone_of(form["phone"]) or not form["address"]):
        return show(form, "For printed copies, enter a Kenyan phone number and a delivery address.", 400)

    c = money.create_checkout(name=form["name"], to=form["email"], buyer=user, phone=phone_of(form["phone"]) or "", address=form["address"],
                              cart_owner=basket.owner(request), lines=[(i.book, i.format, i.qty) for i in cart["lines"]])
    c.pay_url = f"{settings.BASE_URL}/pay/simulate/{c.ref}"
    if settings.PAYSTACK_SECRET_KEY:
        try:
            c.pay_url = paystack.initialize(c)["authorization_url"]
        except paystack.PaystackError as error:
            logger.error("Paystack could not start %s: %s", c.ref, error)
            return show(form, "We could not start the payment, and you have not been charged. Please try again.", 502)
    c.save()
    names = ", ".join(money.describe(o) for o in c.orders.select_related("book").order_by("id"))
    log(user, "order", f"Started an order for {names} ({c.ref})", f"{c.name} (guest)")
    email(c.email, f"Order placed: {len(cart['lines'])} books" if len(cart["lines"]) > 1 else f"Order placed: {names}",
          f"Hello {c.name}, we have your order for {names} ({kes(c.total)}). It is confirmed once you pay. If you did not place it, you can ignore this email.", f"/order/{c.token}", "View your order")
    # Dashboard only: many started orders are never paid. Authors are emailed when the payment is confirmed.
    for item in cart["lines"]:
        alert_user(item.book.author, f'A buyer has started an order for "{item.book.title}". It is waiting for payment.', "/author", mail=False)
    return go(request, c.pay_url if settings.PAYSTACK_SECRET_KEY else f"/pay/simulate/{c.ref}")


@require_http_methods(["GET", "HEAD", "POST"])
def simulate(request, ref):
    """Stands in for Paystack until a key is set. It does not exist once one is."""
    c = None if settings.PAYSTACK_SECRET_KEY or settings.PRODUCTION else Checkout.objects.filter(ref=ref, status="pending").first()
    if not c:
        return problem(request, 404, "That payment is finished or does not exist.")
    if request.method == "POST":
        card = request.POST.get("channel") == "card"
        money.settle_checkout(c.ref, {"status": "success", "amount": c.total, "currency": "KES", "fees": money.part(c.total, 29 if card else 15, 1000), "channel": "card" if card else "mobile_money"})
        return go(request, f"/order/{c.token}")
    return render(request, "simulate.html", {"title": "Test payment", "order": c, "items": c.orders.select_related("book")})


@require_GET
def pay_return(request):
    c = Checkout.objects.filter(ref=text(request.GET.get("reference"), 60)).first()
    if not c:
        return problem(request, 404, "We could not find that payment.")
    if c.status == "pending" and settings.PAYSTACK_SECRET_KEY and not limited(f"verify|{c.ref}", 30):
        try:
            money.settle_checkout(c.ref, paystack.verify(c.ref))
        except paystack.PaystackError as error:
            logger.warning("Paystack could not verify %s: %s", c.ref, error)
    return go(request, f"/order/{c.token}")


@csrf_exempt
@require_POST
def webhook(request):
    # Paystack signs the exact bytes it sent, so check them before reading anything.
    if not paystack.valid_signature(request.body, request.headers.get("x-paystack-signature", "")):
        return HttpResponse(status=401)
    try:
        event = json.loads(request.body)
        name, ref = str(event["event"]), str(event["data"]["reference"])
    except (ValueError, KeyError, TypeError):
        return HttpResponse(status=200)  # signed by Paystack, but not an event the store uses
    # Never act on the message alone. Ask Paystack directly, so that even someone holding the key cannot invent a payment.
    try:
        if name == "charge.success" and Checkout.objects.filter(ref=ref, status="pending").exists():
            money.settle_checkout(ref, paystack.verify(ref))
        elif re.fullmatch(r"transfer\.(success|failed|reversed)", name) and Withdrawal.objects.filter(ref=ref).exists():
            money.apply_transfer(ref, paystack.verify_transfer(ref)["status"])
    except paystack.PaystackError as error:
        logger.warning("Could not confirm %s for %s: %s", name, ref, error)
        return HttpResponse(status=503)  # Paystack sends it again later
    return HttpResponse(status=200)


@require_GET
def order(request, token):
    c = Checkout.objects.filter(token=token).first()
    if not c:
        return problem(request, 404, "We could not find that order.")
    response = render(request, "order.html", {"title": "Your order", "order": c, "items": c.orders.select_related("book").order_by("id")})
    response["Cache-Control"] = "no-store"
    return response


@require_GET
def download(request, token, pk):
    c = Checkout.objects.filter(token=token, status="paid").first()
    o = c and c.orders.select_related("book").filter(pk=pk, status="paid", format="soft").first()
    path = o and o.book.file and settings.DATA_DIR / "files" / o.book.file
    if not path or not path.is_file():
        return problem(request, 403, "This download is only available after payment.")
    if limited(f"download|{c.ref}|{pk}", 20, 24 * 3600):
        return problem(request, 429, "This book has been downloaded many times today. Try again tomorrow, or contact us.")
    log(c.buyer, "order", f'Downloaded "{o.book.title}" ({c.ref})', f"{c.name} (guest)")
    name = re.sub(r"[^\w _-]", "", o.book.title).strip() or "book"
    return FileResponse(path.open("rb"), as_attachment=True, filename=name + path.suffix, headers={"Cache-Control": "private, no-store"})
