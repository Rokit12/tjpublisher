from django.core.management.base import BaseCommand, CommandError
from django.db.models import F, Sum

from store.mail import alert_user
from store.models import Checkout, LedgerEntry, Order, User, Withdrawal


class Command(BaseCommand):
    help = "Check that orders, balances and withdrawals agree. Run it daily from cron: it alerts full admins about a problem."

    def problems(self):
        for c in Checkout.objects.annotate(lines=Sum("orders__total")).exclude(total=F("lines")):
            yield f"Checkout {c.ref} does not add up to its order lines."
        for o in Order.objects.exclude(status="pending").annotate(credited=Sum("ledger__amount")).select_related("checkout"):
            if o.checkout.status != "paid":
                yield f"Order {o.pk} is {o.status}, but its checkout was never paid."
            if (o.credited or 0) != (o.author_share if o.status == "paid" else 0):
                yield f"Order {o.pk} credited its author the wrong amount."
        for e in LedgerEntry.objects.filter(order__status="pending"):
            yield f"Unpaid order {e.order_id} credited an author."
        for w in Withdrawal.objects.annotate(moved=Sum("ledger__amount")):
            if (w.moved or 0) != (0 if w.status in ("declined", "failed") else -w.amount):
                yield f"Withdrawal {w.ref} does not match the author's balance."

    def handle(self, *args, **options):
        found = list(self.problems())
        if not found:
            self.stdout.write("Everything adds up.")
            return
        for user in User.objects.filter(is_admin=True, is_active=True):
            alert_user(user, f"The daily money check found {len(found)} problem(s). First: {found[0]} Pause withdrawals until it is explained.", "/admin/finance", "Money check failed")
        raise CommandError("\n".join(found))
