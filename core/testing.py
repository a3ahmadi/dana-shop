from django.conf import settings
from django.middleware.csrf import _get_new_csrf_string
from django.test import Client, TestCase


class BrowserClient(Client):
    """Existing workflow tests act like the JS client, with real CSRF credentials."""
    def generic(self, method, path, *args, **kwargs):
        if str(path).startswith("/api/v1/"):
            if settings.CSRF_COOKIE_NAME not in self.cookies:
                self.cookies[settings.CSRF_COOKIE_NAME] = _get_new_csrf_string()
            kwargs.setdefault("HTTP_X_CSRFTOKEN", self.cookies[settings.CSRF_COOKIE_NAME].value)
        return super().generic(method, path, *args, **kwargs)


class BrowserTestCase(TestCase):
    client_class = BrowserClient
