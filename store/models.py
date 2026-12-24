"""All money is stored as whole cents (KES 1 = 100)."""
import secrets

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

PERMISSIONS = {
    "books": "Books: review, approve and hide",
    "storefront": "Storefront: categories and landing page",
    "orders": "Orders: deliveries, refunds and emails",
    "withdrawals": "Withdrawals: start, authorize and decline",
    "finance": "Finance: view and export figures",
    "people": "People: view and suspend accounts",
    "activity": "Activity: view the full log",
}


def new_token():
    return secrets.token_hex(24)


def choices(*values):
    return [(v, v) for v in values]


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra):
        user = self.model(email=email.strip().lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        return self.create_user(email, password, role=User.STAFF, is_admin=True, **extra)

    def get_by_natural_key(self, email):
        return self.get(email=email.strip().lower())


class User(AbstractBaseUser):
    BUYER, AUTHOR, STAFF = "buyer", "author", "publisher"
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=80)
    role = models.CharField(max_length=10, choices=choices(BUYER, AUTHOR, STAFF), default=BUYER)
    is_active = models.BooleanField(default=True)
    is_admin = models.BooleanField(default=False)
    perms = models.CharField(max_length=200, blank=True)
    payout_phone = models.CharField(max_length=15, blank=True)
    payout_hold_until = models.DateTimeField(null=True, blank=True)
    totp_secret = models.CharField(max_length=300, blank=True)  # encrypted, see store/twostep.py
    totp_step = models.BigIntegerField(default=0)
    recovery_codes = models.JSONField(default=list, blank=True)
    last_ip = models.CharField(max_length=60, blank=True)
    bio = models.TextField(max_length=600, blank=True)
    terms_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    objects = UserManager()
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]

    def __str__(self):
        return self.name

    @property
    def allowed(self):
        """The admin sections this person may use. Only full admins manage permissions."""
        if self.role != self.STAFF or not self.is_active:
            return []
        if self.is_admin:
            return [*PERMISSIONS, "permissions"]
        return [p for p in PERMISSIONS if p in self.perms.split(",")]

    def can(self, permission):
        return permission in self.allowed

    @property
    def status(self):
        return "active" if self.is_active else "suspended"

    @property
    def home(self):
        return {self.AUTHOR: "/author", self.STAFF: "/admin"}.get(self.role, "/books")


class Category(models.Model):
    name = models.CharField(max_length=40)
    position = models.PositiveIntegerField(default=0)
    visible = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [models.UniqueConstraint(Lower("name"), name="category_name_unique")]

    def __str__(self):
        return self.name


class BookQuerySet(models.QuerySet):
    def on_sale(self):
        return self.filter(status="approved", author__is_active=True).select_related("author", "category")

    def with_sold(self):
        return self.annotate(sold=models.functions.Coalesce(models.Sum("orders__qty", filter=Q(orders__status="paid")), 0))


class Book(models.Model):
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="books")
    title = models.CharField(max_length=150)
    description = models.TextField(max_length=3000)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="books")
    soft_price = models.PositiveIntegerField(null=True, blank=True)
    hard_price = models.PositiveIntegerField(null=True, blank=True)
    file = models.CharField(max_length=60, blank=True)   # name inside DATA_DIR/files, never served directly
    cover = models.CharField(max_length=60, blank=True)  # name inside DATA_DIR/covers
    status = models.CharField(max_length=10, choices=choices("pending", "approved", "rejected", "hidden"), default="pending")
    featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    objects = BookQuerySet.as_manager()

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(soft_price__isnull=False) | Q(hard_price__isnull=False), name="book_has_a_price")]

    def __str__(self):
        return self.title

    @property
    def lowest(self):
        return min(p for p in (self.soft_price, self.hard_price) if p)

    def price_of(self, kind):
        return self.hard_price if kind == "hard" else self.soft_price


class CartItem(models.Model):
    owner = models.CharField(max_length=60, db_index=True)  # u:<user id>, or s:<random id> for a guest
    book = models.ForeignKey(Book, on_delete=models.CASCADE)
    format = models.CharField(max_length=4, choices=choices("soft", "hard"))
    qty = models.PositiveSmallIntegerField(default=1)
    added_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["added_at", "id"]
        constraints = [models.UniqueConstraint(fields=["owner", "book", "format"], name="cart_one_line_each")]


class Checkout(models.Model):
    """One payment. It holds one or more order lines."""
    ref = models.CharField(max_length=60, unique=True)
    token = models.CharField(max_length=60, unique=True, default=new_token)
    buyer = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="checkouts")
    name = models.CharField(max_length=80)
    email = models.EmailField()
    phone = models.CharField(max_length=15, blank=True)
    address = models.CharField(max_length=300, blank=True)
    delivery = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=choices("pending", "paid"), default="pending")
    fee = models.PositiveIntegerField(null=True, blank=True)
    channel = models.CharField(max_length=30, blank=True)
    pay_url = models.URLField(max_length=500, blank=True)
    cart_owner = models.CharField(max_length=60, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    paid_at = models.DateTimeField(null=True, blank=True)


class Order(models.Model):
    """One book in a checkout, with its own author and shares."""
    checkout = models.ForeignKey(Checkout, on_delete=models.PROTECT, related_name="orders")
    book = models.ForeignKey(Book, on_delete=models.PROTECT, related_name="orders")
    format = models.CharField(max_length=4, choices=choices("soft", "hard"))
    qty = models.PositiveSmallIntegerField(default=1)
    price = models.PositiveIntegerField()              # unit price times quantity
    delivery = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=choices("pending", "paid", "refunded"), default="pending")
    fee = models.PositiveIntegerField(null=True, blank=True)
    author_share = models.PositiveIntegerField(null=True, blank=True)
    publisher_share = models.PositiveIntegerField(null=True, blank=True)
    fulfilment = models.CharField(max_length=10, blank=True, choices=choices("to send", "sent", "delivered"))
    created_at = models.DateTimeField(default=timezone.now)
    paid_at = models.DateTimeField(null=True, blank=True)


class Withdrawal(models.Model):
    ref = models.CharField(max_length=60, unique=True)
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="withdrawals")
    amount = models.PositiveIntegerField()
    phone = models.CharField(max_length=15)
    status = models.CharField(max_length=10, choices=choices("requested", "processing", "paid", "declined", "failed"), default="requested")
    note = models.CharField(max_length=250, blank=True)
    requested_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    decided_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)


class LedgerEntry(models.Model):
    """An author's balance is the sum of these. Only store/money.py writes them."""
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="ledger")
    order = models.ForeignKey(Order, null=True, on_delete=models.PROTECT, related_name="ledger")
    withdrawal = models.ForeignKey(Withdrawal, null=True, on_delete=models.PROTECT, related_name="ledger")
    type = models.CharField(max_length=10, choices=choices("sale", "refund", "withdrawal", "returned"))
    amount = models.IntegerField()
    available_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["author", "available_at"])]
        # The database itself refuses to credit or debit the same thing twice.
        constraints = [
            models.UniqueConstraint(fields=["type", "order"], name="ledger_once_per_order"),
            models.UniqueConstraint(fields=["type", "withdrawal"], name="ledger_once_per_withdrawal"),
        ]


class Notification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    body = models.CharField(max_length=400)
    link = models.CharField(max_length=200)
    read = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)


class OutgoingEmail(models.Model):
    recipient = models.EmailField()
    subject = models.CharField(max_length=200)
    body = models.TextField()
    link = models.CharField(max_length=500, blank=True)
    action = models.CharField(max_length=60)
    status = models.CharField(max_length=10, choices=choices("queued", "sending", "sent", "failed", "not sent"))
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)


class Activity(models.Model):
    """The activity log. A database trigger blocks changes and deletions (migration 0002)."""
    actor = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="activity")
    actor_name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=choices("account", "book", "order", "finance", "access"))
    body = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)


class Throttle(models.Model):
    """Counts attempts in the database, so every server process shares the same limit."""
    key = models.CharField(max_length=64, primary_key=True)
    count = models.PositiveIntegerField(default=1)
    resets_at = models.DateTimeField(db_index=True)


class Setting(models.Model):
    key = models.CharField(max_length=30, primary_key=True)
    value = models.CharField(max_length=300, blank=True)
