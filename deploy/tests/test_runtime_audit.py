import hashlib
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


DEPLOY = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('runtime_audit_test', DEPLOY / 'runtime_audit.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class RuntimeAuditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.app, self.private, self.state = [self.root / name for name in ('app', 'private', 'state')]
        for path in (self.app / 'config', self.private, self.state):
            path.mkdir(parents=True)
        self.django_key = 'DJANGO-CANARY-PRIVATE-' * 4
        self.jwt_key = 'JWT-CANARY-PRIVATE-' * 4
        self.db = self.root / 'fixture.sqlite3'
        source = (
            'from pathlib import Path\nimport os\n'
            'DEBUG=False\nSECRET_KEY=os.environ["DJANGO_SECRET_KEY"]\n'
            'BASE_DIR=Path(__file__).resolve().parent.parent\n'
            'ALLOWED_HOSTS=["example.test"]\n'
            'MEDIA_ROOT=BASE_DIR/"media"\nSTATIC_ROOT=BASE_DIR/"staticfiles"\n'
            'STATIC_URL="/static/"\nROOT_URLCONF="config.urls"\n'
            'REST_FRAMEWORK={}\nSIMPLE_JWT={"SIGNING_KEY":os.environ["DJANGO_JWT_SIGNING_KEY"]}\n'
            'INSTALLED_APPS=["django.contrib.auth","django.contrib.contenttypes"]\n'
            'MIDDLEWARE=["django.middleware.security.SecurityMiddleware"]\n'
            'CACHES={"default":{"BACKEND":"django_redis.cache.RedisCache"}}\n'
            f'DATABASES={{"default":{{"ENGINE":"django.db.backends.sqlite3","NAME":{str(self.db)!r}}}}}\n'
            'SECURE_SSL_REDIRECT=True\nSESSION_COOKIE_SECURE=True\nCSRF_COOKIE_SECURE=True\n'
            'SECURE_HSTS_SECONDS=31536000\n'
        )
        (self.app / 'config/__init__.py').write_text('')
        (self.app / 'config/settings.py').write_text(source)
        (self.app / 'config/urls.py').write_text(
            'from django.urls import path\nfrom django.http import HttpResponse\n'
            'urlpatterns=[path("", lambda request:HttpResponse("PRIVATE-HTML-CANARY")), '
            'path("login/",lambda request:HttpResponse("ok"))]\n')
        self.startup = self.app / 'passenger_wsgi.py'
        self.startup.write_text(
            'import os\n'
            'print("STARTUP-PRINT-CANARY")\n'
            'def load_application():\n'
            '    from django.core.wsgi import get_wsgi_application\n'
            '    return get_wsgi_application()\n'
            'def application(environ,start_response):\n'
            '    raise RuntimeError("LIVE-GUARD-MUST-NOT-BE-CALLED")\n'
            'import django_redis\n'
            'class PingClient:\n    def ping(self): return True\n'
            'django_redis.get_redis_connection=lambda alias:PingClient()\n')
        # Redis PING stub for the isolated fixture, never a production fallback.
        (self.private / 'production_settings.py').write_text('from config.settings import *\n')
        (self.private / 'production_settings.py').chmod(0o600)
        self.env_file = self.private / 'production.env.json'
        self.production_env = {'DJANGO_SETTINGS_MODULE': 'production_settings',
                               'DJANGO_SECRET_KEY': self.django_key,
                               'DJANGO_JWT_SIGNING_KEY': self.jwt_key,
                               'PYTHONPATH': str(self.private)}
        self.env_file.write_text(json.dumps(self.production_env))
        self.env_file.chmod(0o600)
        self.cfg = {'DEPLOY_ENABLED': False, 'app_dir': str(self.app), 'state_dir': str(self.state),
                    'environment_file': str(self.env_file), 'python': sys.executable,
                    'venv_dir': sys.prefix, 'health_url': 'https://example.test/',
                    'expected_database_engine': 'django.db.backends.sqlite3'}
        self.config = self.private / 'config.json'
        self.config.write_text(json.dumps(self.cfg))
        self.config.chmod(0o600)
        self.marker = self.state / 'maintenance'
        self.marker.write_bytes(b'unchanged-marker')
        self.env = {**os.environ, **self.production_env, 'PYTHONDONTWRITEBYTECODE': '1'}

    def tearDown(self):
        self.assertEqual(self.marker.read_bytes(), b'unchanged-marker')
        self.assertEqual(list(self.app.rglob('__pycache__')), [])
        self.temporary.cleanup()

    def child(self, command):
        result = subprocess.run([sys.executable, str(DEPLOY / 'runtime_audit.py'), command,
                                 '--config', str(self.config), '--source-root', str(self.app)],
                                cwd=self.app, env=self.env, capture_output=True, timeout=60)
        self.assertEqual(result.stderr, b'')
        for secret in (self.django_key, self.jwt_key, 'STARTUP-PRINT-CANARY',
                       'PRIVATE-HTML-CANARY', 'LIVE-GUARD-MUST-NOT-BE-CALLED'):
            self.assertNotIn(secret, result.stdout.decode())
        return result.returncode, json.loads(result.stdout)

    def migrate_fixture(self):
        result = subprocess.run([sys.executable, '-c',
                                 'import django; django.setup(); '
                                 'from django.core.management import call_command; '
                                 'call_command("migrate", verbosity=0, interactive=False)'],
                                cwd=self.app, env={**self.env, 'PYTHONPATH': os.pathsep.join((str(self.app), str(self.private)))},
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, 'Fixture migration failed')

    def test_settings_audit_does_not_setup_apps_create_db_or_connect_cache(self):
        code, result = self.child('_settings')
        self.assertEqual(code, 0, result)
        self.assertTrue(result['summary']['health_host_allowed'])
        self.assertTrue(result['summary']['configured_jwt_signer_matches_active_environment'])
        self.assertFalse(self.db.exists())

    def test_private_health_loads_real_factory_with_maintenance_unchanged(self):
        self.migrate_fixture()
        code, result = self.child('_health')
        self.assertEqual(code, 0, result)
        self.assertTrue(result['success'])
        self.assertIn('current_keys_and_signing', {step['stage'] for step in result['steps']})
        self.assertEqual([s['status_code'] for s in result['steps'] if 'status_code' in s], [200, 200])

    def test_rejects_mismatched_runtime_key_before_wsgi_requests(self):
        with self.startup.open('a') as stream:
            stream.write('os.environ["DJANGO_JWT_SIGNING_KEY"]="WRONG-KEY-CANARY"\n')
        _, result = self.child('_health')
        self.assertFalse(result['success'])
        self.assertTrue(any(step.get('reason') == 'effective_keys_or_fallbacks_require_review' for step in result['steps']))
        self.assertTrue(all(step['status'] == 'skipped' for step in result['steps'] if step['stage'].startswith('current_wsgi_')))
        self.assertNotIn('WRONG-KEY-CANARY', json.dumps(result))

    def test_pending_current_migration_is_reported_without_applying_it(self):
        self.migrate_fixture()
        import sqlite3
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            connection.execute('DELETE FROM django_migrations WHERE app="auth" AND name="0012_alter_user_first_name_max_length"')
            connection.commit()
        before = hashlib.sha256(self.db.read_bytes()).digest()
        _, result = self.child('_health')
        self.assertFalse(result['success'])
        self.assertTrue(any(step.get('reason') == 'current_code_has_unapplied_migrations' for step in result['steps']))
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).digest(), before)

    def test_missing_factory_fails_closed_without_using_live_application(self):
        self.startup.write_text('def application(environ,start_response):\n    raise RuntimeError("SECRET-MESSAGE")\n')
        _, result = self.child('_health')
        self.assertFalse(result['success'])
        self.assertEqual(result['steps'][0]['reason'], 'documented_load_application_factory_required')
        self.assertNotIn('SECRET-MESSAGE', json.dumps(result))

    def test_option_comparison_reports_only_allowlisted_names(self):
        first = audit.option_signatures({'SIGNING_KEY': self.jwt_key, 'PRIVATE-OPTION-CANARY': self.django_key}, audit.JWT_OPTIONS)
        second = audit.option_signatures({'SIGNING_KEY': self.jwt_key, 'PRIVATE-OPTION-CANARY': 'changed'}, audit.JWT_OPTIONS)
        difference = audit.sibling('worker').setting_differences(first, second)
        self.assertEqual(difference, {'added': [], 'removed': [], 'changed': ['other_options']})
        self.assertNotIn('CANARY', json.dumps(difference))

    def test_public_comparison_strips_all_private_fingerprints_and_keeps_guard_result(self):
        worker_module = audit.sibling('worker')
        helper = audit.sibling('database')
        worker = SimpleNamespace(app=self.app, state=self.state, env=self.env,
                                 manifest=self.state / 'manifest.json',
                                 git=Mock(return_value=b'a' * 40),
                                 files_at=Mock(return_value={'config/settings.py': b'DEBUG=False'}),
                                 verify_local=Mock())
        worker.manifest.write_text('{"files": {}}')
        fake_module = SimpleNamespace(Worker=lambda cfg: worker,
                                      safe_path=worker_module.safe_path,
                                      setting_differences=worker_module.setting_differences)
        current = {'success': True, 'summary': {'health_host_allowed': True},
                   '_signature': 'PRIVATE-CURRENT-FINGERPRINT',
                   '_setting_signatures': {'SIMPLE_JWT': 'PRIVATE-CURRENT-SETTING'},
                   '_option_signatures': {'SIMPLE_JWT': {'ACCESS_TOKEN_LIFETIME': 'PRIVATE-OPTION'},
                                          'REST_FRAMEWORK': {}}}
        candidate = {**current, '_signature': 'PRIVATE-CANDIDATE-FINGERPRINT',
                     '_setting_signatures': {'SIMPLE_JWT': 'PRIVATE-CANDIDATE-SETTING'},
                     '_option_signatures': {'SIMPLE_JWT': {'ACCESS_TOKEN_LIFETIME': 'PRIVATE-CHANGED-OPTION'},
                                            'REST_FRAMEWORK': {}}}
        with patch.object(audit, 'sibling', side_effect=lambda name: helper if name == 'database' else fake_module), \
                patch.object(audit, 'launch', side_effect=[current, candidate]):
            result = audit.audit(SimpleNamespace(command='settings', config=self.config))
        self.assertTrue(result['success'])
        self.assertFalse(result['settings_match'])
        self.assertEqual(result['option_differences']['SIMPLE_JWT']['changed'], ['ACCESS_TOKEN_LIFETIME'])
        self.assertNotIn('PRIVATE-', json.dumps(result))
        self.assertNotIn('_signature', json.dumps(result))
        self.assertEqual(list(self.state.glob('audit-candidate-*')), [])
        worker.verify_local.assert_called_once()

    def test_public_health_is_independent_of_candidate_and_requires_current_manifest(self):
        helper = audit.sibling('database')
        worker = SimpleNamespace(app=self.app, env=self.env, manifest=self.state / 'manifest.json',
                                 verify_local=Mock())
        worker.manifest.write_text('{"files": {}}')
        fake_module = SimpleNamespace(Worker=lambda cfg: worker)
        with patch.object(audit, 'sibling', side_effect=lambda name: helper if name == 'database' else fake_module), \
                patch.object(audit, 'launch', return_value={'success': True}) as launch:
            result = audit.audit(SimpleNamespace(command='health-current', config=self.config))
        self.assertTrue(result['success'])
        self.assertEqual(launch.call_args.args[-2:], ('_health', self.app))
        worker.verify_local.assert_called_once_with({'files': {}}, {})

    def test_enabled_deployment_gate_rejects_audit_before_startup(self):
        self.config.write_text(json.dumps({**self.cfg, 'DEPLOY_ENABLED': True}))
        with patch.object(audit, 'launch') as launch:
            with self.assertRaises(Exception) as caught:
                audit.audit(SimpleNamespace(command='health-current', config=self.config))
        self.assertEqual(getattr(caught.exception, 'code', None), 'deployment_must_remain_disabled')
        launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
