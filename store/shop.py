"""The browse page: side filters, sorting and results."""
import re
from collections import Counter
from urllib.parse import urlencode

SORTS = {"new": "Newest", "top": "Top sellers", "low": "Price: low to high", "high": "Price: high to low", "title": "Title: A to Z"}
FORMATS = {"soft": "Soft copy", "hard": "Printed copy"}
RANGES = ["0-500", "500-1000", "1000-2000", "2000-"]
PER_PAGE = 24


def price_name(value):
    low, high = (int(p or 0) for p in value.split("-"))
    return f"Over KES {low:,}" if not high else f"KES {low:,} to {high:,}" if low else f"Up to KES {high:,}"


def browse(books, query, categories):
    """books: Book objects with `sold`. query: request.GET. Returns the template's context."""
    def many(key):
        return list(dict.fromkeys(v.strip()[:80] for v in query.getlist(key) if v.strip()))[:20]

    def one(key):
        return (many(key) or [""])[0]

    f = {"q": one("q"), "category": many("category"), "author": many("author"), "format": one("format") if one("format") in FORMATS else "",
         "price": one("price") if re.fullmatch(r"[0-9]{1,6}-[0-9]{0,6}", one("price")) else "", "sort": one("sort") if one("sort") in SORTS else "new"}
    if not f["price"] and re.fullmatch(r"[1-9][0-9]{0,5}", one("max")):
        f["price"] = f"0-{one('max')}"
    low, high = (int(p or 0) * 100 for p in f["price"].split("-")) if f["price"] else (0, 0)
    words = f["q"].lower().split()

    def prices(b):
        return [p for p in ([b.price_of(f["format"])] if f["format"] else [b.soft_price, b.hard_price]) if p]

    tests = {
        "q": lambda b: all(w in f"{b.title} {b.author.name} {b.category.name}".lower() for w in words),
        "category": lambda b: not f["category"] or b.category.name in f["category"],
        "author": lambda b: not f["author"] or b.author.name in f["author"],
        "format": lambda b: bool(prices(b)),
        "price": lambda b: not f["price"] or any(p >= low and (not high or p <= high) for p in prices(b)),
    }

    def match(skip=None):
        # Each count answers "how many would I get if I picked this?", so it ignores its own group.
        return [b for b in books if all(test(b) for key, test in tests.items() if key != skip)]

    found = sorted(match(), key=lambda b: -b.pk)
    order = {"top": lambda b: -b.sold, "low": lambda b: min(prices(b)), "high": lambda b: -min(prices(b)), "title": lambda b: b.title.lower()}
    if f["sort"] in order:
        found.sort(key=order[f["sort"]])

    def link(**changes):
        pairs = [(k, x) for k, v in {**f, **changes}.items() for x in (v if isinstance(v, list) else [v])
                 if x and not (k == "sort" and x == "new") and not (k == "page" and x < 2)]
        return "/books" + (f"?{urlencode(pairs)}" if pairs else "")

    pages = max(1, -(-len(found) // PER_PAGE))
    page = min(pages, max(1, int(one("page")) if re.fullmatch(r"[0-9]{1,6}", one("page")) else 1))
    start = (page - 1) * PER_PAGE
    by_category = Counter(b.category.name for b in match("category"))
    by_author = Counter(b.author.name for b in match("author"))
    any_format = match("format")

    def option(value, label, on, n=None):
        return {"value": value, "label": label, "on": on, "n": n, "none": n == 0 and not on}

    chips = [(f'"{f["q"]}"', link(q=""))] if f["q"] else []
    chips += [(c, link(category=[x for x in f["category"] if x != c])) for c in f["category"]]
    chips += [(FORMATS[f["format"]], link(format=""))] if f["format"] else []
    chips += [(price_name(f["price"]), link(price=""))] if f["price"] else []
    chips += [(a, link(author=[x for x in f["author"] if x != a])) for a in f["author"]]
    shown = found[start:start + PER_PAGE]
    for b in shown:
        b.shown_price, b.shown_from = min(prices(b)), len(prices(b)) > 1
    return {
        "heading": f["category"][0] if len(f["category"]) == 1 else f'Results for "{f["q"]}"' if f["q"] else "Top sellers" if f["sort"] == "top" else "All books",
        "q": f["q"], "chips": chips, "books": shown, "count": len(found), "first": start + 1, "last": start + len(shown),
        "groups": [
            ("Category", "checkbox", "category", [option(c, c, c in f["category"], by_category[c]) for c in dict.fromkeys([*categories, *f["category"]])]),
            ("Format", "radio", "format", [option("", "Any format", not f["format"]), *[option(k, t, f["format"] == k, sum(bool(b.price_of(k)) for b in any_format)) for k, t in FORMATS.items()]]),
            ("Price", "radio", "price", [option("", "Any price", not f["price"]), *[option(r, price_name(r), f["price"] == r) for r in dict.fromkeys([*RANGES, *([f["price"]] if f["price"] else [])])]]),
            ("Author", "checkbox", "author", [option(a, a, a in f["author"], by_author[a]) for a in sorted({b.author.name for b in books}, key=str.lower)]),
        ],
        "sorts": [(k, t, k == f["sort"]) for k, t in SORTS.items()], "page": page, "pages": pages,
        "previous": link(page=page - 1) if page > 1 else "", "following": link(page=page + 1) if page < pages else "",
    }
