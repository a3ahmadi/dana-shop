from django.test import TestCase, override_settings
from rest_framework_simplejwt.backends import TokenBackend
from rest_framework_simplejwt.exceptions import TokenBackendError

from accounts.models import User
from accounts.services import hash_otp

OLD = 'old-test-fixture-only-' * 4
NEW = 'new-test-fixture-only-' * 4


class KeyRotationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('09123450011', password='test-password')

    def test_trusted_fallback_preserves_session_and_password(self):
        with override_settings(SECRET_KEY=OLD, SECRET_KEY_FALLBACKS=[]):
            self.client.force_login(self.user)
        with override_settings(SECRET_KEY=NEW, SECRET_KEY_FALLBACKS=[OLD]):
            response = self.client.get('/')
            self.assertTrue(response.wsgi_request.user.is_authenticated)
            self.assertEqual(self.client.session['_auth_user_hash'], self.user.get_session_auth_hash())
            self.assertTrue(self.user.check_password('test-password'))

    def test_no_fallback_rejects_old_session(self):
        with override_settings(SECRET_KEY=OLD, SECRET_KEY_FALLBACKS=[]):
            self.client.force_login(self.user)
        with override_settings(SECRET_KEY=NEW, SECRET_KEY_FALLBACKS=[]):
            response = self.client.get('/')
            self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_django_fallback_does_not_make_old_jwt_valid(self):
        token = TokenBackend('HS256', signing_key=OLD).encode({'user_id': 'test-only'})
        with override_settings(SECRET_KEY=NEW, SECRET_KEY_FALLBACKS=[OLD]):
            with self.assertRaises(TokenBackendError):
                TokenBackend('HS256', signing_key=NEW).decode(token)

    def test_old_otp_hash_is_invalid_after_rotation(self):
        with override_settings(SECRET_KEY=OLD):
            old = hash_otp('123456')
        with override_settings(SECRET_KEY=NEW):
            self.assertNotEqual(old, hash_otp('123456'))
