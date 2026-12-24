"""Photos behind the landing page headline. All are free to use under the Unsplash License.

To change one, open a photo on unsplash.com, copy its address on images.unsplash.com up to the question mark,
and update the credit. `focus` is the side of the photo to keep in view on narrow screens: left, middle or right.
Use shift for a photo whose subject is in the middle: it moves them right, clear of the headline on wide screens.
"""
SIZES = (800, 1280, 1920)

PHOTOS = [
    {"id": "photo-1612477954469-c6a60de89802", "by": "Alexandra Fuller", "page": "https://unsplash.com/photos/wkgv7I2VTzM", "focus": "right"},
    {"id": "photo-1550399105-c4db5fb85c18", "by": "Ed Robertson", "page": "https://unsplash.com/photos/eeSdJfLfx1A", "focus": "middle"},
    {"id": "photo-1525715843408-5c6ec44503b1", "by": "Seven Shooter", "page": "https://unsplash.com/photos/hPKTYwJ4FUo", "focus": "shift"},
    {"id": "photo-1513185041617-8ab03f83d6c5", "by": "Rey Seven", "page": "https://unsplash.com/photos/_nm_mZ4Cs2I", "focus": "middle"},
]


def slides():
    def url(photo, width):
        return f"https://images.unsplash.com/{photo['id']}?auto=format&fit=crop&q=70&w={width}"
    return [{**p, "src": url(p, 1280), "srcset": ", ".join(f"{url(p, w)} {w}w" for w in SIZES)} for p in PHOTOS]
