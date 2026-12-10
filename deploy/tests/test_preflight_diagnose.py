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
db_spec = importlib.util.spec_from_file_location('preflight_test_database', ROOT / 'database.py')
database = importlib.util.module_from_spec(db_spec)
db_spec.loader.exec_module(database)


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

    def test_exact_added_removed_changed_names_without_values_or_digests(self):
        source = self.source
        current = source + "OTP_REMOVED='CANARY_OLD'\nOTP_CHANGED='CANARY_BEFORE'\nSIMPLE_JWT={'SIGNING_KEY':'CANARY_SIGNER_OLD'}\n"
        candidate = source + "OTP_ADDED='CANARY_NEW'\nOTP_CHANGED='CANARY_AFTER'\nSIMPLE_JWT={'SIGNING_KEY':'CANARY_SIGNER_NEW'}\nZARINPAL_MERCHANT_ID=None\n"
        (self.app / 'config/settings.py').write_text(current)
        self.refresh_manifest()
        result = self.diagnose(candidate)
        step = next(s for s in result['steps'] if s['stage'] == 'settings_comparison')
        self.assertEqual(step['added'], ['OTP_ADDED', 'ZARINPAL_MERCHANT_ID'])
        self.assertEqual(step['removed'], ['OTP_REMOVED'])
        self.assertEqual(step['changed'], ['OTP_CHANGED', 'SIMPLE_JWT'])
        self.assertEqual(step['status'], 'failed')
        output = json.dumps(result)
        self.assertNotIn('CANARY', output)
        self.assertNotRegex(output, r'[0-9a-f]{64}')
        self.assertNotIn('fingerprint_value', output)
        with self.assertRaises(ValueError):
            self.instance.validate_candidate(self.files(candidate))

    def test_explicit_none_and_absence_remain_different(self):
        (self.app / 'config/settings.py').write_text(self.source + 'ZARINPAL_MERCHANT_ID=None\n')
        self.refresh_manifest()
        step = next(s for s in self.diagnose()['steps'] if s['stage'] == 'settings_comparison')
        self.assertEqual(step['removed'], ['ZARINPAL_MERCHANT_ID'])
        self.assertEqual(step['added'], [])
        self.assertEqual(step['changed'], [])

    def test_filesystem_locations_rebase_without_candidate_root_false_difference(self):
        source = self.source + (
            "MEDIA_ROOT=BASE_DIR\n"
            "STATIC_ROOT=str(BASE_DIR/'staticfiles') + '/./'\n"
            "STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage',"
            "'OPTIONS':{'location':BASE_DIR/'uploads'}}}\n"
            "CACHES={'default':{'BACKEND':'django.core.cache.backends.filebased.FileBasedCache',"
            "'LOCATION':BASE_DIR/'cache-files'}}\n"
        )
        (self.app / 'config/settings.py').write_text(source)
        self.refresh_manifest()
        result = self.diagnose(source)
        self.assertTrue(result['success'], result)
        step = next(s for s in result['steps'] if s['stage'] == 'settings_comparison')
        self.assertEqual({key: step[key] for key in ('added', 'removed', 'changed')},
                         {'added': [], 'removed': [], 'changed': []})
        self.instance.validate_candidate(self.files(source))

    def test_different_external_media_location_still_blocks(self):
        current = self.source + f'MEDIA_ROOT={str(self.root / "external-a")!r}\n'
        candidate = self.source + f'MEDIA_ROOT={str(self.root / "external-b")!r}\n'
        (self.app / 'config/settings.py').write_text(current)
        self.refresh_manifest()
        step = next(s for s in self.diagnose(candidate)['steps'] if s['stage'] == 'settings_comparison')
        self.assertEqual(step['changed'], ['MEDIA_ROOT'])
        self.assertNotIn(str(self.root), json.dumps(step))
        with self.assertRaises(ValueError):
            self.instance.validate_candidate(self.files(candidate))

    def test_existing_maintenance_config_and_active_source_remain_untouched(self):
        marker = self.state / 'maintenance'
        marker.write_bytes(b'KEEP_MAINTENANCE')
        config_before = self.instance.config_path.read_bytes()
        source_before = (self.app / 'config/settings.py').read_bytes()
        try:
            self.diagnose(self.source + "SIMPLE_JWT={'SIGNING_KEY':'CANARY_CHANGED'}\n")
            self.assertEqual(marker.read_bytes(), b'KEEP_MAINTENANCE')
            self.assertEqual(config_before, self.instance.config_path.read_bytes())
            self.assertEqual(source_before, (self.app / 'config/settings.py').read_bytes())
            self.assertFalse(self.instance.cfg['DEPLOY_ENABLED'])
        finally:
            marker.unlink()

    def test_missing_private_comparison_metadata_is_not_accepted(self):
        from types import SimpleNamespace
        old_helper = {'diagnostic': 'diagnose-preflight-v1', 'success': True,
                      '_signature': 'a' * 64, 'steps': [{'stage': 'signature_fingerprint', 'status': 'ok'}]}
        with patch.object(worker.subprocess, 'run', return_value=SimpleNamespace(
                stdout=json.dumps(old_helper).encode(), stderr=b'CANARY_SECRET', returncode=0)):
            result = self.instance.signature_result(self.app)
        self.assertFalse(result['success'])
        self.assertEqual(result['steps'][0]['stage'], 'signature_subprocess')
        self.assertNotIn('CANARY_SECRET', json.dumps(result))

    def test_aggregate_mismatch_cannot_be_overridden_by_equal_setting_metadata(self):
        shared = {'success': True, 'steps': [{'stage': 'signature_fingerprint', 'status': 'ok'}],
                  '_setting_signatures': {'SECRET_KEY': 'c' * 64}}
        with patch.object(self.instance, 'signature_result', side_effect=[
                {**shared, '_signature': 'a' * 64}, {**shared, '_signature': 'b' * 64}]):
            result = self.diagnose()
        step = next(s for s in result['steps'] if s['stage'] == 'settings_comparison')
        self.assertEqual(step['status'], 'failed')
        self.assertEqual(step['reason'], 'comparison_metadata_inconsistent')


class PathNormalizationTests(unittest.TestCase):
    def test_only_known_filesystem_locations_change_and_source_data_is_not_mutated(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source, live = root / 'candidate', root / 'live'
            password = str(source / 'CANARY_PASSWORD')
            redis = 'redis://CANARY_USER:CANARY_PASSWORD@host/0?prefix=' + str(source)
            original = {
                'DATABASES': {'default': {'ENGINE': 'django.db.backends.mysql',
                                         'NAME': str(source / 'not-a-file'), 'PASSWORD': password}},
                'STORAGES': {'default': {'BACKEND': 'storages.backends.s3.S3Storage',
                                         'OPTIONS': {'location': str(source / 'bucket-prefix')}}},
                'CACHES': {'default': {'BACKEND': 'django_redis.cache.RedisCache', 'LOCATION': redis}},
            }
            before = json.dumps(original)
            copied = dict(original)
            database.normalize_runtime_paths(copied, source, live)
            self.assertEqual(json.dumps(original), before)
            self.assertEqual(copied, original)

    def test_boundaries_parent_segments_empty_and_uri_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source, live = root / 'candidate', root / 'live'
            normalize = lambda value: database.normalize_filesystem_path(value, source, live)
            self.assertEqual(normalize(source), str(live))
            self.assertEqual(normalize(str(source / 'media') + '/./'), str(live / 'media'))
            self.assertEqual(normalize(root / 'candidate-other/media'), str(root / 'candidate-other/media'))
            self.assertEqual(normalize(source / 'link/../media'), str(live / 'link/../media'))
            self.assertNotEqual(normalize(source / 'link/../media'), str(live / 'media'))
            self.assertEqual(normalize(''), '')
            self.assertIsNone(normalize(None))
            self.assertIs(normalize(False), False)
            self.assertEqual(normalize(123), 123)
            self.assertNotEqual(normalize(123), '123')
            self.assertEqual(normalize(':memory:'), ':memory:')
            self.assertEqual(normalize('file:memorydb?mode=memory&cache=shared'),
                             'file:memorydb?mode=memory&cache=shared')
