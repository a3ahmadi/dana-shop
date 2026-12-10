import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import venv
from unittest.mock import patch
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location('diagnostic_' + name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


database = load('database')
worker = load('worker')


class DiagnosticTests(unittest.TestCase):
    def test_mysql_client_probe_uses_only_select_and_reports_only_error_number(self):
        with tempfile.TemporaryDirectory() as root:
            db = {'NAME': 'test_db', 'USER': 'test_user', 'PASSWORD': 'TOP_SECRET'}
            with patch.object(database, 'tools', return_value=('dump', 'client')), \
                    patch.object(database.subprocess, 'run', return_value=Mock(
                        returncode=1, stderr=b'ERROR 1045: TOP_SECRET', stdout=b'TOP_SECRET')) as run:
                try:
                    database.diagnostic_client_connection(db, {'state_dir': root})
                    self.fail('Expected client failure')
                except database.DiagnosticFailure as error:
                    result = database.safe_exception(error)
            self.assertEqual(result['mysql_errno'], 1045)
            self.assertNotIn('TOP_SECRET', json.dumps(result))
            args = run.call_args.args[0]
            self.assertIn('--execute=SELECT 1', args)
            self.assertNotIn('TOP_SECRET', ' '.join(args))
            self.assertEqual(list(Path(root).glob('.mysql-*')), [])

    def test_driver_error_code_and_class_reported_without_message(self):
        class OperationalError(Exception):
            pass
        report = database.DiagnosticReport()
        def failure():
            print('TOP_SECRET_PASSWORD')
            print('TOP_SECRET_TOKEN', file=sys.stderr)
            try:
                raise OperationalError(1045, 'TOP_SECRET_PASSWORD')
            except OperationalError as error:
                raise RuntimeError('TOP_SECRET_TOKEN') from error
        report.step('select_one', failure)
        result = report.output()
        self.assertEqual(result['steps'][0]['mysql_errno'], 1045)
        self.assertEqual(result['steps'][0]['exception'], 'RuntimeError')
        self.assertNotIn('TOP_SECRET', json.dumps(result))

    def test_syntax_error_source_is_never_serialized(self):
        try:
            compile('PASSWORD = "TOP_SECRET', '<private-settings>', 'exec')
        except SyntaxError as error:
            result = database.safe_exception(error)
        self.assertEqual(result['exception'], 'SyntaxError')
        self.assertEqual(result['line'], 1)
        self.assertNotIn('TOP_SECRET', json.dumps(result))

    def test_missing_django_secret_has_static_reason_without_echoing_message(self):
        from django.core.exceptions import ImproperlyConfigured
        result = database.safe_exception(ImproperlyConfigured('Set DJANGO_SECRET_KEY TOP_SECRET'))
        self.assertEqual(result['reason'], 'django_secret_key_missing')
        self.assertNotIn('TOP_SECRET', json.dumps(result))

    def test_bad_config_reports_stage_without_worker_construction_or_db_access(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / 'config.json'
            config.write_text('{"PASSWORD": "TOP_SECRET",BROKEN}')
            config.chmod(0o600)
            with contextlib.redirect_stdout(io.StringIO()) as output, \
                    patch.object(worker, 'Worker') as construction:
                code = worker.diagnose_database(config)
            self.assertEqual(code, 1)
            construction.assert_not_called()
            self.assertEqual(json.loads(output.getvalue())['steps'][0]['exception'], 'JSONDecodeError')
            self.assertNotIn('TOP_SECRET', output.getvalue())

    def test_broken_settings_and_missing_imports_are_distinct(self):
        with patch.object(database.sys, 'prefix', '/test/venv'), \
                patch.object(database.sys, 'base_prefix', '/test/base'), \
                patch.object(database.importlib, 'import_module', side_effect=ModuleNotFoundError(name='django')), \
                patch.object(database, 'diagnostic_tool_versions', return_value={}):
            result = database.diagnose_child({'venv_dir': '/test/venv'})
        stages = {s['stage']: s for s in result['steps']}
        self.assertEqual(stages['django_import']['reason'], 'django_missing')
        self.assertEqual(stages['production_settings']['status'], 'skipped')
        self.assertEqual(stages['mysql_tools']['status'], 'ok')

    def test_real_virtualenv_cron_style_imports_and_sqlite_read_only_without_setup(self):
        import django
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            # Windows security scanners may briefly lock newly executed temp EXEs.
            # Reuse the real test virtualenv there; CI Linux builds a fresh one.
            if os.name == 'nt' and sys.prefix != sys.base_prefix:
                environment = Path(sys.prefix)
            else:
                environment = root / 'venv'
                venv.EnvBuilder(with_pip=False).create(environment)
            python = environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
            app = root / 'app'
            private = root / 'private'
            app.mkdir()
            private.mkdir()
            (app / 'project_defaults.py').write_text('USE_TZ=True\n')
            db = app / 'db.sqlite3'
            with contextlib.closing(sqlite3.connect(db)) as connection:
                connection.execute('CREATE TABLE sentinel (id integer)')
                connection.commit()
            before = db.read_bytes()
            settings = private / 'production_settings.py'
            settings.write_text('from project_defaults import *\n'
                'print("TOP_SECRET_IMPORT_OUTPUT")\n'
                f'DATABASES={{"default":{{"ENGINE":"django.db.backends.sqlite3","NAME":{str(db)!r}}}}}\n')
            settings.chmod(0o600)
            cfg = {'venv_dir': str(environment), 'app_dir': str(app), 'state_dir': str(root),
                   'expected_database_engine': 'django.db.backends.sqlite3'}
            config = private / 'config.json'
            config.write_text(json.dumps(cfg))
            env = {**os.environ, 'DJANGO_SETTINGS_MODULE': 'production_settings',
                   # Deliberately omit app from PYTHONPATH, as in the original bug.
                   'PYTHONPATH': os.pathsep.join([str(private), str(Path(django.__file__).parent.parent)])}
            result = subprocess.run([str(python), str(ROOT / 'database.py'), 'diagnose', str(root), str(config)],
                                    cwd=app, env=env, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout)
            report = json.loads(result.stdout)
            self.assertTrue(report['success'])
            self.assertNotIn('TOP_SECRET', result.stdout.decode())
            self.assertEqual(before, db.read_bytes())
            settings.write_text('PASSWORD="TOP_SECRET_SYNTAX\n')
            result = subprocess.run([str(python), str(ROOT / 'database.py'), 'diagnose', str(root), str(config)],
                                    cwd=app, env=env, capture_output=True, timeout=60)
            report = json.loads(result.stdout)
            step = next(s for s in report['steps'] if s['stage'] == 'production_settings')
            self.assertEqual(step['exception'], 'SyntaxError')
            self.assertNotIn('TOP_SECRET', result.stdout.decode())
