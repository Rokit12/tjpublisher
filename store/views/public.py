import re

from django.conf import settings
from django.db.models import Count
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from store.mail import email
from store.models import Book, Category, Checkout, User
from store.photos import slides
from store.shop import browse
from store.utils import client_ip, limited, problem, text

PAGES = {
    "about": "About us", "contact": "Help and contact", "sell": "Sell your book", "terms": "Terms and conditions", "privacy": "Privacy policy",
    "delivery": "Delivery policy", "returns": "Returns and refunds", "author-terms": "Author terms",
}
SHELF = 40  # books on each landing page tab: 2 columns of up to 20 rows
POLICIES = {"terms", "privacy", "delivery", "returns", "author-terms"}


def not_found(request, exception=None):
    return problem(request, 404, "That page does not exist.")


def server_error(request):
    return HttpResponse("<h1>Something went wrong</h1><p>Please go back and try again.</p>", status=500)


def shown_categories():
    """Visible categories that have at least one book on sale, in the admin's order."""
    return Category.objects.filter(visible=True, books__status="approved", books__author__is_active=True).annotate(n=Count("books"))


def wall_of(books):
    """Three columns of covers for the top of the page, repeating the books if there are only a few."""
    return [[books[(row * 3 + column) % len(books)] for row in range(4)] * 2 for column in range(3)] if books else []


@require_GET
def landing(request):
    on_sale = Book.objects.on_sale().with_sold()
    books = list(on_sale.order_by("-id")[:60])
    picks = list(on_sale.filter(featured=True).order_by("-id")[:SHELF])
    top = list(on_sale.filter(sold__gt=0).order_by("-sold", "id")[:SHELF])
    # Every shelf comes from real data. A shelf with nothing on it is left out.
    shelves = [(name, items) for name, items in (("Our picks", picks), ("Top sellers", top), ("Just added", books[:SHELF])) if items]
    # The spotlight moves to the next author with a profile each week.
    authors = list(User.objects.filter(role=User.AUTHOR, is_active=True, books__status="approved").exclude(bio="").distinct().order_by("id"))
    star = authors[int(timezone.now().timestamp() // 604800) % len(authors)] if authors else None
    return render(request, "landing.html", {
        "title": "Find your next book", "books": books, "shelves": shelves, "wall": wall_of(books), "slides": slides(), "star": star,
        "star_books": [b for b in books if star and b.author_id == star.pk][:3], "cats": list(shown_categories()),
        "names": dict.fromkeys(n for b in books for n in (b.title, b.author.name)),
        "example": {"author": 500 * (100 - settings.PUBLISHER_PERCENT) * 100, "publisher": 500 * settings.PUBLISHER_PERCENT * 100},
        "budgets": [500, 1000, 2000],
    })


@require_GET
def books(request):
    items = list(Book.objects.on_sale().with_sold())
    return render(request, "shop.html", {"title": "Books", **browse(items, request.GET, [c.name for c in shown_categories()])})


@require_GET
def book(request, pk):
    item = Book.objects.on_sale().filter(pk=pk).first()
    if not item:
        return problem(request, 404, "That book is not in the store.")
    return render(request, "book.html", {"title": item.title, "book": item})


@require_GET
def authors(request):
    people = User.objects.filter(role=User.AUTHOR, is_active=True, books__status="approved").annotate(n=Count("books")).order_by("name")
    return render(request, "authors.html", {"title": "Authors", "authors": people})


@require_GET
def author_page(request, pk):
    items = list(Book.objects.on_sale().filter(author_id=pk).order_by("-id"))
    if not items:
        return problem(request, 404, "That author has no books in the store.")
    return render(request, "author_page.html", {"title": items[0].author.name, "person": items[0].author, "books": items})


@require_GET
def cover_image(request, name):
    path = settings.DATA_DIR / "covers" / name
    if not re.fullmatch(r"[0-9a-f]{32}\.(png|jpg)", name) or not path.is_file():
        raise Http404
    return FileResponse(path.open("rb"), headers={"Cache-Control": "public, max-age=31536000, immutable"})


@require_GET
def page(request, slug):
    return render(request, f"pages/{slug.replace('-', '_')}.html", {"title": PAGES[slug], "draft": slug in POLICIES and not settings.POLICIES_APPROVED})


@require_http_methods(["GET", "HEAD", "POST"])
def find_order(request):
    if request.method == "POST":
        address = text(request.POST.get("email"), 120).lower()
        # Links only ever go to the email on the order, and the page never says whether one exists.
        if not limited(f"find|{client_ip(request)}", 20) and not limited(f"find|{address}", 3):
            for c in Checkout.objects.filter(email=address, orders__status="paid").distinct().order_by("-id")[:5]:
                names = ", ".join(f'"{o.book.title}"' for o in c.orders.select_related("book"))
                email(address, f"Your order link: {c.ref}", f"Hello {c.name}, here is the link you asked for, for {names}.", f"/order/{c.token}", "Open your order")
    return render(request, "find_order.html", {"title": "Find my order", "sent": request.method == "POST"})
