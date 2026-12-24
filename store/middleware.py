from urllib.parse import urlsplit

from .utils import UserError, go

# Chrome applies form-action to the redirect after checkout, so Paystack is listed.
POLICY = ("default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
          "form-action 'self' https://checkout.paystack.com")


class StoreMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", POLICY)
        response.headers.setdefault("Cache-Control", "private, no-cache")
        return response

    def process_exception(self, request, exception):
        """Show a UserError on the page the person came from."""
        if not isinstance(exception, UserError):
            return None
        back = urlsplit(request.META.get("HTTP_REFERER", ""))
        if back.netloc == request.get_host() and back.path:
            return go(request, back.path, error=str(exception))
        return go(request, request.user.home if request.user.is_authenticated else "/", error=str(exception))
