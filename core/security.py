"""Channel isolation; a mobile application key never grants user permissions."""
import hashlib
import hmac

from django.conf import settings
from django.http import HttpResponse
from django.middleware.csrf import CsrfViewMiddleware, InvalidTokenFormat, RejectRequest
from django.utils.cache import patch_vary_headers
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.authentication import JWTAuthentication


class ChannelAuthentication:
    def authenticate(self, request):
        backend = JWTAuthentication() if getattr(request._request, "mobile_api", False) else SessionAuthentication()
        return backend.authenticate(request)

    def authenticate_header(self, request):
        return "Bearer" if getattr(request._request, "mobile_api", False) else None


class APIAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        api = request.path.startswith("/api/")
        request.mobile_api = request.path.startswith("/api/mobile/v1/")
        callback = request.path == "/api/v1/payments/callback/" and request.method == "GET"
        if api and not callback:
            allowed = False
            if request.mobile_api:
                supplied = request.headers.get("X-API-Key", "")
                digest = hashlib.sha256(supplied.encode()).hexdigest()
                allowed = bool(supplied) and any(hmac.compare_digest(digest, value) for value in settings.MOBILE_API_KEY_HASHES)
            elif request.path.startswith("/api/v1/"):
                # Check the CSRF cookie/header even for GET and anonymous carts.
                # Use Django's token parser to support masked tokens and reject malformed input.
                if request.headers.get("Sec-Fetch-Site") != "cross-site":
                    checker = CsrfViewMiddleware(lambda req: HttpResponse())
                    checker.process_request(request)
                    try:
                        checker._check_token(request)
                        allowed = checker.process_view(request, lambda req: HttpResponse(), (), {}) is None
                    except (InvalidTokenFormat, RejectRequest):
                        pass
            if not allowed:
                response = HttpResponse(status=404)
                response["Cache-Control"] = "no-store"
                return response
        response = self.get_response(request)
        if api:
            response["Cache-Control"] = "no-store"
            response["X-Robots-Tag"] = "noindex, nofollow"
            patch_vary_headers(response, ("Cookie", "Authorization", "X-API-Key", "X-CSRFToken"))
        return response
