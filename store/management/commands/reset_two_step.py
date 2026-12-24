from django.core.management.base import BaseCommand, CommandError

from store import twostep
from store.audit import log
from store.models import User


class Command(BaseCommand):
    help = "Turn off two-step login for someone who lost their phone and recovery codes."

    def add_arguments(self, parser):
        parser.add_argument("email")

    def handle(self, *args, email, **options):
        user = User.objects.filter(email=email.strip().lower()).first()
        if not user:
            raise CommandError("No account has that email.")
        twostep.turn_off(user)
        log(None, "access", f"Two-step login reset for {user.name} from the server")
        self.stdout.write("Done. They will be asked to set it up again.")
