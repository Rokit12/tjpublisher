"""What the admin can change about the public pages without touching code."""
from .models import Setting

DEFAULTS = {
    "headline": "Find your next book, and meet who wrote it",
    "intro": "Pay with M-Pesa or card. Download it now, or have a printed copy delivered.",
    "notice": "", "shelves": "on", "finder": "on", "spotlight": "on", "earn": "on", "questions": "on",
}
SECTIONS = {
    "shelves": "Book shelves: Our picks, Top sellers, Just added", "finder": 'Book finder: "Not sure what to read?"',
    "spotlight": "Author spotlight", "earn": "Earnings calculator for authors", "questions": "Common questions",
}


def read():
    return {**DEFAULTS, **dict(Setting.objects.values_list("key", "value"))}


def save(key, value):
    Setting.objects.update_or_create(key=key, defaults={"value": value})
