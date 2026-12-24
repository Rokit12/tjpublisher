from django.core.management.base import BaseCommand

from store.mail import send_queued


class Command(BaseCommand):
    help = "Send waiting emails and retry failed ones. Run it every few minutes from cron."

    def handle(self, *args, **options):
        self.stdout.write(f"Sent {send_queued()}.")
