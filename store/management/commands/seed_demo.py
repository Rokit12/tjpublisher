"""Demo data for a local copy only. Invented people and books."""
import secrets

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from store import money
from store.models import Book, Category, Notification, OutgoingEmail, User

PASSWORD = "demo-only-password"
BOOKS = [
    ("achieng", "The Ferry at Dusk", "Fiction", "A ferry captain finds a letter addressed to a passenger who vanished twenty years ago.", 650, 1450, "approved"),
    ("kiptoo", "Small Shop, Big Ledger", "Business", "Plain bookkeeping for people who run a shop, a stall or a salon.", 500, None, "approved"),
    ("achieng", "Rain on Iron Roofs", "Short stories", "Eleven stories about neighbours, debts and unexpected kindness.", 400, 950, "approved"),
    ("kiptoo", "The Goat Who Kept Time", "Children", "A goat eats the school bell, and the whole village is late.", 300, 800, "approved"),
    ("kiptoo", "Second Season", "Farming", "What to plant, and when, after the first rains fail.", 450, None, "pending"),
    ("naliaka", "Love on Route 44", "Romance", "Two strangers share the same matatu seat every morning for a year.", 450, 990, "approved"),
    ("naliaka", "My Grandmother’s Sufuria", "Food", "Forty family recipes, with the arguments that came with them.", 800, 1800, "approved"),
    ("achieng", "The Quiet Governor", "Fiction", "A county official stops talking, and everyone starts telling the truth.", 700, 1500, "approved"),
    ("kiptoo", "First Pay, First Plan", "Business", "What to do with a first salary, one payday at a time.", 350, None, "approved"),
    ("naliaka", "Wanjala and the Paper Kite", "Children", "A boy builds a kite from old exam papers.", 250, 700, "approved"),
    ("kiptoo", "Letters to a Young Farmer", "Farming", "Honest advice about soil, loans and getting up early.", 600, 1200, "approved"),
]
BIOS = {
    "achieng": "I write about people who live beside water, and the things they carry across it. The Ferry at Dusk took me six years and one very patient ferry crew.",
    "kiptoo": "I ran a small shop for nine years before I wrote a word about it. I like books you can use the same day.",
    "naliaka": "I collect recipes, love letters and bus stories, and I turn them into books.",
}
SOLD = [0, 0, 0, 0, 5, 5, 5, 1, 1, 8, 8, 6]


def pdf(title):
    text = title.encode("ascii", "replace").decode().replace("(", "").replace(")", "")
    stream = f"BT /F1 24 Tf 60 700 Td ({text}) Tj 0 -40 Td /F1 12 Tf (Demo file. Replace with a real book.) Tj ET"
    objects = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>",
               "<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
               f"<</Length {len(stream)}>>stream\n{stream}\nendstream", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offsets = "%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj{body}endobj\n"
    table = "".join(f"{o:010d} 00000 n \n" for o in offsets)
    return f"{out}xref\n0 6\n0000000000 65535 f \n{table}trailer<</Size 6/Root 1 0 R>>\nstartxref\n{len(out)}\n%%EOF".encode()


class Command(BaseCommand):
    help = "Add demo accounts, books and sales to an empty local store."

    @transaction.atomic
    def handle(self, *args, **options):
        if settings.PRODUCTION:
            raise CommandError("Demo data is not allowed in production.")
        if User.objects.exists():
            self.stdout.write("There is already data here, so nothing was added.")
            return
        User.objects.create_superuser("admin@example.com", PASSWORD, name="Demo Admin")
        User.objects.create_user("staff@example.com", PASSWORD, name="Demo Staff", role=User.STAFF, perms="books,orders")
        User.objects.create_user("buyer@example.com", PASSWORD, name="Demo Buyer")
        authors = {key: User.objects.create_user(f"author{n or ''}@example.com", PASSWORD, name=f"{key.title()} Demo", role=User.AUTHOR, bio=bio)
                   for n, (key, bio) in zip((0, 2, 3), BIOS.items(), strict=True)}
        User.objects.filter(pk=authors["achieng"].pk).update(payout_phone="0712345678")
        folder = settings.DATA_DIR / "files"
        folder.mkdir(parents=True, exist_ok=True)
        books = []
        for author, title, category, description, soft, hard, status in BOOKS:
            name = f"{secrets.token_hex(16)}.pdf"
            (folder / name).write_bytes(pdf(title))
            books.append(Book.objects.create(author=authors[author], title=title, category=Category.objects.get(name=category), description=description, soft_price=soft * 100,
                                             hard_price=hard and hard * 100, file=name, status=status, featured=len(books) in (0, 3, 5, 6)))
        for index in SOLD:
            c = money.create_checkout(name="Demo Buyer", to="buyer@example.com", lines=[(books[index], "soft", 1)])
            money.settle_checkout(c.ref, {"status": "success", "amount": c.total, "currency": "KES", "fees": money.part(c.total, 15, 1000), "channel": "mobile_money"})
        OutgoingEmail.objects.all().delete()  # demo sales should not email anyone
        Notification.objects.all().delete()
        self.stdout.write("Demo data added. The demo logins are in README.md.")
