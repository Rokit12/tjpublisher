"""Run with: python manage.py test"""
import hashlib
import hmac
import json
import re
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.core import signing
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.http import QueryDict
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from store import mail, money, paystack
from store.models import Activity, Book, CartItem, Category, Checkout, LedgerEntry, Notification, Order, OutgoingEmail, User, Withdrawal
from store.shop import browse
from store.utils import UserError, next_of

KEY = "sk_test_fake_for_tests"
PASSWORD = "a-good-test-password"
PDF = b"%PDF-1.4 test"


@override_settings(PAYSTACK_SECRET_KEY=KEY, PUBLISHER_PERCENT=30, HOLD_DAYS=7, MIN_WITHDRAWAL=10000, DELIVERY_FEE=30000, FEE_PAID_BY="publisher")
class StoreCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user("a@example.com", PASSWORD, name="Author One", role=User.AUTHOR)
        cls.other = User.objects.create_user("a2@example.com", PASSWORD, name="Author Two", role=User.AUTHOR)
        cls.admin = User.objects.create_superuser("p@example.com", PASSWORD, name="Admin")
        cls.fiction = Category.objects.get(name="Fiction")

    def setUp(self):
        cache.clear()
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        settings = override_settings(DATA_DIR=folder)
        settings.enable()
        self.addCleanup(settings.disable)
        (folder / "files").mkdir()
        (folder / "files" / "book.pdf").write_bytes(PDF)
        self.guest = Client()
        patch = mock.patch("store.paystack.initialize", return_value={"authorization_url": "https://checkout.paystack.com/x"})
        self.initialize = patch.start()
        self.addCleanup(patch.stop)

    def as_user(self, user):
        client = Client()
        client.force_login(user)
        return client

    def book(self, author=None, soft=100000, hard=200000, **extra):
        return Book.objects.create(**{"author": author or self.author, "title": "A <b>Book</b>", "description": "Text", "category": self.fiction, "soft_price": soft, "hard_price": hard, "file": "book.pdf", "status": "approved", **extra})

    def hook(self, event, data, key=KEY):
        raw = json.dumps({"event": event, "data": data}).encode()
        return Client(enforce_csrf_checks=True).post("/webhooks/paystack", raw, content_type="application/json", headers={"x-paystack-signature": hmac.new(key.encode(), raw, hashlib.sha512).hexdigest()})

    def buy(self, book, kind="soft", client=None):
        client = client or self.guest
        client.post("/cart", {"book": book.pk, "format": kind})
        total = book.price_of(kind) + (30000 if kind == "hard" else 0)
        r = client.post("/checkout", {"total": total, "name": "Test Buyer", "email": "b@example.com", "phone": "+254 712 345678", "address": "Test Road"})
        self.assertEqual(r.headers["Location"], "https://checkout.paystack.com/x")
        return Checkout.objects.latest("id")

    def pay(self, c, **changes):
        return self.hook("charge.success", {"reference": c.ref, "status": "success", "amount": c.total, "currency": "KES", "fees": 1500, "channel": "mobile_money", **changes})

    def fund(self, author=None, amount=70000):
        """Give an author money that is ready to withdraw."""
        c = money.create_checkout(name="x", to="x@example.com", lines=[(self.book(author, soft=amount * 10 // 7, hard=None), "soft", 1)])
        money.settle_checkout(c.ref, {"status": "success", "amount": c.total, "currency": "KES"})
        LedgerEntry.objects.update(available_at=timezone.now() - timedelta(seconds=1))


class Payments(StoreCase):
    def test_download_needs_a_genuine_exact_payment_and_repeats_credit_once(self):
        c = self.buy(self.book())
        link = f"/order/{c.token}/download/{c.orders.get().pk}"
        self.assertEqual(self.guest.get(link).status_code, 403)
        self.assertEqual(self.hook("charge.success", {"reference": c.ref, "status": "success", "amount": c.total, "currency": "KES"}, "wrong").status_code, 401)
        with self.assertLogs("store", "ERROR"):
            self.pay(c, amount=100)
            self.pay(c, currency="USD")
        self.assertEqual(self.guest.get(link).status_code, 403)
        self.pay(c)
        self.pay(c)
        r = self.guest.get(link)
        self.assertEqual(b"".join(r.streaming_content), PDF)
        self.assertEqual(money.balance(self.author), {"available": 0, "held": 70000, "earned": 70000})
        self.assertEqual(Order.objects.get().publisher_share, 30000)

    def test_delivery_is_left_out_of_the_split_and_refunds_count_once(self):
        c = self.buy(self.book(), "hard")
        self.assertEqual(c.total, 230000)
        self.pay(c)
        o = c.orders.get()
        self.assertEqual(o.author_share, 140000)
        self.assertEqual(self.guest.get(f"/order/{c.token}/download/{o.pk}").status_code, 403)
        admin = self.as_user(self.admin)
        admin.post(f"/admin/orders/{o.pk}", {"action": "refund"})
        admin.post(f"/admin/orders/{o.pk}", {"action": "refund"})
        self.assertEqual(money.balance(self.author), {"available": 0, "held": 0, "earned": 0})

    def test_a_refund_stops_the_download(self):
        c = self.buy(self.book())
        self.pay(c)
        money.record_refund(c.orders.get().pk, self.admin)
        self.assertEqual(self.guest.get(f"/order/{c.token}/download/{c.orders.get().pk}").status_code, 403)

    @override_settings(FEE_PAID_BY="shared")
    def test_the_payment_fee_can_be_shared(self):
        self.assertEqual(money.split(100000, 100000, 1500), (68950, 29550))

    def test_return_page_checks_with_paystack(self):
        c = self.buy(self.book())
        with mock.patch("store.paystack.verify", side_effect=paystack.PaystackError("down")), self.assertLogs("store", "WARNING"):
            self.guest.get("/pay/return", {"reference": c.ref})
        c.refresh_from_db()
        self.assertEqual(c.status, "pending")
        with mock.patch("store.paystack.verify", return_value={"status": "success", "amount": c.total, "currency": "KES", "fees": 0}):
            self.assertRedirects(self.guest.get("/pay/return", {"reference": c.ref}), f"/order/{c.token}", 303)
        c.refresh_from_db()
        self.assertEqual(c.status, "paid")

    def test_nobody_is_charged_when_paystack_cannot_start(self):
        self.initialize.side_effect = paystack.PaystackError("down")
        b = self.book()
        self.guest.post("/cart", {"book": b.pk, "format": "soft"})
        with self.assertLogs("store", "ERROR"):
            r = self.guest.post("/checkout", {"total": 100000, "name": "x", "email": "x@example.com"})
        self.assertContains(r, "you have not been charged", status_code=502)
        self.assertEqual(CartItem.objects.count(), 1)

    def test_simulated_payments_vanish_once_a_key_is_set(self):
        c = self.buy(self.book())
        self.assertEqual(self.guest.post(f"/pay/simulate/{c.ref}").status_code, 404)
        with override_settings(PAYSTACK_SECRET_KEY=""):
            self.assertRedirects(self.guest.post(f"/pay/simulate/{c.ref}"), f"/order/{c.token}", 303)

    def test_odd_webhooks_are_accepted_and_ignored(self):
        self.assertEqual(self.hook("something.else", {}).status_code, 200)
        self.assertEqual(self.hook("charge.success", {"reference": "unknown"}).status_code, 200)


class Withdrawals(StoreCase):
    def setUp(self):
        super().setUp()
        self.fund()
        self.staff = self.as_user(self.admin)

    def available(self):
        return money.balance(self.author)["available"]

    def test_money_is_reserved_and_returned_once(self):
        me = self.as_user(self.author)
        for amount in ("-500", "50", "701", "x"):
            me.post("/author/withdraw", {"amount": amount, "phone": "0712345678"})
        self.assertEqual(self.available(), 70000)
        me.post("/author/withdraw", {"amount": "500", "phone": "0712345678"})
        me.post("/author/withdraw", {"amount": "500", "phone": "0712345678"})
        self.assertEqual(self.available(), 20000)
        w = Withdrawal.objects.get()
        self.staff.post(f"/admin/withdrawals/{w.pk}", {"action": "decline"})
        self.assertEqual(self.available(), 20000)  # a reason is required
        for _ in range(2):
            self.staff.post(f"/admin/withdrawals/{w.pk}", {"action": "decline", "note": "Test"})
        self.assertEqual(self.available(), 70000)

    def test_held_money_cannot_be_withdrawn(self):
        LedgerEntry.objects.update(available_at=timezone.now() + timedelta(days=1))
        with self.assertRaises(UserError):
            money.request_withdrawal(self.author, 20000, "0712345678")

    def test_double_approval_sends_one_transfer_and_failure_returns_the_money(self):
        w = money.request_withdrawal(self.author, 30000, "0712345678")
        with mock.patch("store.paystack.create_recipient", return_value={"recipient_code": "R"}), mock.patch("store.paystack.transfer", return_value={"status": "pending"}) as transfer:
            for _ in range(2):
                self.staff.post(f"/admin/withdrawals/{w.pk}", {"action": "approve"})
        self.assertEqual(transfer.call_count, 1)
        for _ in range(2):
            self.hook("transfer.failed", {"reference": w.ref})
        self.assertEqual(self.available(), 70000)

    def test_an_unclear_transfer_stays_reserved_and_is_not_resent(self):
        w = money.request_withdrawal(self.author, 30000, "0712345678")
        with mock.patch("store.paystack.create_recipient", return_value={"recipient_code": "R"}), mock.patch("store.paystack.transfer", side_effect=paystack.PaystackError("timeout")) as transfer:
            for _ in range(2):
                self.staff.post(f"/admin/withdrawals/{w.pk}", {"action": "approve"})
        self.assertEqual((transfer.call_count, self.available()), (1, 40000))
        self.hook("transfer.success", {"reference": w.ref})
        w.refresh_from_db()
        self.assertEqual(w.status, "paid")

    def test_a_refused_transfer_returns_the_money(self):
        w = money.request_withdrawal(self.author, 30000, "0712345678")
        with mock.patch("store.paystack.create_recipient", return_value={"recipient_code": "R"}), mock.patch("store.paystack.transfer", side_effect=paystack.PaystackError("no funds", True)):
            self.staff.post(f"/admin/withdrawals/{w.pk}", {"action": "approve"})
        w.refresh_from_db()
        self.assertEqual((w.status, self.available()), ("failed", 70000))

    def test_staff_payouts_go_only_to_the_number_the_author_saved(self):
        self.staff.post("/admin/withdrawals", {"author": self.author.pk, "amount": "200"})
        self.assertFalse(Withdrawal.objects.exists())
        self.as_user(self.author).post("/author/phone", {"phone": "+254 712 345 678"})
        self.staff.post("/admin/withdrawals", {"author": self.author.pk, "amount": "200", "phone": "0799999999"})
        w = Withdrawal.objects.get()
        self.assertEqual((w.phone, w.amount, w.requested_by, w.status), ("0712345678", 20000, self.admin, "requested"))
        self.assertTrue(OutgoingEmail.objects.filter(recipient="a@example.com", subject="A withdrawal was started for you").exists())


class CartAndCheckout(StoreCase):
    def test_cart_moves_in_at_signup_and_one_payment_pays_every_author(self):
        one, two = self.book(self.other, 33300, 77700, title="Cart 101"), self.book(self.author, 50000, None, title="Cart 102")
        c = Client()
        self.assertEqual(c.get("/checkout").status_code, 303)
        c.post("/cart", {"book": one.pk, "format": "hard", "qty": "2"})
        c.post("/cart", {"book": two.pk, "format": "soft"})
        c.post("/cart", {"book": two.pk, "format": "soft"})
        self.assertEqual(c.post("/cart", {"book": two.pk, "format": "hard"}).status_code, 404)
        self.assertContains(c.get("/checkout"), "Continue as a guest")
        r = c.post("/register", {"name": "Cart Buyer", "email": "cart@example.com", "password": PASSWORD, "terms": "on", "next": "/checkout"})
        self.assertEqual(r.headers["Location"], "/checkout")
        page = c.get("/checkout")
        self.assertContains(page, "Cart 101")
        self.assertContains(page, "Cart 102")
        total = 2 * 77700 + 50000 + 30000
        form = {"name": "Cart Buyer", "email": "cart@example.com", "phone": "0712345678", "address": "Road", "total": total}
        self.assertEqual(c.post("/checkout", {**form, "total": 1}).status_code, 400)
        self.assertEqual(c.post("/checkout", {**form, "phone": "x"}).status_code, 400)
        c.post("/checkout", form)
        checkout = Checkout.objects.get()
        mine = CartItem.objects.filter(owner=f"u:{checkout.buyer_id}")
        self.assertEqual((checkout.total, mine.count()), (total, 2))
        for _ in range(2):
            self.pay(checkout, fees=3531)
        self.assertEqual(mine.count(), 0)
        lines = checkout.orders.all()
        self.assertEqual([sum(getattr(o, f) for o in lines) for f in ("total", "fee", "author_share", "publisher_share", "delivery")], [total, 3531, 108780 + 35000, 46620 + 15000, 30000])
        self.assertEqual(money.balance(self.other)["earned"], 108780)
        self.assertEqual(OutgoingEmail.objects.filter(recipient="cart@example.com", subject__startswith="Payment received").count(), 1)
        self.assertContains(c.get("/library"), "Cart 101")

    def test_quantities_and_other_peoples_carts(self):
        b = self.book(hard=77700)
        r = self.guest.post("/cart", {"book": b.pk, "format": "hard", "qty": "999"}, headers={"accept": "application/json"})
        self.assertEqual(r.json()["count"], 20)
        self.guest.post("/cart/update", {"book": b.pk, "format": "hard", "qty": "3"})
        self.assertContains(self.guest.get("/cart"), "KES 2,631")
        self.assertContains(Client().get("/cart"), "cart is empty")
        self.guest.post("/cart/update", {"book": b.pk, "format": "hard", "remove": "1"})
        self.assertContains(self.guest.get("/cart"), "cart is empty")

    def test_everyone_is_told_once_and_authors_never_see_the_buyer(self):
        c = self.buy(self.book())
        self.assertEqual(Notification.objects.filter(user=self.author, body__contains="started an order").count(), 1)
        self.assertFalse(OutgoingEmail.objects.filter(recipient="a@example.com").exists())
        self.pay(c)
        self.pay(c)
        self.assertEqual(OutgoingEmail.objects.filter(recipient="b@example.com").count(), 2)
        self.assertEqual(OutgoingEmail.objects.filter(recipient="a@example.com", subject__startswith="You sold").count(), 1)
        self.assertFalse(OutgoingEmail.objects.filter(recipient="a@example.com", body__contains="Test Buyer").exists())

    def test_order_links_go_only_to_the_buyer(self):
        self.pay(self.buy(self.book()))
        links = OutgoingEmail.objects.filter(subject__startswith="Your order link")
        self.guest.post("/find-order", {"email": "nobody@example.com"})
        self.assertEqual(links.count(), 0)
        self.guest.post("/find-order", {"email": "B@example.com"})
        self.assertEqual(links.get().recipient, "b@example.com")


class Accounts(StoreCase):
    def test_login_signup_and_safe_redirects(self):
        c = Client()
        self.assertEqual(c.get("/author").headers["Location"], "/login?next=%2Fauthor")
        r = c.post("/login", {"email": " A@Example.com ", "password": PASSWORD, "next": "/books/1"})
        self.assertEqual(r.headers["Location"], "/books/1")
        self.assertEqual(c.get("/login").status_code, 302)
        for bad in ("//evil.example", "/\\evil.example", "https://evil.example", "javascript:alert(1)", "/logout"):
            self.assertEqual(next_of(bad), "", bad)
        self.assertEqual(Client().post("/login", {"email": "a@example.com", "password": "wrong"}).status_code, 401)
        r = Client().post("/register", {"name": "New Author", "email": "New@Example.com", "password": PASSWORD, "role": "author", "terms": "on"})
        self.assertEqual(r.headers["Location"], "/author")
        self.assertContains(Client().post("/register", {"name": "x", "email": "new@example.com", "password": PASSWORD, "terms": "on"}), "already has an account", status_code=400)

    def test_signup_rules(self):
        form = {"name": "x", "email": "x@example.com", "password": PASSWORD, "terms": "on", "role": "publisher"}
        for change in ({"password": "short"}, {"password": "password1234"}, {"terms": ""}, {"email": "nope"}):
            self.assertEqual(Client().post("/register", {**form, **change}).status_code, 400, change)
        Client().post("/register", form)
        self.assertEqual(User.objects.get(email="x@example.com").role, "buyer")

    def test_stale_forms_and_missing_tokens(self):
        c = Client(enforce_csrf_checks=True)
        self.assertEqual(c.post("/login", {"email": "a@example.com"}).headers["Location"], "/login")
        self.assertEqual(c.post("/cart", {"book": 1}).status_code, 403)

    def test_too_many_guesses(self):
        for _ in range(10):
            Client().post("/login", {"email": "a@example.com", "password": "wrong"})
        self.assertEqual(Client().post("/login", {"email": "a@example.com", "password": PASSWORD}).status_code, 429)

    def test_password_reset_works_once_and_logs_out_other_devices(self):
        elsewhere = self.as_user(self.author)
        self.guest.post("/forgot", {"email": "nobody@example.com"})
        self.assertFalse(OutgoingEmail.objects.exists())
        self.guest.post("/forgot", {"email": "a@example.com"})
        link = re.sub(r"^https?://[^/]+", "", OutgoingEmail.objects.get().link)
        self.assertEqual(self.guest.get(link).status_code, 200)
        self.assertEqual(self.guest.post(link, {"password": "another-good-one"}).status_code, 303)
        self.assertEqual(self.guest.get(link).status_code, 404)
        self.assertEqual(elsewhere.get("/author").status_code, 302)
        self.assertEqual(Client().post("/login", {"email": "a@example.com", "password": "another-good-one"}).status_code, 303)
        self.guest.post("/forgot", {"email": "a@example.com"})
        late = re.sub(r"^https?://[^/]+", "", OutgoingEmail.objects.latest("id").link)
        with mock.patch("django.core.signing.time.time", return_value=signing.time.time() + 3700):
            self.assertEqual(self.guest.get(late).status_code, 404)


class AuthorsAndBooks(StoreCase):
    def test_upload_review_and_sale(self):
        me, form = self.as_user(self.author), {"title": "A <b>Book</b>", "category": "Fiction", "description": "Text", "soft_price": "1000", "hard_price": "2000"}
        self.assertContains(me.post("/author/books", {**form, "file": SimpleUploadedFile("x.pdf", b"<script>")}), "PDF or EPUB", status_code=400)
        for change in ({"soft_price": "5"}, {"soft_price": "1.5"}, {"category": "Made up"}, {"soft_price": "", "hard_price": ""}, {"title": ""}):
            self.assertEqual(me.post("/author/books", {**form, **change, "file": SimpleUploadedFile("x.pdf", PDF)}).status_code, 400, change)
        self.assertEqual(me.post("/author/books", {**form, "file": SimpleUploadedFile("x.pdf", PDF)}).status_code, 303)
        b = Book.objects.get()
        self.assertEqual(self.guest.get(f"/books/{b.pk}").status_code, 404)
        self.as_user(self.admin).post(f"/admin/books/{b.pk}", {"status": "approved"})
        page = self.guest.get(f"/books/{b.pk}")
        self.assertContains(page, "A &lt;b&gt;Book&lt;/b&gt;")
        self.assertNotContains(page, "<b>Book</b>")

    def test_a_suspended_author_is_logged_out_and_off_sale(self):
        b, me = self.book(), self.as_user(self.author)
        self.as_user(self.admin).post(f"/admin/people/{self.author.pk}", {"status": "suspended"})
        self.assertEqual(me.get("/author").status_code, 302)
        self.assertEqual(self.guest.get(f"/books/{b.pk}").status_code, 404)
        self.assertContains(Client().post("/login", {"email": "a@example.com", "password": PASSWORD}), "suspended", status_code=403)

    def test_shop_filters_combine_count_and_escape(self):
        food, school = Category.objects.get(name="Food"), Category.objects.get(name="School")
        one, two = self.book(soft=40000, hard=90000, title="One"), self.book(self.other, None, 150000, title="Two")
        three = self.book(soft=70000, hard=None, category=food, title="Three")
        for n in range(30):
            self.book(self.other, 300000, None, category=school, title=f"S{n:02d}")
        self.pay(self.buy(one))

        def ids(query):
            return [b.pk for b in browse(list(Book.objects.on_sale().with_sold()), QueryDict(query), ["Fiction", "Food", "School"])["books"]]
        self.assertEqual(ids("category=Fiction&category=Food&sort=low"), [one.pk, three.pk, two.pk])
        self.assertEqual(ids("category=Fiction&format=soft"), [one.pk])
        self.assertEqual(ids("price=500-1000&sort=title"), [one.pk, three.pk])
        self.assertEqual(ids("price=500-1000&format=soft"), [three.pk])
        self.assertEqual(ids("author=Author+One&sort=top"), [one.pk, three.pk])
        self.assertEqual([len(ids(q)) for q in ("", "page=2", "page=99", "max=399", "max=400")], [24, 9, 9, 0, 1])
        self.assertEqual(ids("q=one+food"), [three.pk])
        self.assertNotContains(self.guest.get("/books", {"q": '"><script>', "category": "<img>"}), "><script>")


class Admin(StoreCase):
    def test_staff_can_only_use_what_they_are_given(self):
        admin = self.as_user(self.admin)
        admin.post("/admin/permissions", {"name": "Staff", "email": "s@example.com", "books": "on"})
        link = re.sub(r"^https?://[^/]+", "", OutgoingEmail.objects.get(recipient="s@example.com").link)
        Client().post(link, {"password": PASSWORD})
        s, member = Client(), User.objects.get(email="s@example.com")
        self.assertEqual(s.post("/login", {"email": "s@example.com", "password": PASSWORD}).headers["Location"], "/admin")
        self.assertEqual(s.get("/admin/books").status_code, 200)
        for page in ("orders", "withdrawals", "finance", "finance.csv", "people", "permissions", "activity", "emails", "storefront"):
            self.assertEqual(s.get(f"/admin/{page}").status_code, 403, page)
        self.assertEqual(s.post(f"/admin/permissions/{member.pk}", {"is_admin": "on"}).status_code, 403)
        admin.post(f"/admin/permissions/{member.pk}", {"people": "on"})
        self.assertEqual((s.get("/admin/books").status_code, s.get("/admin/people").status_code), (403, 200))
        s.post(f"/admin/people/{self.admin.pk}", {"status": "suspended"})
        admin.post(f"/admin/permissions/{self.admin.pk}", {})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active and self.admin.is_admin)
        admin.post(f"/admin/people/{member.pk}", {"status": "suspended"})
        self.assertEqual(s.get("/admin").status_code, 302)

    def test_authors_and_guests_stay_out(self):
        self.assertEqual(self.as_user(self.author).get("/admin").status_code, 403)
        self.assertEqual(self.guest.get("/admin").status_code, 302)
        self.assertEqual(self.as_user(self.admin).get("/author").status_code, 403)

    def test_every_admin_page_loads_and_the_log_cannot_be_edited(self):
        self.pay(self.buy(self.book(), "hard"))
        admin = self.as_user(self.admin)
        for page in ("", "/books", "/storefront", "/orders", "/withdrawals", "/finance", "/finance.csv", "/people", f"/people/{self.author.pk}", "/permissions", "/activity", "/activity?q=x&kind=order", "/emails"):
            self.assertEqual(admin.get(f"/admin{page}").status_code, 200, page)
        for change in (lambda: Activity.objects.update(body="x"), lambda: Activity.objects.all().delete()):
            with self.assertRaises(DatabaseError), transaction.atomic():
                change()

    def test_spreadsheet_export_cannot_run_formulas(self):
        self.pay(self.buy(self.book(title="=1+1")))
        self.assertIn("\"'=1+1\"", self.as_user(self.admin).get("/admin/finance.csv").content.decode())

    def test_categories_and_landing_page(self):
        admin, b = self.as_user(self.admin), self.book()

        def home():
            return self.guest.get("/").content.decode()

        def act(category, **data):
            admin.post(f"/admin/storefront/categories/{Category.objects.get(name=category).pk}", data)
        for name in (" New  Voices ", "new voices"):
            admin.post("/admin/storefront/categories", {"name": name})
        self.assertEqual(Category.objects.filter(name__iexact="new voices").count(), 1)
        self.assertNotIn("New Voices", home())
        admin.post(f"/admin/books/{b.pk}", {"category": "New Voices"})
        self.assertIn("New Voices", home())
        act("New Voices", action="delete")
        act("New Voices", action="rename", name="Fresh <Voices>")
        self.assertIn("Fresh &lt;Voices&gt;", home())
        act("Fresh <Voices>", action="up")
        self.assertEqual(Category.objects.get(name="Fresh <Voices>").position, 10)
        act("Fresh <Voices>", action="hide")
        self.assertNotIn("category=Fresh", home())
        self.assertEqual(self.guest.get(f"/books/{b.pk}").status_code, 200)
        act("Farming", action="delete")
        self.assertFalse(Category.objects.filter(name="Farming").exists())
        admin.post(f"/admin/books/{b.pk}", {"pick": "on"})
        admin.post("/admin/storefront", {"headline": "Hello readers", "notice": "Closed on Friday", "shelves": "on"})
        page = home()
        for wanted in ("Hello readers", "Closed on Friday", "Our picks"):
            self.assertIn(wanted, page)
        for gone in ("How much could your book earn", "Not sure what to read"):
            self.assertNotIn(gone, page)


class PagesAndEmail(StoreCase):
    def test_public_pages_load(self):
        for page in ("", "books", "authors", "about", "contact", "sell", "terms", "privacy", "delivery", "returns", "author-terms", "find-order", "login", "register", "forgot", "cart"):
            self.assertEqual(self.guest.get(f"/{page}").status_code, 200, page)
        self.assertContains(self.guest.get("/terms"), "Draft")
        self.assertEqual(self.guest.get("/nothing").status_code, 404)
        self.assertIn("frame-ancestors 'none'", self.guest.get("/").headers["Content-Security-Policy"])

    @override_settings(EMAIL_HOST="smtp.example.com", DEFAULT_FROM_EMAIL="store@example.com")
    def test_emails_are_sent_once_and_retried(self):
        from django.core import mail as outbox
        mail.email("x@example.com", "Hello", "Body <b>", "/cart", mail.PASSWORD_ACTION)
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("down")), self.assertLogs("store", "WARNING"):
            self.assertEqual(mail.send_queued(), 0)
        self.assertEqual(OutgoingEmail.objects.get().status, "queued")
        self.assertEqual((mail.send_queued(), mail.send_queued(), len(outbox.outbox)), (1, 0, 1))
        self.assertIn("Body &lt;b&gt;", outbox.outbox[0].alternatives[0][0])
        self.assertEqual(OutgoingEmail.objects.get().link, "")
