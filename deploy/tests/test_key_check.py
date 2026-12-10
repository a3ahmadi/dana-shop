import ast
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('key_check_tests', ROOT / 'deploy/key_check.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class SecretKeyPolicyTests(unittest.TestCase):
    def test_profile_matches_actual_project_production_guard(self):
        from django.core.exceptions import ImproperlyConfigured
        tree = ast.parse((ROOT / 'config/settings.py').read_text(encoding='utf-8'))
        # Execute the real assignment/guards, without importing deployment settings/.env.
        nodes = [node for node in tree.body if
                 isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'SECRET_KEY' for t in node.targets)
                 or isinstance(node, ast.If) and any(isinstance(n, ast.Name) and n.id == 'SECRET_KEY' for n in ast.walk(node))]
        code = compile(ast.Module(body=nodes, type_ignores=[]), '<key-policy>', 'exec')
        from django.core.checks.security.base import _check_secret_key
        for value in ('', 'a' * 49, 'a' * 50, 'django-insecure-' + 'abcde' * 12,
                      'abcde' * 10, 'Django-insecure-' + 'abcde' * 12, ' ' + 'abcde' * 10):
            with self.subTest(case_length=len(value)):
                try:
                    exec(code, {'DEBUG': False, 'os': SimpleNamespace(getenv=lambda *args: value),
                                'ImproperlyConfigured': ImproperlyConfigured})
                    passed = True
                except ImproperlyConfigured:
                    passed = False
                profile = tool.key_status(value)
                self.assertEqual(profile['passes_project_production_guard'], passed)
                self.assertEqual(profile['passes_django_deploy_heuristic'], _check_secret_key(value))
                if value:
                    self.assertNotIn(value, json.dumps(profile))

    def fixture(self, root):
        private = root / 'private'
        private.mkdir()
        active = private / 'production.env.json'
        active.write_text(json.dumps({'DJANGO_SECRET_KEY': 'OLD_TEST_ONLY', 'REDIS_URL': 'keep-this-setting'}))
        active.chmod(0o600)
        config = private / 'config.json'
        config.write_text(json.dumps({'DEPLOY_ENABLED': False, 'environment_file': str(active),
                                     'app_dir': str(root / 'app'), 'repo_dir': str(root / 'repo')}))
        config.chmod(0o600)
        return config, active

    def test_prepare_is_private_exclusive_and_never_activates(self):
        with tempfile.TemporaryDirectory() as temporary:
            config, active = self.fixture(Path(temporary))
            before = active.read_bytes()
            result = tool.prepare(config)
            pending = active.with_name('production.env.next.json')
            values = json.loads(pending.read_text())
            self.assertEqual(active.read_bytes(), before)
            self.assertFalse(result['activated'])
            self.assertEqual(values['REDIS_URL'], 'keep-this-setting')
            for name in ('DJANGO_SECRET_KEY', 'DJANGO_JWT_SIGNING_KEY'):
                self.assertTrue(tool.key_status(values[name])['passes_django_deploy_heuristic'])
                self.assertNotIn(values[name], json.dumps(result))
            self.assertNotEqual(values['DJANGO_SECRET_KEY'], values['DJANGO_JWT_SIGNING_KEY'])
            if os.name == 'posix':
                self.assertEqual(pending.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                tool.prepare(config)
            self.assertEqual(active.read_bytes(), before)

    def test_historical_match_is_boolean_and_never_prints_the_key(self):
        secret = 'HISTORICAL_TEST_ONLY'
        patch_text = ('-SECRET_KEY = ' + repr(secret) + '\n+SECRET_KEY = os.getenv("DJANGO_SECRET_KEY")\n').encode()
        with patch.object(tool.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=patch_text)), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertTrue(tool.matches_history('/fake/repo', secret))
            self.assertFalse(tool.matches_history('/fake/repo', 'different'))
        self.assertNotIn(secret, output.getvalue())
