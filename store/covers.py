"""Draws patterned covers and category tiles for books without a cover image."""
import math
from functools import lru_cache
from urllib.parse import quote

from django.utils.html import escape
from django.utils.safestring import mark_safe

# background, two pattern colours, and whether the text on it is dark
LOOKS = [
    ("#0f4c5c", "#ffb81c", "#ffffff", 0), ("#c4122f", "#ffd9d2", "#ffb81c", 0), ("#1d1a26", "#ffb81c", "#ff6b4a", 0), ("#1b6e4b", "#ffd45c", "#ffffff", 0),
    ("#ffffff", "#c4122f", "#1d1a26", 1), ("#2340a8", "#ffd45c", "#ff9fb0", 0), ("#ffc9d2", "#c4122f", "#2340a8", 1), ("#ff7a50", "#1d1a26", "#ffe08a", 1),
]


def _rows(width, shape):
    return "".join(shape(x * width, 110 + y * 38, (x + y) % 2) for y in range(5) for x in range(math.ceil(200 / width)))


def _sun(a, b):
    def at(n):
        r = n * math.pi / 16
        return f"{100 - 240 * math.cos(r):.1f} {300 - 240 * math.sin(r):.1f}"
    rays = "".join(f'<path d="M100 300L{at(i)}L{at(i + 1)}z" fill="{a}"/>' for i in range(1, 16, 2))
    return f'<svg x="0" y="112" width="200" height="188" viewBox="0 112 200 188">{rays}<circle cx="100" cy="300" r="62" fill="{b}"/></svg>'


ART = [
    lambda a, b: _rows(50, lambda x, y, o: f'<circle cx="{x + 25}" cy="{y + 38}" r="24" fill="{a if o else b}"/><circle cx="{x + 25}" cy="{y + 38}" r="13" fill="{b if o else a}"/>'),
    lambda a, b: _rows(40, lambda x, y, o: f'<path d="M{x + 20} {y}l18 19-18 19-18-19z" fill="{a if o else b}"/>'),
    lambda a, b: _rows(50, lambda x, y, o: f'<path d="M{x} {y + 38}l25-32 25 32z" fill="{a if o else b}"/>'),
    lambda a, b: _rows(40, lambda x, y, o: f'<path d="M{x + 4} {y + 34}v-14a16 16 0 0 1 32 0v14z" fill="{a if o else b}"/>'),
    lambda a, b: _rows(40, lambda x, y, o: f'<path d="M{x + 4} {y + 34}q0-30 32-30q0 30-32 30z" fill="{a if o else b}"/>'),
    _sun,
    lambda a, b: _rows(50, lambda x, y, o: f'<path d="M{x} {y + 4}h50a50 34 0 0 1-50 34z" fill="{a if o else b}"/>'),
]


@lru_cache(maxsize=256)
def _picture(n, box):
    background, a, b, _ = LOOKS[n % len(LOOKS)]
    return f'<svg viewBox="{box}" preserveAspectRatio="xMidYMid slice" aria-hidden="true"><path fill="{background}" d="M0 0h200v300H0z"/>{ART[(n * 3 + 1) % len(ART)](a, b)}'


def cover(pk, title, author):
    n = pk % (len(LOOKS) * len(ART))  # the pattern repeats after this many, which keeps the cache small
    pale = "pale" if LOOKS[pk % len(LOOKS)][3] else ""
    return mark_safe(f'<div class="cover made {pale}" aria-hidden="true">{_picture(n, "0 0 200 300")}<path fill="#000" opacity=".18" d="M0 0h7v300H0z"/></svg>'
                     f"<strong>{escape(title)}</strong><span>{escape(author)}</span></div>")


def tile(name, count, n):
    pale = "pale" if LOOKS[n % len(LOOKS)][3] else ""
    return mark_safe(f'<a class="tile {pale}" href="/books?category={quote(name)}">{_picture(n, "0 38 200 155")}</svg><strong>{escape(name)}</strong><span>{count} {"book" if count == 1 else "books"}</span></a>')
