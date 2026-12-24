"""The admin area. Full admins can do everything; staff only what they have been given."""
import csv
import re
from functools import wraps

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, IntegerField, Max, Q, Sum, Value, When
from django.db.models.functions import Coalesce, TruncMonth
from django.http import FileResponse, HttpResponse
from django.shortcuts import render
from django.utils.timezone import localtime
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from store import money, site, twostep
from store.audit import log
from store.mail import PASSWORD_ACTION, alert_user, email
from store.models import PERMISSIONS, Activity, Book, Category, Checkout, LedgerEntry, Order, OutgoingEmail, User, Withdrawal
from store.utils import UserError, go, is_email, problem, text, whole

from .accounts import needs_code, password_link, to_login, two_step_required


def staff(permission=None):
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return to_login(request)
            if request.user.role != User.STAFF:
                return problem(request, 403, "This page is only for the store team.")
            if two_step_required(request.user) and not request.user.totp_secret:
                return go(request, "/security", error="Set up two-step login to use the admin area.")
            if permission and not request.user.can(permission):
                return problem(request, 403, "Your account does not have permission for this. Ask an admin.")
            response = view(request, *args, **kwargs)
            response["Cache-Control"] = "no-store"
            return response
        return wrapped
    return decorate


def confirmed(view):
    """These changes move money or hand out access, so they need a code from the last 10 minutes."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        return (request.method == "POST" and needs_code(request)) or view(request, *args, **kwargs)
    return wrapped


def show(request, tab, title, context, template=None):
    return render(request, f"staff/{template or tab or 'overview'}.html", {"title": title, "tab": tab, **context})


def first(field, *values):
    """Sort key that puts these values first, in this order."""
    return Case(*[When(**{field: v}, then=Value(i)) for i, v in enumerate(values)], default=Value(len(values)), output_field=IntegerField())


def total(queryset, field):
    return queryset.aggregate(n=Sum(field))["n"] or 0


def totals():
    paid = Order.objects.filter(status="paid")
    row = {k: v or 0 for k, v in paid.aggregate(n=Count("id"), sales=Sum("price"), delivery=Sum("delivery"), received=Sum("total"), fees=Sum("fee"), authors=Sum("author_share")).items()}
    return {
        **row, "kept": row["received"] - row["fees"] - row["authors"], "refunded": total(Order.objects.filter(status="refunded"), "total"),
        "paid": total(Withdrawal.objects.filter(status="paid"), "amount"),
        "owed": total(LedgerEntry.objects, "amount") + total(Withdrawal.objects.filter(status__in=("requested", "processing")), "amount"),
    }


@require_GET
@staff()
def overview(request):
    can = request.user.can
    todo = [
        can("withdrawals") and ("Withdrawals to authorize", Withdrawal.objects.filter(status="requested").count(), "/admin/withdrawals"),
        can("books") and ("Books to review", Book.objects.filter(status="pending").count(), "/admin/books"),
        can("orders") and ("Hard copies to send", Order.objects.filter(status="paid", fulfilment="to send").count(), "/admin/orders"),
    ]
    return show(request, "", "Overview", {
        "todo": [t for t in todo if t], "f": totals() if can("finance") else None,
        "people": {"authors": User.objects.filter(role=User.AUTHOR).count(), "buyers": Checkout.objects.filter(status="paid").values("email").distinct().count()} if can("people") else None,
        "recent": Activity.objects.order_by("-id")[:12] if can("activity") else None,
    })


# ---------- Books ----------
@require_GET
@staff("books")
def books(request):
    return show(request, "books", "Books", {"cats": Category.objects.all(), "books": Book.objects.select_related("author", "category").order_by(first("status", "pending"), "-id")})


@require_GET
@staff("books")
def book_file(request, pk):
    b = Book.objects.filter(pk=pk).first()
    path = b and b.file and settings.DATA_DIR / "files" / b.file
    if not path or not path.is_file():
        return problem(request, 404, "There is no file for that book.")
    log(request.user, "book", f'Opened the file of "{b.title}" for review')
    return FileResponse(path.open("rb"), as_attachment=True, filename=b.file)


@require_POST
@staff("books")
def book(request, pk):
    b = Book.objects.select_related("category", "author").filter(pk=pk).first()
    if not b:
        raise UserError("That book does not exist.")
    if "category" in request.POST:
        to = Category.objects.filter(name=text(request.POST["category"], 40)).first()
        if not to:
            raise UserError("Choose a category from the list.")
        log(request.user, "book", f'Moved "{b.title}" from {b.category} to {to}')
        Book.objects.filter(pk=pk).update(category=to)
        return go(request, "/admin/books", f'"{b.title}" is now in {to}.')
    if request.POST.get("pick") in ("on", "off"):
        on = request.POST["pick"] == "on"
        Book.objects.filter(pk=pk).update(featured=on)
        log(request.user, "book", f'{"Added" if on else "Removed"} "{b.title}" {"to" if on else "from"} Our picks')
        return go(request, "/admin/books", "Added to Our picks on the landing page." if on else "Removed from Our picks.")
    words = {"approved": "is now on sale", "rejected": "was not approved", "hidden": "has been taken off sale"}
    status = request.POST.get("status")
    if status not in words:
        raise UserError("Choose what to do with the book.")
    if Book.objects.filter(pk=pk).exclude(status=status).update(status=status):
        alert_user(b.author, f'Your book "{b.title}" {words[status]}.', "/author")
        log(request.user, "book", f'Marked "{b.title}" as {status}')
    return go(request, "/admin/books", f"Book {status}.")


# ---------- Storefront ----------
@require_http_methods(["GET", "HEAD", "POST"])
@staff("storefront")
def storefront(request):
    if request.method == "POST":
        with transaction.atomic():
            site.save("headline", text(request.POST.get("headline"), 90) or site.DEFAULTS["headline"])
            site.save("intro", text(request.POST.get("intro"), 200) or site.DEFAULTS["intro"])
            site.save("notice", text(request.POST.get("notice"), 140))
            for key in site.SECTIONS:
                site.save(key, "on" if request.POST.get(key) == "on" else "off")
            log(request.user, "book", "Changed the landing page")
        return go(request, "/admin/storefront", "Landing page saved.")
    current = site.read()
    return show(request, "storefront", "Storefront", {"cats": Category.objects.annotate(n=Count("books")), "sections": [(k, t, current[k] == "on") for k, t in site.SECTIONS.items()]})


def _category_name(request, except_pk=0):
    name = " ".join(text(request.POST.get("name"), 40).split())
    if not name:
        raise UserError("Enter a category name.")
    if Category.objects.filter(name__iexact=name).exclude(pk=except_pk).exists():
        raise UserError(f"There is already a category called {name}.")
    return name


@require_POST
@staff("storefront")
def add_category(request):
    name = _category_name(request)
    Category.objects.create(name=name, position=(Category.objects.aggregate(n=Max("position"))["n"] or 0) + 1)
    log(request.user, "book", f"Added the category {name}")
    return go(request, "/admin/storefront", f"{name} added. It appears in the store once it has a book on sale.")


@require_POST
@staff("storefront")
def category(request, pk):
    c, action = Category.objects.filter(pk=pk).first(), request.POST.get("action")
    if not c:
        raise UserError("That category does not exist.")
    if action == "rename":
        old, c.name = c.name, _category_name(request, c.pk)
        c.save()
        done = f"Renamed {old} to {c.name}"
    elif action in ("up", "down"):
        with transaction.atomic():
            order = list(Category.objects.select_for_update())
            i = order.index(c)
            j = i + (-1 if action == "up" else 1)
            if 0 <= j < len(order):
                order[i], order[j] = order[j], order[i]
            for n, item in enumerate(order, 1):
                Category.objects.filter(pk=item.pk).update(position=n)
        done = f"Moved {c.name} {action}"
    elif action in ("show", "hide"):
        c.visible = action == "show"
        c.save()
        done = f"{'Showing' if c.visible else 'Hid'} {c.name}"
    elif action == "delete":
        if c.books.exists():
            raise UserError(f"{c.name} still has books. Move them to another category first, under Books.")
        if Category.objects.count() < 2:
            raise UserError("Keep at least one category, so authors can add books.")
        c.delete()
        done = f"Deleted {c.name}"
    else:
        raise UserError("Choose what to do with the category.")
    log(request.user, "book", f"{done} (category)")
    return go(request, "/admin/storefront", f"{done}.")


# ---------- Orders ----------
@require_GET
@staff("orders")
def orders(request):
    return show(request, "orders", "Orders", {"orders": Order.objects.select_related("book", "checkout").order_by(Case(When(status="paid", fulfilment="to send", then=Value(0)), default=Value(1), output_field=IntegerField()), "-id")[:200]})


@require_POST
@staff("orders")
@confirmed
def order(request, pk):
    action = request.POST.get("action")
    if action == "refund":
        if not money.record_refund(pk, request.user):
            raise UserError("That order cannot be refunded.")
        return go(request, "/admin/orders", "Refund recorded.")
    if action not in ("sent", "delivered"):
        raise UserError("Choose a delivery status.")
    if not Order.objects.filter(pk=pk, status="paid", format="hard", fulfilment="to send" if action == "sent" else "sent").update(fulfilment=action):
        raise UserError("That order has already been updated.")
    o = Order.objects.select_related("book", "checkout").get(pk=pk)
    c = o.checkout
    what = f"is on its way to {c.address}" if action == "sent" else "has been marked as delivered. Enjoy your book"
    email(c.email, f"Your book {'is on its way' if action == 'sent' else 'was delivered'}", f"Hello {c.name}, {money.describe(o)} (order {c.ref}) {what}.", f"/order/{c.token}", "View your order")
    log(request.user, "order", f"Marked {money.describe(o)} in order {c.ref} as {action}")
    return go(request, "/admin/orders", f"Order marked as {action}.")


@require_GET
@staff("orders")
def emails(request):
    test_links = not settings.PAYSTACK_SECRET_KEY and not settings.EMAIL_HOST and request.user.is_admin
    return show(request, "emails", "Emails", {"emails": OutgoingEmail.objects.order_by("-id")[:100], "test_links": test_links})


# ---------- Withdrawals ----------
@require_http_methods(["GET", "HEAD", "POST"])
@staff("withdrawals")
@confirmed
def withdrawals(request):
    if request.method == "POST":
        author, amount = User.objects.filter(pk=whole(request.POST.get("author")) or 0, role=User.AUTHOR).first(), whole(request.POST.get("amount"))
        if not author:
            raise UserError("Choose an author.")
        # Only the author can set this number, so staff cannot redirect a payout.
        if not author.payout_phone:
            raise UserError(f"{author.name} has not saved an M-Pesa number yet. They can add it on their dashboard.")
        if amount is None:
            raise UserError("Enter the amount in whole shillings.")
        money.request_withdrawal(author, amount * 100, author.payout_phone, request.user)
        return go(request, "/admin/withdrawals", f"Withdrawal started for {author.name}. Authorize it to send the money.")
    authors = []
    for a in User.objects.filter(role=User.AUTHOR).order_by("name"):
        a.available = money.balance(a)["available"]
        if a.available >= max(settings.MIN_WITHDRAWAL, 100):
            authors.append(a)
    items = Withdrawal.objects.select_related("author", "requested_by", "decided_by").order_by(first("status", "requested", "processing"), "-id")[:200]
    return show(request, "withdrawals", "Withdrawals", {"authors": authors, "withdrawals": items})


@require_POST
@staff("withdrawals")
@confirmed
def withdrawal(request, pk):
    action = request.POST.get("action")
    if action == "approve":
        money.approve(pk, request.user)
        return go(request, "/admin/withdrawals", "Withdrawal authorized.")
    if action == "check":
        money.check_transfer(pk)
        return go(request, "/admin/withdrawals", "Status checked.")
    if action != "decline":
        raise UserError("Choose what to do with the request.")
    note = text(request.POST.get("note"), 200)
    if not note:
        raise UserError("Give the author a reason for declining.")
    if not money.decline(pk, note, request.user):
        raise UserError("That request has already been handled.")
    return go(request, "/admin/withdrawals", "Withdrawal declined. The money is back on the author's balance.")


# ---------- Finance ----------
@require_GET
@staff("finance")
def finance(request):
    months = Order.objects.filter(status="paid").annotate(month=TruncMonth("paid_at")).values("month").annotate(
        n=Count("id"), received=Sum("total"), fees=Sum("fee"), authors=Sum("author_share")).order_by("-month")[:24]
    authors = User.objects.filter(role=User.AUTHOR).annotate(
        earned=Coalesce(Sum("ledger__amount", filter=Q(ledger__type__in=("sale", "refund"))), 0), balance=Coalesce(Sum("ledger__amount"), 0)).order_by("-earned", "name")
    return show(request, "finance", "Finance", {"f": totals(), "authors": authors, "months": [{**m, "kept": m["received"] - m["fees"] - m["authors"]} for m in months]})


@require_GET
@staff("finance")
def finance_csv(request):
    def safe(value):
        # A leading quote stops spreadsheet apps from running text as a formula.
        return f"'{value}" if re.match(r"[=+\-@\t\r]", value) else value

    response = HttpResponse("\ufeff", content_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="sales.csv"'})
    out = csv.writer(response, quoting=csv.QUOTE_ALL)
    out.writerow(["Paid at (Kenya)", "Reference", "Status", "Book", "Author", "Format", "Copies", "Book price KES", "Delivery KES", "Total KES", "Payment fee KES", "Author share KES", "Publisher keeps KES"])
    for o in Order.objects.exclude(status="pending").select_related("book__author", "checkout").order_by("id"):
        out.writerow([f"{localtime(o.paid_at):%Y-%m-%d %H:%M}", o.checkout.ref, o.status, safe(o.book.title), safe(o.book.author.name), o.format, o.qty,
                      *[f"{n / 100:.2f}" for n in (o.price, o.delivery, o.total, o.fee, o.author_share, o.total - o.fee - o.author_share)]])
    log(request.user, "finance", "Exported the sales file")
    return response


# ---------- People ----------
@require_GET
@staff("people")
def people(request):
    q, role = text(request.GET.get("q"), 80), request.GET.get("role")
    users = User.objects.all()
    guests = Checkout.objects.filter(buyer=None, status="paid")
    if role in (User.BUYER, User.AUTHOR, User.STAFF):
        users = users.filter(role=role)
    if q:
        users, guests = users.filter(Q(name__icontains=q) | Q(email__icontains=q)), guests.filter(Q(name__icontains=q) | Q(email__icontains=q))
    if role in (User.AUTHOR, User.STAFF):
        guests = guests.none()
    bought = dict(Order.objects.filter(status="paid", checkout__buyer__isnull=False).values_list("checkout__buyer").annotate(n=Sum("qty")))
    sold = dict(Order.objects.filter(status="paid").values_list("book__author").annotate(n=Sum("qty")))
    users = list(users.order_by("-id")[:200])
    for u in users:
        u.bought, u.sold = bought.get(u.pk, 0), sold.get(u.pk, 0)
    return show(request, "people", "People", {
        "q": q, "role": role, "users": users, "roles": [("", "Everyone"), (User.AUTHOR, "Authors"), (User.BUYER, "Buyers"), (User.STAFF, "Staff")],
        "guests": guests.values("email").annotate(name=Max("name"), n=Count("id"), spent=Sum("total"), last=Max("paid_at")).order_by("-last")[:200],
    })


@require_http_methods(["GET", "HEAD", "POST"])
@staff("people")
@confirmed
def person(request, pk):
    u = User.objects.filter(pk=pk).first()
    if not u:
        return problem(request, 404, "That account does not exist.")
    can_suspend = u != request.user and (u.role != User.STAFF or request.user.is_admin)
    if request.method == "POST":
        status = request.POST.get("status")
        if not can_suspend or status not in ("active", "suspended"):
            raise UserError("You cannot change that account.")
        # Django logs a suspended person out on their next click.
        User.objects.filter(pk=pk).update(is_active=status == "active")
        log(request.user, "access", f"{'Reactivated' if status == 'active' else 'Suspended'} the account of {u.name} ({u.email})")
        return go(request, f"/admin/people/{pk}", f"Account {status}.")
    return show(request, "people", u.name, {
        "u": u, "can_suspend": can_suspend, "bal": money.balance(u) if u.role == User.AUTHOR else None, "books": u.books.order_by("-id"),
        "orders": Order.objects.filter(checkout__buyer=u).select_related("book").order_by("-id")[:50], "acts": u.activity.order_by("-id")[:50],
    }, "person")


# ---------- Permissions (full admins only) ----------
def _chosen(request):
    return ",".join(p for p in PERMISSIONS if request.POST.get(p) == "on")


def _access(admin, perms):
    return "full admin" if admin else perms.replace(",", ", ") or "nothing"


@require_http_methods(["GET", "HEAD", "POST"])
@staff("permissions")
@confirmed
def permissions(request):
    if request.method != "POST":
        members = list(User.objects.filter(role=User.STAFF).order_by("-is_admin", "name"))
        for m in members:
            m.ticks = [(k, t, k in m.perms.split(",")) for k, t in PERMISSIONS.items()]
        return show(request, "permissions", "Permissions", {"staff": members, "all_permissions": PERMISSIONS.items()})
    name, address, perms = text(request.POST.get("name"), 80), text(request.POST.get("email"), 120).lower(), _chosen(request)
    if not name or not is_email(address):
        raise UserError("Enter a name and a valid email address.")
    try:
        with transaction.atomic():
            user = User.objects.create_user(address, None, name=name, role=User.STAFF, perms=perms)
    except IntegrityError:
        raise UserError("That email already has an account. Use a different one for staff.") from None
    email(address, f"Your {settings.STORE_NAME} staff account", f"Hello {name}, you have been added to the {settings.STORE_NAME} team. Set your password within 3 days to log in.", password_link(user, "invite"), PASSWORD_ACTION)
    log(request.user, "access", f"Added {name} ({address}) to staff with access to: {_access(False, perms)}")
    return go(request, "/admin/permissions", f"{name} was added. They will get an email to set a password.")


@require_POST
@staff("permissions")
@confirmed
def permission(request, pk):
    u = User.objects.filter(pk=pk, role=User.STAFF).first()
    if not u:
        raise UserError("That staff account does not exist.")
    # Nobody can change their own access, so there is always one full admin left.
    if u == request.user:
        raise UserError("You cannot change your own access. Ask another admin.")
    admin, perms = request.POST.get("is_admin") == "on", _chosen(request)
    User.objects.filter(pk=pk).update(is_admin=admin, perms=perms)
    log(request.user, "access", f"Changed access for {u.name} from {_access(u.is_admin, u.perms)} to {_access(admin, perms)}")
    return go(request, "/admin/permissions", f"Access updated for {u.name}.")


@require_POST
@staff("permissions")
@confirmed
def reset_two_step(request, pk):
    u = User.objects.filter(pk=pk, role=User.STAFF).exclude(pk=request.user.pk).first()
    if not u:
        raise UserError("You cannot reset that account.")
    twostep.turn_off(u)
    log(request.user, "access", f"Reset two-step login for {u.name}")
    alert_user(u, f"{request.user.name} reset two-step login on your account. Set it up again when you log in.", "/security", "Two-step login was reset")
    return go(request, "/admin/permissions", f"Two-step login reset for {u.name}.")


# ---------- Activity ----------
@require_GET
@staff("activity")
def activity(request):
    kinds = [k for k, _ in Activity._meta.get_field("kind").choices]
    kind, q, before = request.GET.get("kind"), text(request.GET.get("q"), 80), whole(request.GET.get("before"))
    items = Activity.objects.order_by("-id")
    if kind in kinds:
        items = items.filter(kind=kind)
    if q:
        items = items.filter(Q(actor_name__icontains=q) | Q(body__icontains=q))
    if before:
        items = items.filter(pk__lt=before)
    items = list(items[:101])
    return show(request, "activity", "Activity", {"kinds": kinds, "kind": kind, "q": q, "items": items[:100], "older": items[99].pk if len(items) > 100 else None})
