"""Deterministic tests without production secrets, HTTPS redirects or Redis."""
import os
os.environ.setdefault("DJANGO_SECRET_KEY", "tests-only-abcdefghijklmnopqrstuvwxyz-0123456789-abcdefgh")
os.environ.setdefault("DJANGO_DEBUG", "true")
from .settings import *  # noqa: F403

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
