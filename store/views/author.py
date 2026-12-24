import re
import secrets
from functools import wraps

from django.conf import settings
from django.db.models import OuterRef, Subquery
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from store import money
from store.audit import log
from store.mail import alert_staff
from store.models import Book, Category, LedgerEntry, Order, User
from store.utils import UserError, go, limited, phone_of, problem, text, whole

from .accounts import needs_code, to_login

MAX_UPLOAD = 60 * 1024 * 1024
BAD_PHONE = "Enter a Kenyan M-Pesa number, such as 0712 345 678."


def author_only(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return to_login(request)
        if request.user.role != User.AUTHOR:
            return problem(request, 403, "This page is only for the author.")
        return view(request, *args, **kwargs)
    return wrapped


@require_GET
@author_only
def dashboard(request):
    released = LedgerEntry.objects.filter(order=OuterRef("pk"), type="sale").values("available_at")[:1]
    return render(request, "author.html", {
        "title": "Author dashboard", "change_hours": settings.PAYOUT_CHANGE_HOURS,
        "on_hold": bool(request.user.payout_hold_until and request.user.payout_hold_until > timezone.now()),
        "bal": money.balance(request.user), "books": request.user.books.with_sold().order_by("-id"),
        "can_withdraw": money.balance(request.user)["available"] >= max(settings.MIN_WITHDRAWAL, 100),
        "sales": Order.objects.filter(book__author=request.user).exclude(status="pending").select_related("book").annotate(available_at=Subquery(released)).order_by("-paid_at")[:50],
        "withdrawals": request.user.withdrawals.order_by("-id")[:50],
    })


def kind_of(upload):
    """Look inside the file: a name can say anything."""
    start = upload.read(64)
    upload.seek(0)
    if start.startswith(b"%PDF-"):
        return ".pdf"
    if start.startswith(b"PK") and b"mimetypeapplication/epub" in start:
        return ".epub"
    if start.startswith(b"\x89PNG"):
        return ".png"
    if start.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    return None


def price_of(value):
    if not str(value or "").strip():
        return None
    n = whole(value)
    if n is None or not 10 <= n <= 100_000:
        raise UserError("Prices must be whole shillings, from KES 10 to KES 100,000.")
    return n * 100


def _save(upload, folder, kinds, message, saved):
    if not upload:
        return ""
    if upload.size > MAX_UPLOAD:
        raise UserError("Files can be up to 60 MB.")
    ending = kind_of(upload)
    if ending not in kinds:
        raise UserError(message)
    path = settings.DATA_DIR / folder / (secrets.token_hex(16) + ending)
    path.parent.mkdir(parents=True, exist_ok=True)
    saved.append(path)
    with path.open("wb") as out:
        for chunk in upload.chunks():
            out.write(chunk)
    if ending == ".pdf" and re.search(rb"/(JavaScript|Launch|EmbeddedFile)\b", path.read_bytes()):
        raise UserError("This PDF contains scripts or attached files. Export a plain PDF and try again.")
    return path.name


@require_http_methods(["GET", "HEAD", "POST"])
@author_only
def new_book(request):
    categories = list(Category.objects.values_list("name", flat=True))
    if request.method != "POST":
        return render(request, "book_form.html", {"title": "Add a book", "form": {}, "cats": categories})
    form, saved = request.POST, []
    if request.user.books.filter(status="pending").count() >= 10:
        return render(request, "book_form.html", {"title": "Add a book", "form": form, "cats": categories, "error": "You have 10 books waiting for review. Please wait until some are reviewed."}, status=400)
    try:
        soft, hard = price_of(form.get("soft_price")), price_of(form.get("hard_price"))
        title, description = text(form.get("title"), 150), text(form.get("description"), 3000)
        category = Category.objects.filter(name=text(form.get("category"), 40)).first()
        if not title or not description or not form.get("category"):
            raise UserError("Enter a title, category and description.")
        if not category:
            raise UserError("Choose a category from the list.")
        if not soft and not hard:
            raise UserError("Set a price for at least one format.")
        if soft and "file" not in request.FILES:
            raise UserError("Upload the book file to sell a soft copy.")
        file = _save(request.FILES.get("file"), "files", (".pdf", ".epub"), "The book must be a PDF or EPUB file.", saved)
        cover = _save(request.FILES.get("cover"), "covers", (".png", ".jpg"), "The cover must be a PNG or JPG image.", saved)
        Book.objects.create(author=request.user, title=title, description=description, category=category, soft_price=soft, hard_price=hard, file=file, cover=cover)
    except Exception as error:
        for path in saved:
            path.unlink(missing_ok=True)
        if not isinstance(error, UserError):
            raise
        return render(request, "book_form.html", {"title": "Add a book", "form": form, "cats": categories, "error": str(error)}, status=400)
    log(request.user, "book", f'Submitted "{title}" for approval')
    alert_staff("books", f'"{title}" by {request.user.name} is waiting for approval.', "New book to review")
    return go(request, "/author", "Book submitted. It goes on sale when the publisher approves it.")


@require_POST
@author_only
def withdraw(request):
    if response := needs_code(request):
        return response
    amount, phone = whole(request.POST.get("amount")), request.user.payout_phone
    if not phone:
        raise UserError("Save your M-Pesa number first.")
    if amount is None:
        raise UserError("Enter the amount in whole shillings.")
    money.request_withdrawal(request.user, amount * 100, phone)
    return go(request, "/author", "Withdrawal requested. The publisher will review it.")


@require_POST
@author_only
def phone(request):
    number = phone_of(request.POST.get("phone"))
    if not number:
        raise UserError(BAD_PHONE)
    if response := needs_code(request):
        return response
    if limited(f"security|{request.user.pk}", 10):
        raise UserError("Too many attempts. Wait 15 minutes and try again.")
    if not request.user.check_password(request.POST.get("password", "")[:200]):
        raise UserError("That password is not right, so the number was not changed.")
    money.change_payout_phone(request.user, number)
    return go(request, "/author", "M-Pesa number saved.")


@require_POST
@author_only
def bio(request):
    User.objects.filter(pk=request.user.pk).update(bio=text(request.POST.get("bio"), 600))
    log(request.user, "account", "Updated the author profile")
    return go(request, "/author", "Profile saved.")
