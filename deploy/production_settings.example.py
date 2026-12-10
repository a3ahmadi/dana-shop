"""Copy OUTSIDE the repo to ~/.config/dana-shop/production_settings.py.

Transfer the REAL production overrides from current host settings. Do not copy
example credentials, and do not change Passenger to this module until reviewed.
"""
from config.settings import *  # noqa: F403

# Replace with the existing production DATABASES configuration using a private editor.
# Include existing OPTIONS (TLS, charset, etc.) as appropriate.
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': 'REPLACE_WITH_EXISTING_DATABASE',
        'USER': 'REPLACE_WITH_EXISTING_USER',
        'PASSWORD': 'REPLACE_WITH_EXISTING_PASSWORD',
        'HOST': 'localhost',
        'PORT': '3306',
        'OPTIONS': {
            # Add strict mode to the existing session modes without changing globals.
            'init_command': "SET SESSION sql_mode = CONCAT_WS(',', @@SESSION.sql_mode, 'STRICT_TRANS_TABLES')",
        },
    }
}
# Also preserve other host-specific overrides (cache, payments, email, etc.).
