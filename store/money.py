"""Every change to an author's balance goes through this file."""
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from . import paystack
from .audit import log
from .mail import alert_staff, alert_user, email
from .models import CartItem, Checkout, LedgerEntry, Order, User, Withdrawal
from .utils import UserError, kes

logger = logging.getLogger(__name__)
MPESA_LIMIT = 150_000 * 100


def part(amount, top, bottom):
    """amount * top / bottom, rounded to the nearest cent without floating point."""
    return (2 * amount * top + bottom) // (2 * bottom)


def split(price, total, fee):
    base = price - part(fee, price, total) if settings.FEE_PAID_BY == "shared" else price
    author = part(base, 100 - settings.PUBLISHER_PERCENT, 100)
    return author, base - author


def describe(order):
    return f'"{order.book.title}"' + (f" x{order.qty}" if order.qty > 1 else "")


@transaction.atomic
def create_checkout(*, name, to, lines, buyer=None, phone="", address="", cart_owner=""):
    """lines: a list of (book, format, qty)."""
    has_hard = any(kind == "hard" for _, kind, _ in lines)
    delivery = settings.DELIVERY_FEE if has_hard else 0  # once per checkout
    checkout = Checkout.objects.create(
        ref=f"co-{secrets.token_hex(12)}", buyer=buyer, name=name, email=to, phone=phone if has_hard else "", address=address if has_hard else "",
        delivery=delivery, total=delivery + sum(book.price_of(kind) * qty for book, kind, qty in lines), cart_owner=cart_owner)
    for book, kind, qty in lines:
        fee, delivery = (delivery, 0) if kind == "hard" else (0, delivery)
        price = book.price_of(kind) * qty
        Order.objects.create(checkout=checkout, book=book, format=kind, qty=qty, price=price, delivery=fee, total=price + fee)
    return checkout


@transaction.atomic
def settle_checkout(ref, payment):
    """Safe to call repeatedly: only the first confirmed payment credits the authors."""
    checkout = Checkout.objects.select_for_update().filter(ref=ref).first()
    if not checkout or checkout.status != "pending" or payment.get("status") != "success":
        return checkout
    if payment.get("amount") != checkout.total or payment.get("currency") != "KES":
        logger.error("Payment %s does not match its order; not settled.", ref)
        return checkout
    now = timezone.now()
    fee = fee_left = int(payment.get("fees") or 0)
    checkout.status, checkout.paid_at, checkout.fee, checkout.channel = "paid", now, fee, str(payment.get("channel") or "")[:30]
    checkout.save()
    orders = list(checkout.orders.select_related("book__author").order_by("id"))
    for order in orders:
        # The last line takes the remainder, so the parts always add up to the whole fee.
        order.fee = fee_left if order is orders[-1] else part(fee, order.total, checkout.total)
        fee_left -= order.fee
        order.author_share, order.publisher_share = split(order.price, order.total, order.fee)
        order.status, order.paid_at, order.fulfilment = "paid", now, "to send" if order.format == "hard" else ""
        order.save()
        LedgerEntry.objects.create(author=order.book.author, order=order, type="sale", amount=order.author_share, available_at=now + timedelta(days=settings.HOLD_DAYS))
        sold = f"{order.qty} hard copies" if order.qty > 1 else "a soft copy" if order.format == "soft" else "a hard copy"
        alert_user(order.book.author, f'You sold {sold} of "{order.book.title}". Your share is {kes(order.author_share)}.', "/author", f'You sold a copy of "{order.book.title}"')
        if checkout.cart_owner:
            CartItem.objects.filter(owner=checkout.cart_owner, book=order.book, format=order.format).delete()
    names = ", ".join(describe(o) for o in orders)
    soft, hard = any(o.format == "soft" for o in orders), any(o.format == "hard" for o in orders)
    log(checkout.buyer, "order", f"Payment of {kes(checkout.total)} confirmed for {names} ({ref})", f"{checkout.name} (guest)")
    email(checkout.email, f"Payment received for {f'{len(orders)} books' if len(orders) > 1 else names}",
          f"Hello {checkout.name}, we received your payment of {kes(checkout.total)} for {names} (order {ref})."
          + (" Your soft copies are ready to download. Keep this link private." if soft else "")
          + (" We will email you when your printed books are on their way." if hard else ""),
          f"/order/{checkout.token}", "Download your books" if soft else "View your order")
    if hard:
        alert_staff("orders", f"An order with printed books has been paid for and needs to be sent ({ref}).", "New hard copy to deliver")
    return checkout


@transaction.atomic
def record_refund(order_id, actor):
    order = Order.objects.select_for_update().filter(pk=order_id, status="paid").first()
    if not order:
        return False
    sale = LedgerEntry.objects.get(order=order, type="sale")
    order.status = "refunded"
    order.save()
    # Same release date as the sale, so held money is cancelled by held money.
    LedgerEntry.objects.create(author=sale.author, order=order, type="refund", amount=-sale.amount, available_at=sale.available_at)
    checkout, title = order.checkout, order.book.title
    log(actor, "finance", f'Recorded a refund of {kes(order.total)} for "{title}" ({checkout.ref})')
    email(checkout.email, f'Refund for "{title}"', f'Hello {checkout.name}, your copy of "{title}" (order {checkout.ref}) has been refunded.', f"/order/{checkout.token}", "View your order")
    alert_user(sale.author, f'A sale of "{title}" was refunded. {kes(sale.amount)} was taken off your balance.', "/author", "A sale was refunded")
    return True


def balance(author):
    now = timezone.now()
    row = LedgerEntry.objects.filter(author=author).aggregate(
        available=Sum("amount", filter=Q(available_at__lte=now)), held=Sum("amount", filter=Q(available_at__gt=now)),
        earned=Sum("amount", filter=Q(type__in=("sale", "refund"))))
    return {key: value or 0 for key, value in row.items()}


@transaction.atomic
def request_withdrawal(author, amount, phone, actor=None):
    author = User.objects.select_for_update().get(pk=author.pk)  # one request at a time for each author
    if author.payout_hold_until and author.payout_hold_until > timezone.now():
        raise UserError(f"The M-Pesa number was changed recently, so withdrawals are paused until {timezone.localtime(author.payout_hold_until):%-d %b, %H:%M}.")
    actor = actor or author
    if amount <= 0 or amount < settings.MIN_WITHDRAWAL:
        raise UserError(f"The minimum withdrawal is {kes(settings.MIN_WITHDRAWAL)}.")
    if amount > balance(author)["available"]:
        raise UserError("That is more than the available balance.")
    if amount > MPESA_LIMIT:
        raise UserError("The most that can go to M-Pesa at once is KES 150,000.")
    withdrawal = Withdrawal.objects.create(ref=f"wd-{secrets.token_hex(12)}", author=author, amount=amount, phone=phone, requested_by=actor)
    # Reserved immediately, so the same money cannot be requested twice.
    LedgerEntry.objects.create(author=author, withdrawal=withdrawal, type="withdrawal", amount=-amount, available_at=timezone.now())
    if actor == author:
        log(author, "finance", f"Requested a withdrawal of {kes(amount)} to {phone}")
        alert_staff("withdrawals", f"{author.name} has asked to withdraw {kes(amount)}.", "New withdrawal request")
    else:
        log(actor, "finance", f"Started a withdrawal of {kes(amount)} to {phone} for {author.name}")
        alert_user(author, f"We started a withdrawal of {kes(amount)} to your M-Pesa number {phone}. Contact us if you did not expect this.", "/author", "A withdrawal was started for you")
    return withdrawal


@transaction.atomic
def _return_money(pk, allowed, status, note, actor=None):
    w = Withdrawal.objects.select_for_update().filter(pk=pk, status__in=allowed).first()
    if not w:
        return False
    w.status, w.note = status, note[:250]
    if actor:
        w.decided_by = actor
    w.save()
    LedgerEntry.objects.create(author=w.author, withdrawal=w, type="returned", amount=w.amount, available_at=timezone.now())
    log(actor, "finance", f"Withdrawal of {kes(w.amount)} {status}: {note}", "Paystack")
    alert_user(w.author, f"Your withdrawal of {kes(w.amount)} was {f'declined: {note}' if status == 'declined' else 'not completed'}. The money is back on your balance.", "/author", f"Withdrawal {status}")
    return True


def decline(pk, note, actor):
    return _return_money(pk, ["requested"], "declined", note, actor)


@transaction.atomic
def _mark(pk, status, note=""):
    if not Withdrawal.objects.filter(pk=pk, status="processing").update(status=status, note=note[:250], updated_at=timezone.now()) or status != "paid":
        return
    w = Withdrawal.objects.select_related("author").get(pk=pk)
    log(None, "finance", f"Withdrawal of {kes(w.amount)} sent to {w.phone}", "Paystack" if settings.PAYSTACK_SECRET_KEY else "Test mode")
    alert_user(w.author, f"Your withdrawal of {kes(w.amount)} was sent to {w.phone}.", "/author", "Withdrawal sent")


def apply_transfer(ref, status):
    w = Withdrawal.objects.filter(ref=ref).first()
    if not w:
        return
    if status == "success":
        _mark(w.pk, "paid")
    elif status in ("failed", "reversed", "abandoned", "rejected", "blocked"):
        _return_money(w.pk, ["processing", "paid"], "failed", f"Paystack: {status}")
    elif status == "otp":
        _mark(w.pk, "processing", "Paystack needs a one-time code: finish this transfer in the Paystack dashboard.")


def change_payout_phone(author, phone):
    """A changed number pauses withdrawals, so a thief in the account cannot cash out before the author notices."""
    changed = author.payout_phone and author.payout_phone != phone
    hold = timezone.now() + timedelta(hours=settings.PAYOUT_CHANGE_HOURS) if changed else author.payout_hold_until
    User.objects.filter(pk=author.pk).update(payout_phone=phone, payout_hold_until=hold)
    log(author, "account", f"Changed the payout number to {phone}")
    alert_user(author, f"Your payout number was changed to {phone}." + (f" Withdrawals are paused for {settings.PAYOUT_CHANGE_HOURS} hours." if changed else "")
               + " If this wasn't you, reset your password and contact us now.", "/author", "Payout number changed")


@transaction.atomic
def _claim(pk, actor):
    # Lock every open payout, so two approvals at once cannot slip past the daily limit together.
    open_ones = {w.pk: w for w in Withdrawal.objects.select_for_update().filter(Q(status__in=("requested", "processing")) | Q(status="paid", updated_at__gt=timezone.now() - timedelta(days=1))).order_by("pk")}
    w = open_ones.get(pk)
    if not w or w.status != "requested":
        raise UserError("That request has already been handled.")
    if settings.TWO_PERSON_PAYOUTS and w.requested_by_id == actor.pk:
        raise UserError("You started this withdrawal, so someone else must authorize it.")
    sent = sum(x.amount for x in open_ones.values() if x.status != "requested")
    if sent + w.amount > settings.DAILY_PAYOUT_LIMIT:
        raise UserError(f"This would pass the limit of {kes(settings.DAILY_PAYOUT_LIMIT)} in 24 hours. {kes(sent)} has been sent already.")
    w.status, w.note, w.decided_by = "processing", "", actor
    w.save()


def approve(pk, actor):
    _claim(pk, actor)  # claimed first, so a double click cannot pay twice
    w = Withdrawal.objects.select_related("author").get(pk=pk)
    log(actor, "finance", f"Authorized a withdrawal of {kes(w.amount)} to {w.phone} for {w.author.name}")
    if not settings.PAYSTACK_SECRET_KEY:
        _mark(pk, "paid", "Simulated: no money was sent")
        return
    try:
        recipient = paystack.create_recipient(w.author.name, w.phone)["recipient_code"]
    except paystack.PaystackError as error:
        _mark(pk, "requested", str(error))  # nothing sent yet, so it can be tried again
        raise UserError(f"Nothing was sent. {error}.") from None
    try:
        apply_transfer(w.ref, paystack.transfer(w, recipient)["status"])
    except paystack.PaystackError as error:
        if error.definite:
            _return_money(pk, ["processing"], "failed", str(error))
            raise UserError(f"Paystack refused the transfer: {error}. The money is back on the author's balance.") from None
        # Unknown outcome: never resend. Wait for the webhook or a status check.
        _mark(pk, "processing", "No clear answer from Paystack. Check the status before doing anything else.")
        raise UserError('Paystack did not give a clear answer. Use "Check status" on this request.') from None


def check_transfer(pk):
    w = Withdrawal.objects.filter(pk=pk, status="processing").first()
    if not w or not settings.PAYSTACK_SECRET_KEY:
        return
    try:
        apply_transfer(w.ref, paystack.verify_transfer(w.ref)["status"])
    except paystack.PaystackError as error:
        raise UserError(f"Could not check the transfer: {error}. Look it up in the Paystack dashboard.") from None
