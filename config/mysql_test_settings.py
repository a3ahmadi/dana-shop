"""Disposable GitHub MySQL service only. Never use as production settings."""
from .test_settings import *  # noqa: F403

DATABASES = {'default': {
    'ENGINE': 'django.db.backends.mysql',
    'NAME': 'deploy_test',
    'USER': 'root',
    'PASSWORD': 'ci-only-password',
    'HOST': '127.0.0.1',
    'PORT': '3306',
    'OPTIONS': {
        'init_command': "SET SESSION sql_mode = CONCAT_WS(',', @@SESSION.sql_mode, 'STRICT_TRANS_TABLES')",
    },
}}
