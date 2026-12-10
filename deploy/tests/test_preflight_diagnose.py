import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('preflight_test_worker', ROOT / 'worker.py')
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class PreflightDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.app, self.state, self.private = (self.root / p for p in ('app', 'state', 'private'))
        for path in (self.app / 'config', self.state, self.private):
            path.mkdir(parents=True)
        self.source = (
            "from pathlib import Path\nDEBUG=False\nSECRET_KEY='test-only-not-production'\n"
            "BASE_DIR=Path(__file__).resolve().parent.parent\n"
            "DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':BASE_DIR/'must-not-create.sqlite3'}}\n"
            "MEDIA_ROOT=BASE_DIR/'media'\nSTATIC_ROOT=BASE_DIR/'staticfiles'\n"
            "CACHES={'default':{'BACKEND':'unavailable.redis.Backend','LOCATION':'redis://do-not-connect:6379/1'}}\n"
            "STORAGES={'default':{'BACKEND':'unavailable.storage.Backend'}}\n"
            "INSTALLED_APPS=['do_not_initialize_apps']\n"
        )
        (self.app / 'config/__init__.py').write_text('')
        (self.app / 'config/settings.py').write_text(self.source)
        (self.private / 'production_settings.py').write_text('from config.settings import *\n')
        (self.private / 'production_settings.py').chmod(0o600)
        self.instance = object.__new__(worker.Worker)
        self.instance.app, self.instance.state = self.app, self.state
        self.instance.python = sys.executable
        self.instance.config_path = self.private / 'config.json'
        self.instance.cfg = {'app_dir': str(self.app), 'state_dir': str(self.state),
                             'DEPLOY_ENABLED': False, 'expected_database_engine': 'django.db.backends.sqlite3'}
        self.instance.config_path.write_text(json.dumps(self.instance.cfg))
        self.instance.env = {**os.environ, 'DJANGO_SETTINGS_MODULE': 'production_settings',
                             'PYTHONPATH': str(self.private)}
        self.instance.manifest = self.state / 'manifest.json'
        self.refresh_manifest()

    def tearDown(self):
        self.assertFalse((self.app / 'must-not-create.sqlite3').exists())
        self.assertFalse((self.app / 'media').exists())
        self.assertEqual(list(self.app.rglob('__pycache__')), [])
        self.assertFalse((self.state / 'maintenance').exists())
        self.temporary.cleanup()

    def files(self, source=None):
        return {'config/__init__.py': b'', 'config/settings.py': (source or self.source).encode()}

    def refresh_manifest(self):
        files = {name: hashlib.sha256((self.app / name).read_bytes()).hexdigest()
                 for name in ('config/__init__.py', 'config/settings.py')}
        self.instance.manifest.write_text(json.dumps({'sha': None, 'files': files}))

    def diagnose(self, source=None):
        before = self.instance.manifest.read_bytes()
        with patch.object(self.instance, 'git', return_value=b'a' * 40), \
                patch.object(self.instance, 'files_at', return_value=self.files(source)), \
                patch.object(self.instance, 'database') as database:
            result = self.instance.diagnose_preflight()
        database.assert_not_called()
        self.assertEqual(before, self.instance.manifest.read_bytes())
        self.assertNotIn('_signature', json.dumps(result))
        self.assertNotIn('test-only-not-production', json.dumps(result))
        return result

    def test_no_storage_cache_app_registry_or_database_initialization(self):
        result = self.diagnose()
        self.assertTrue(result['success'], result)
        self.instance.validate_candidate(self.files())

    def test_debug_guard_explains_current_failure_and_remains_enforced(self):
        source = self.source.replace('DEBUG=False', 'DEBUG=True')
        (self.app / 'config/settings.py').write_text(source)
        self.refresh_manifest()
        result = self.diagnose(source)
        failures = [s for s in result['steps'] if s['status'] == 'failed']
        self.assertTrue(any(s.get('scope') == 'current' and s['stage'] == 'signature_production_debug'
                            and s['reason'] == 'production_debug_must_be_false' for s in failures))
        with self.assertRaisesRegex(RuntimeError, 'signature_production_debug'):
            self.instance.validate_candidate(self.files(source))

    def test_serialization_failures_identify_settings_without_leaking_values(self):
        for setting in ('CACHES', 'STORAGES'):
            with self.subTest(setting=setting):
                source = self.source + (
                    'class BadValue:\n'
                    '    def __str__(self):\n'
                    '        print("TOP_SECRET_PRINT")\n'
                    '        raise ValueError("TOP_SECRET_PASSWORD")\n'
                    f'{setting}={{"default":{{"OPTIONS":BadValue()}}}}\n'
                )
                (self.app / 'config/settings.py').write_text(source)
                self.refresh_manifest()
                result = self.diagnose(source)
                self.assertTrue(any(s['stage'] == 'serialize.' + setting and s['exception'] == 'ValueError'
                                    for s in result['steps'] if s['status'] == 'failed'))
                self.assertNotIn('TOP_SECRET', json.dumps(result))

    def test_media_normalization_failure_is_named_and_sanitized(self):
        source = self.source + (
            'class BadPath:\n'
            '    def __str__(self):\n'
            '        raise TypeError("TOP_SECRET_PATH")\n'
            'MEDIA_ROOT=BadPath()\n'
        )
        (self.app / 'config/settings.py').write_text(source)
        self.refresh_manifest()
        result = self.diagnose(source)
        self.assertTrue(any(s['stage'] == 'normalize.MEDIA_ROOT' for s in result['steps'] if s['status'] == 'failed'))
        self.assertNotIn('TOP_SECRET', json.dumps(result))

    def test_storage_change_still_blocks_comparison(self):
        changed = self.source + "STORAGES={'default':{'BACKEND':'other.Backend'}}\n"
        result = self.diagnose(changed)
        failure = next(s for s in result['steps'] if s['stage'] == 'settings_comparison')
        self.assertEqual(failure['status'], 'failed')
        self.assertEqual(failure['reason'], 'effective_production_settings_differ')
        with self.assertRaises(ValueError):
            self.instance.validate_candidate(self.files(changed))

    def test_fallback_changes_are_protected_by_preflight(self):
        changed = self.source + "SECRET_KEY_FALLBACKS=['old-test-fixture-only']\n"
        result = self.diagnose(changed)
        failure = next(s for s in result['steps'] if s['stage'] == 'settings_comparison')
        self.assertEqual(failure['status'], 'failed')
        self.assertNotIn('old-test-fixture-only', json.dumps(result))
        with self.assertRaises(ValueError):
            self.instance.validate_candidate(self.files(changed))
