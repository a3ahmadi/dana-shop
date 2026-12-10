import contextlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location('deployment_database', Path(__file__).parents[1] / 'database.py')
dbtool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dbtool)


class DatabaseSecurityTests(unittest.TestCase):
    def test_strict_session_init_is_whitelisted_without_allowing_arbitrary_sql(self):
        self.assertTrue(dbtool.safe_session_init({'OPTIONS': {'init_command': dbtool.SAFE_STRICT_SQL}}))
        self.assertFalse(dbtool.safe_session_init({'OPTIONS': {'init_command': dbtool.SAFE_STRICT_SQL + '; DELETE FROM orders_order'}}))

    def test_non_strict_mode_is_rejected(self):
        from unittest.mock import MagicMock
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ('NO_ENGINE_SUBSTITUTION',)
        with self.assertRaises(dbtool.DiagnosticFailure):
            dbtool.require_strict_mode(connection)
        cursor.fetchone.return_value = ('NO_ENGINE_SUBSTITUTION,STRICT_TRANS_TABLES',)
        dbtool.require_strict_mode(connection)
    def test_password_is_only_in_private_temporary_file_and_is_removed(self):
        with tempfile.TemporaryDirectory() as root:
            db = {'USER': 'tester', 'PASSWORD': 'quoted"\\password\n!', 'HOST': 'localhost'}
            with dbtool.credentials(db, root) as filename:
                path = Path(filename)
                self.assertIn('password=', path.read_text())
                self.assertNotIn(db['PASSWORD'], str(path))
                if os.name != 'nt':
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertFalse(path.exists())

    def test_client_failure_does_not_expose_raw_stderr(self):
        with patch.object(dbtool.subprocess, 'run', return_value=Mock(returncode=1, stderr=b'PRIVATE_PASSWORD')):
            with self.assertRaises(RuntimeError) as error:
                dbtool.execute(['mysql', '--defaults-file=/private/options'])
            self.assertNotIn('PRIVATE_PASSWORD', str(error.exception))

    def test_mysql_dump_is_atomic_and_uses_consistent_snapshot(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            db = {'NAME': 'test_db', 'USER': 'tester', 'PASSWORD': 'PRIVATE_PASSWORD'}
            seen = []
            def execute(args, output=None):
                self.assertNotIn('PRIVATE_PASSWORD', ' '.join(args))
                self.assertTrue(args[1].startswith('--defaults-file='))
                self.assertTrue(Path(args[1].split('=', 1)[1]).exists())
                seen.extend(args)
                output.write(b'-- snapshot\nCREATE TABLE example(id int);')
            with patch.object(dbtool, 'inspect_mysql'), patch.object(dbtool, 'tools', return_value=('mysqldump', 'mysql')), \
                    patch.object(dbtool.subprocess, 'run', return_value=Mock(stdout=b'MySQL 8')), \
                    patch.object(dbtool, 'execute', side_effect=execute):
                dbtool.mysql_backup(db, {}, root / 'database.sql', Mock())
            self.assertIn('--single-transaction', seen)
            self.assertIn('--skip-lock-tables', seen)
            self.assertTrue((root / 'database.sql').exists())
            self.assertEqual(list(root.glob('.mysql-*')), [])

    def test_mysql_refuses_non_transactional_tables(self):
        from unittest.mock import MagicMock
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ('STRICT_TRANS_TABLES',)
        cursor.fetchall.return_value = [('orders', 'MyISAM', 'BASE TABLE')]
        with self.assertRaises(ValueError):
            dbtool.inspect_mysql(connection)

    def test_backend_mismatch_blocks_operations(self):
        with self.assertRaises(ValueError):
            dbtool.operate('inspect', '.', {'expected_database_engine': 'django.db.backends.mysql'},
                           {'ENGINE': 'django.db.backends.sqlite3', 'NAME': 'missing'})


@unittest.skipUnless(os.environ.get('DEPLOY_TEST_MYSQL') == 'true', 'Disposable CI MySQL only')
class MySQLIntegrationTests(unittest.TestCase):
    def test_real_mysql_backup_and_restore_only_in_disposable_ci_database(self):
        from django.conf import settings
        if not settings.configured:
            settings.configure(DATABASES={'default': {'ENGINE': 'django.db.backends.mysql',
                'NAME': 'deploy_test', 'USER': 'root', 'PASSWORD': 'ci-only-password',
                'HOST': '127.0.0.1', 'PORT': '3306'}}, USE_TZ=True)
        from django.db import connections
        connection = connections['default']
        self.assertEqual(connection.settings_dict['NAME'], 'deploy_test')
        with connection.cursor() as cursor:
            cursor.execute('CREATE TABLE backup_probe (id INT PRIMARY KEY, copy_id INT GENERATED ALWAYS AS (id * 2) STORED) ENGINE=InnoDB')
            cursor.execute('INSERT INTO backup_probe (id) VALUES (1)')
        cfg = {'expected_database_engine': 'django.db.backends.mysql'}
        with tempfile.TemporaryDirectory() as root:
            dbtool.operate('backup', root, cfg, connection.settings_dict, connection)
            with connection.cursor() as cursor:
                cursor.execute('INSERT INTO backup_probe (id) VALUES (2)')
                cursor.execute('CREATE TABLE post_backup_table (id INT) ENGINE=InnoDB')
            dbtool.operate('restore', root, cfg, connection.settings_dict, connection)
            with connection.cursor() as cursor:
                cursor.execute('SELECT id, copy_id FROM backup_probe')
                self.assertEqual(cursor.fetchall(), ((1, 2),))
                cursor.execute("SHOW TABLES LIKE 'post_backup_table'")
                self.assertEqual(cursor.fetchall(), ())
        connection.close()
