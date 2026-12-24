from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpResponse

from .utils import UserError, go, next_of

# Chrome applies form-action to the redirect after checkout, so Paystack is listed.
POLICY = ("default-src 'self'; img-src 'self' https://images.unsplash.com; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
          "form-action 'self' https://checkout.paystack.com")
MAX_BODY, MAX_UPLOAD_BODY = 1024 * 1024, 125 * 1024 * 1024


class SizeLimitMiddleware:
    """Refuse huge requests before anything reads them. Only the book upload page takes large ones."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            size = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            return HttpResponse(status=400)
        if size > (MAX_UPLOAD_BODY if request.path == "/author/books" and settings.SESSION_COOKIE_NAME in request.COOKIES else MAX_BODY):
            return HttpResponse("That is too large.", status=413, headers={"Connection": "close"})
        return self.get_response(request)


class StoreMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", POLICY)
        response.headers.setdefault("Cache-Control", "private, no-cache")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        return response

    def process_exception(self, request, exception):
        """Show a UserError on the page the person came from."""
        if not isinstance(exception, UserError):
            return None
        back = urlsplit(request.META.get("HTTP_REFERER", ""))
        to = next_of(back.path) if back.netloc == request.get_host() else ""
        return go(request, to or (request.user.home if request.user.is_authenticated else "/"), error=str(exception))
