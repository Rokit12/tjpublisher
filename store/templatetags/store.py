from django import template
from django.utils import timezone
from django.utils.html import format_html

from store import covers
from store.utils import kes as format_kes

register = template.Library()


@register.filter
def kes(cents):
    return format_kes(cents or 0)


@register.filter
def shillings(cents):
    return (cents or 0) // 100


@register.filter
def day(value):
    return f"{timezone.localtime(value):%-d %b %Y}" if value else ""


@register.filter
def moment(value):
    return f"{timezone.localtime(value):%-d %b, %H:%M}"


@register.filter
def kind(value):
    return "Soft copy" if value == "soft" else "Printed copy"


@register.filter
def get(mapping, key):
    return mapping.get(key)


@register.simple_tag
def cover(book):
    if getattr(book, "cover", ""):
        return format_html('<img class="cover" src="/covers/{}" alt="Cover of {}">', book.cover, book.title)
    return covers.cover(book.pk, book.title, book.author.name)


@register.simple_tag
def blank_cover(number):
    return covers.cover(number, "", "")


@register.simple_tag
def tile(category, number):
    return covers.tile(category.name, category.n, number)


@register.simple_tag
def missing(value, label):
    """A company detail, or a highlighted blank for the publisher to fill in."""
    return value or format_html("<mark>[{}]</mark>", label)
