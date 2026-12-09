import hashlib
import json
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from datetime import timedelta
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from accounts.models import User

KEY = "test-mobile-key-with-high-entropy-for-tests"


@override_settings(MOBILE_API_KEY_HASHES=[hashlib.sha256(KEY.encode()).hexdigest()])
class APISecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.browser = Client(enforce_csrf_checks=True)
        self.mobile = Client(enforce_csrf_checks=True, HTTP_X_API_KEY=KEY)
        self.user = User.objects.create_user("09123456789")

    def post(self, path, data, client=None, **headers):
        return (client or self.mobile).post("/api/mobile/v1/" + path, json.dumps(data), content_type="application/json", **headers)

    def test_direct_web_api_is_empty_for_all_methods(self):
        for method in ("get", "post", "patch", "delete", "options", "head"):
            response = getattr(self.browser, method)("/api/v1/products/")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.content, b"")
            self.assertEqual(response["Cache-Control"], "no-store")

    def test_browser_bootstrap_allows_catalog_but_not_private_profile(self):
        self.browser.get("/")
        token = self.browser.cookies[settings.CSRF_COOKIE_NAME].value
        response = self.browser.get("/api/v1/products/", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(self.browser.get("/api/v1/accounts/profile/", HTTP_X_CSRFTOKEN=token).status_code, 403)
        self.assertEqual(self.browser.get("/api/v1/products/").status_code, 404)
        self.assertEqual(self.browser.get("/api/v1/products/", HTTP_X_CSRFTOKEN="malformed").status_code, 404)

    def test_cross_origin_anonymous_cart_write_rejected(self):
        self.browser.get("/")
        token = self.browser.cookies[settings.CSRF_COOKIE_NAME].value
        response = self.browser.delete("/api/v1/cart/clear/", HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN="https://evil.example")
        self.assertEqual(response.status_code, 404)

    def test_mobile_key_required_even_with_session_or_token(self):
        self.browser.force_login(self.user)
        token = str(AccessToken.for_user(self.user))
        for key in ("", "wrong"):
            response = self.browser.get("/api/mobile/v1/products/", HTTP_X_API_KEY=key, HTTP_AUTHORIZATION="Bearer " + token)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.content, b"")

    @override_settings(MOBILE_API_KEY_HASHES=[])
    def test_mobile_disabled_without_configured_keys(self):
        self.assertEqual(self.mobile.get("/api/mobile/v1/products/").status_code, 404)

    def test_app_key_does_not_authenticate_user_or_accept_session(self):
        self.assertEqual(self.mobile.get("/api/mobile/v1/products/").status_code, 200)
        self.mobile.force_login(self.user)
        self.assertEqual(self.mobile.get("/api/mobile/v1/accounts/profile/").status_code, 401)

    def test_jwt_profile_and_inactive_user(self):
        token = str(AccessToken.for_user(self.user))
        self.assertEqual(self.mobile.get("/api/mobile/v1/accounts/profile/", HTTP_AUTHORIZATION="Bearer " + token).status_code, 200)
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.mobile.get("/api/mobile/v1/accounts/profile/", HTTP_AUTHORIZATION="Bearer " + token).status_code, 401)

    def test_expired_and_forged_tokens(self):
        token = AccessToken.for_user(self.user)
        token.set_exp(from_time=timezone.now() - timedelta(hours=1), lifetime=timedelta(seconds=1))
        for value in (str(token), "forged"):
            self.assertEqual(self.mobile.get("/api/mobile/v1/accounts/profile/", HTTP_AUTHORIZATION="Bearer " + value).status_code, 401)

    @patch("accounts.views.generate_otp", return_value="123456")
    @patch("accounts.views.send_otp_sms")
    def test_mobile_otp_tokens_without_csrf_or_browser_session(self, sender, generator):
        self.assertEqual(self.post("accounts/otp/request/", {"phone_number": self.user.phone_number}).status_code, 200)
        payload = {"phone_number": self.user.phone_number, "otp": "123456"}
        response = self.post("accounts/otp/verify/", payload)
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())
        self.assertIn("refresh", response.json())
        self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)
        self.assertEqual(self.post("accounts/otp/verify/", payload).status_code, 400)

    def test_refresh_rotation_replay_and_logout(self):
        refresh = str(RefreshToken.for_user(self.user))
        response = self.post("accounts/token/refresh/", {"refresh": refresh})
        self.assertEqual(response.status_code, 200)
        rotated = response.json()["refresh"]
        self.assertNotEqual(refresh, rotated)
        self.assertEqual(self.post("accounts/token/refresh/", {"refresh": refresh}).status_code, 401)
        self.assertEqual(self.post("accounts/logout/", {"refresh": rotated}).status_code, 200)
        self.assertEqual(self.post("accounts/token/refresh/", {"refresh": rotated}).status_code, 401)

    def test_payment_callback_remains_accessible_without_credentials(self):
        response = self.browser.get("/api/v1/payments/callback/")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_user_cannot_read_other_users_orders_or_change_status(self):
        from orders.models import Order
        other = User.objects.create_user("09123456788")
        order = Order.objects.create(user=other, original_price=100, total_price=100, shipping_method="tipax")
        headers = {"HTTP_AUTHORIZATION": "Bearer " + str(AccessToken.for_user(self.user))}
        self.assertEqual(self.mobile.get(f"/api/mobile/v1/orders/{order.id}/", **headers).status_code, 404)
        self.assertEqual(self.mobile.patch(f"/api/mobile/v1/orders/{order.id}/status/", "{}", content_type="application/json", **headers).status_code, 403)

    def test_mobile_cart_checkout_and_order_keep_session_with_jwt(self):
        from products.models import Category, Color, Product
        from addresses.models import Address
        category = Category.objects.create(name="Test", slug="test")
        color = Color.objects.create(name="Blue")
        product = Product.objects.create(category=category, name="Notebook", slug="book", sku="BOOK", price=100000, stock=5)
        product.colors.add(color)
        profile = self.user.profile
        profile.first_name, profile.last_name = "Test", "Customer"
        profile.save()
        address = Address.objects.create(user=self.user, title="Home", recipient_name="Test Customer", phone=self.user.phone_number,
                                         state="Tehran", city="Tehran", postal_code="1234567890", complete_address="Test street")
        response = self.post("cart/items/", {"product_id": product.id, "color_id": color.id, "quantity": 2})
        self.assertEqual(response.status_code, 201)
        self.assertIn(settings.SESSION_COOKIE_NAME, response.cookies)
        headers = {"HTTP_AUTHORIZATION": "Bearer " + str(AccessToken.for_user(self.user))}
        payload = {"address_id": address.id, "shipping_method": "tipax", "payment_method": "online"}
        self.assertEqual(self.post("checkout/", payload, **headers).status_code, 200)
        response = self.post("orders/create/", payload, **headers)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["order"]["price"]["total_price"], 200000)
        self.assertEqual(self.mobile.get("/api/mobile/v1/orders/", **headers).status_code, 200)

    def test_mobile_otp_ip_limit_is_enforced(self):
        with override_settings(OTP_REQUESTS_PER_IP_HOUR=0), patch("accounts.views.send_otp_sms") as sender:
            self.assertEqual(self.post("accounts/otp/request/", {"phone_number": self.user.phone_number}).status_code, 429)
            sender.assert_not_called()
