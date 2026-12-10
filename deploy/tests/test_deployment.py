import hashlib
from contextlib import closing
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import tarfile
import tempfile
import sys
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

DEPLOY = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, DEPLOY / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


worker = module('worker')
notify = module('notify')
maintenance = module('maintenance_wsgi')
database = module('database')


class DeploymentTests(unittest.TestCase):
    def test_backup_failure_leaves_code_untouched_and_maintenance_enabled(self):
        instance = object.__new__(worker.Worker)
        instance.cfg = {}
        with tempfile.TemporaryDirectory() as root:
            instance.state = Path(root)
            instance.manifest = Path(root) / 'manifest.json'
            instance.manifest.write_text(json.dumps({'sha': None, 'files': {}}))
            instance.maintenance = Path(root) / 'maintenance'
            with patch.object(instance, 'verify_ci'), patch.object(instance, 'verify_python'), \
                    patch.object(instance, 'git', side_effect=[b'', b'a' * 40]), \
                    patch.object(instance, 'files_at', return_value={}), patch.object(instance, 'verify_local'), \
                    patch.object(instance, 'validate_candidate'), patch.object(instance, 'database'), \
                    patch.object(instance, 'http'), patch.object(instance, 'restart'), \
                    patch.object(worker.time, 'sleep'), patch.object(instance, 'backup', side_effect=RuntimeError('dump failed')), \
                    patch.object(instance, 'install_code') as install:
                with self.assertRaises(RuntimeError):
                    instance.deploy({'sha': 'a' * 40})
                install.assert_not_called()
                self.assertTrue(instance.maintenance.exists())

    def test_failed_candidate_check_never_enters_maintenance_or_installs_code(self):
        instance = object.__new__(worker.Worker)
        with tempfile.TemporaryDirectory() as root:
            instance.manifest = Path(root) / 'manifest.json'
            instance.manifest.write_text(json.dumps({'sha': None, 'files': {}}))
            instance.maintenance = Path(root) / 'maintenance'
            with patch.object(instance, 'verify_ci'), patch.object(instance, 'verify_python'), \
                    patch.object(instance, 'git', side_effect=[b'', b'a' * 40]), \
                    patch.object(instance, 'files_at', return_value={}), patch.object(instance, 'verify_local'), \
                    patch.object(instance, 'validate_candidate', side_effect=ValueError('settings differ')), \
                    patch.object(instance, 'backup') as backup, patch.object(instance, 'install_code') as install:
                with self.assertRaises(ValueError):
                    instance.deploy({'sha': 'a' * 40})
                backup.assert_not_called()
                install.assert_not_called()
                self.assertFalse(instance.maintenance.exists())

    def test_candidate_uses_private_overrides_and_blocks_database_or_secret_changes(self):
        import django
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            app, state, private = (root / name for name in ('app', 'state', 'private'))
            for path in (app / 'config', state, private):
                path.mkdir(parents=True)
            source = ("from pathlib import Path\nDEBUG=False\nSECRET_KEY='test-only'\n"
                      "BASE_DIR=Path(__file__).resolve().parent.parent\n"
                      "DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':BASE_DIR/'db.sqlite3'}}\n"
                      "MEDIA_ROOT=BASE_DIR/'media'\nSTATIC_ROOT=BASE_DIR/'staticfiles'\n")
            files = {'config/__init__.py': b'', 'config/settings.py': source.encode()}
            for name, data in files.items():
                (app / name).write_bytes(data)
            (private / 'production_settings.py').write_text('from config.settings import *\n')
            cfg = private / 'config.json'
            cfg.write_text(json.dumps({'app_dir': str(app)}))
            instance = object.__new__(worker.Worker)
            instance.python, instance.app, instance.state = sys.executable, app, state
            instance.config_path = cfg
            instance.env = {**os.environ, 'DJANGO_SETTINGS_MODULE': 'production_settings',
                            'PYTHONPATH': str(private)}
            instance.validate_candidate(files)
            changed = {**files, 'config/settings.py': source.replace("SECRET_KEY='test-only'", "SECRET_KEY='changed'").encode()}
            with self.assertRaises(ValueError):
                instance.validate_candidate(changed)
            changed = {**files, 'config/settings.py': (source + "DATABASES['default']['NAME']='other-database'\n").encode()}
            with self.assertRaises(ValueError):
                instance.validate_candidate(changed)
            self.assertEqual((app / 'config/settings.py').read_text(), source)

    def test_superseded_commit_never_changes_the_live_application(self):
        instance = object.__new__(worker.Worker)
        with patch.object(instance, 'verify_ci'), patch.object(instance, 'verify_python'), \
                patch.object(instance, 'git', side_effect=[b'', b'b' * 40]), \
                patch.object(instance, 'files_at') as files, patch.object(instance, 'backup') as backup:
            self.assertEqual(instance.deploy({'sha': 'a' * 40}), 'superseded')
            files.assert_not_called()
            backup.assert_not_called()

    def test_maintenance_runs_before_broken_django_import(self):
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / 'maintenance'
            marker.touch()
            def broken_factory():
                raise RuntimeError('Application cannot currently import')
            statuses = []
            with patch.object(maintenance, 'MAINTENANCE', marker):
                application = maintenance.guard_lazy(broken_factory)
                body = application({}, lambda status, headers: statuses.append(status))
                self.assertEqual(statuses, ['503 Service Unavailable'])
                self.assertIn(b'maintenance', body[0])
                marker.unlink()
                with self.assertRaises(RuntimeError):
                    application({}, lambda *args: None)

    def test_signature_matches_github_reference_vector(self):
        self.assertEqual(notify.signature(b'Hello, World!', "It's a Secret to Everybody"),
                         'sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17')

    def test_archive_rejects_traversal_links_and_host_overwrite(self):
        for name, kind in [('../manage.py', tarfile.REGTYPE),
                           ('config/.env', tarfile.REGTYPE),
                           ('config/link.py', tarfile.SYMTYPE)]:
            with self.subTest(name=name):
                raw = io.BytesIO()
                with tarfile.open(fileobj=raw, mode='w') as archive:
                    info = tarfile.TarInfo(name)
                    info.type = kind
                    archive.addfile(info)
                with self.assertRaises(ValueError):
                    worker.archive_files(raw.getvalue())
        self.assertFalse(worker.runtime_path('.env.example'))
        self.assertFalse(worker.runtime_path('passenger_wsgi.py'))
        self.assertFalse(worker.runtime_path('media/customer.jpg'))

    def test_backup_and_explicit_rollback_preserve_host_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            for name in ('app', 'repo', 'venv/bin', 'state/backups'):
                (root / name).mkdir(parents=True)
            app = root / 'app'
            for name in ('manage.py', 'requirements.txt'):
                (app / name).write_text('old code')
            (app / '.env').write_text('host settings')
            (app / 'media').mkdir()
            (app / 'media/order.txt').write_text('customer data')
            (root / 'venv/bin/python').write_text('old interpreter')
            (root / 'venv/pyvenv.cfg').write_text('test virtualenv')
            db = app / 'db.sqlite3'
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.execute('create table orders (id integer)')
                connection.execute('insert into orders values (1)')
            cfg = {'state_dir': str(root / 'state'), 'app_dir': str(app),
                   'repo_dir': str(root / 'repo'), 'venv_dir': str(root / 'venv'),
                   'python': str(root / 'venv/bin/python')}
            environment = root / 'production.env.json'
            environment.write_text(json.dumps({'DJANGO_SETTINGS_MODULE': 'config.settings'}))
            environment.chmod(0o600)
            cfg['environment_file'] = str(environment)
            instance = worker.Worker(cfg)
            private = root / 'private'
            private.mkdir()
            instance.config_path = private / 'config.json'
            instance.config_path.write_text('{}')
            (private / 'production_settings.py').write_text('PRIVATE_PRODUCTION_SETTINGS')
            instance.adopt()
            old = json.loads(instance.manifest.read_text())
            files = {'manage.py': b'new code', 'requirements.txt': b'new dependencies',
                     'config/new.py': b'new file'}
            instance.verify_local(old, files)
            sha = 'a' * 40
            backup = root / 'state/backups' / sha
            with patch.object(instance, 'run'), patch.object(instance, 'http'), \
                    patch.object(instance, 'restart'), patch.object(worker.time, 'sleep'), \
                    patch.object(instance, 'database', side_effect=lambda action, directory:
                                 database.operate(action, directory,
                                    {'expected_database_engine': 'django.db.backends.sqlite3'},
                                    {'ENGINE': 'django.db.backends.sqlite3', 'NAME': str(db)})):
                instance.backup(backup, old)
                with tarfile.open(backup / 'private-production.tar.gz') as archive:
                    self.assertEqual(set(archive.getnames()), {'config.json', 'production.env.json', 'production_settings.py'})
                with closing(sqlite3.connect(db)) as connection, connection:
                    connection.execute('insert into orders values (2)')
                worker.atomic_json(backup / 'incoming.json', {'files': list(files)})
                instance.install_code(files, old)
                (root / 'venv/bin/python').write_text('new interpreter')
                (backup / 'migration-started').touch()
                with self.assertRaises(ValueError):
                    instance.rollback(sha)
                with self.assertRaises(ValueError):
                    instance.rollback(sha, restore_db=True)
                instance.rollback(sha, restore_db=True, confirmation=sha)
            self.assertEqual((app / 'manage.py').read_text(), 'old code')
            self.assertFalse((app / 'config/new.py').exists())
            self.assertEqual((app / '.env').read_text(), 'host settings')
            self.assertEqual((app / 'media/order.txt').read_text(), 'customer data')
            self.assertEqual((root / 'venv/bin/python').read_text(), 'old interpreter')
            self.assertTrue(instance.maintenance.exists())
            with closing(sqlite3.connect(db)) as connection:
                self.assertEqual(connection.execute('select id from orders').fetchall(), [(1,)])
            (app / 'manage.py').write_text('unreviewed host edit')
            with self.assertRaises(ValueError):
                instance.verify_local(old, files)

    def test_ci_must_match_exact_sha_branch_and_successful_test_job(self):
        instance = object.__new__(worker.Worker)
        instance.cfg = {'repository': 'a3ahmadi/dana-shop'}
        job = {'sha': 'a' * 40, 'repository': 'a3ahmadi/dana-shop',
               'ref': 'refs/heads/main', 'run_id': '123', 'run_attempt': '1'}
        run = {'head_sha': job['sha'], 'head_branch': 'main', 'event': 'push',
               'path': '.github/workflows/ci-cd.yml',
               'repository': {'full_name': job['repository']}}
        with patch.object(instance, 'github', side_effect=[run, {'jobs': [
                {'name': 'Django checks and tests', 'conclusion': 'success'},
                {'name': 'MySQL backup and recovery', 'conclusion': 'success'}]}]):
            instance.verify_ci(job)
        for change in ({'head_sha': 'b' * 40}, {'event': 'pull_request'}, {'head_branch': 'dev'}):
            with patch.object(instance, 'github', return_value={**run, **change}):
                with self.assertRaises(ValueError):
                    instance.verify_ci(job)
        with patch.object(instance, 'github', side_effect=[run, {'jobs': [
                {'name': 'Django checks and tests', 'conclusion': 'failure'}]}]):
            with self.assertRaises(ValueError):
                instance.verify_ci(job)


@unittest.skipUnless(shutil.which('php'), 'PHP CLI unavailable locally; required in CI')
class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / 'queue').mkdir()
        self.secret = 'a' * 64
        (self.root / 'secret').write_text(self.secret)
        self.config = {'DEPLOY_ENABLED': True, 'secret_file': str(self.root / 'secret'),
                       'state_dir': str(self.root), 'repository': 'a3ahmadi/dana-shop'}
        self.config_path = self.root / 'config.json'
        self.config_path.write_text(json.dumps(self.config))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        self.url = f'http://127.0.0.1:{port}/webhook.php'
        self.process = subprocess.Popen(['php', '-S', f'127.0.0.1:{port}', '-t', str(DEPLOY)],
                                        env={**os.environ, 'DANA_DEPLOY_CONFIG': str(self.config_path)},
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                urllib.request.urlopen(self.url, timeout=1)
            except urllib.error.HTTPError:
                break
            except urllib.error.URLError:
                time.sleep(.1)
        self.payload = {'repository': 'a3ahmadi/dana-shop', 'ref': 'refs/heads/main',
                        'sha': 'a' * 40, 'run_id': '123', 'run_attempt': '1',
                        'timestamp': int(time.time())}

    def tearDown(self):
        self.process.terminate()
        self.process.wait(timeout=10)
        self.temporary.cleanup()

    def send(self, payload=None, secret=None):
        body = json.dumps(payload or self.payload).encode()
        request = urllib.request.Request(self.url, data=body, headers={
            'Content-Type': 'application/json',
            'X-Hub-Signature-256': notify.signature(body, secret or self.secret)})
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.load(response)['status']
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)['status']

    def test_signature_freshness_branch_and_sha_validation(self):
        self.assertEqual(self.send(secret='wrong')[0], 403)
        for change in ({'timestamp': int(time.time()) - 301}, {'ref': 'refs/heads/dev'},
                       {'sha': '../outside'}, {'repository': 'someone/else'}):
            self.assertEqual(self.send({**self.payload, **change})[0], 422)
        self.assertEqual(list((self.root / 'queue').glob('*.json')), [])

    def test_repeated_delivery_is_queued_only_once_and_disabled_gate(self):
        self.assertEqual(self.send(), (202, 'queued'))
        self.assertEqual(self.send(), (200, 'queued'))
        self.assertEqual(len(list((self.root / 'queue').glob('*.json'))), 1)
        self.config['DEPLOY_ENABLED'] = False
        self.config_path.write_text(json.dumps(self.config))
        self.assertEqual(self.send(), (503, 'disabled'))


if __name__ == '__main__':
    unittest.main()
