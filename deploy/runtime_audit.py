"""Private, secret-free settings comparison and current-app smoke checks.

Run with base Python beside worker.py/database.py. Never deploys, rotates keys,
changes maintenance, restarts Passenger, installs packages or applies migrations.
The settings child uses the SAME signature implementation as preflight.
"""
import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit


DEFAULT_CONFIG = Path('/home/daftard1/.config/dana-shop/config.json')
RF_OPTIONS = (
    'DEFAULT_PERMISSION_CLASSES', 'DEFAULT_RENDERER_CLASSES',
    'DEFAULT_THROTTLE_CLASSES', 'DEFAULT_THROTTLE_RATES', 'NUM_PROXIES',
    'DEFAULT_AUTHENTICATION_CLASSES', 'DEFAULT_FILTER_BACKENDS',
)
JWT_OPTIONS = (
    'ACCESS_TOKEN_LIFETIME', 'REFRESH_TOKEN_LIFETIME', 'ROTATE_REFRESH_TOKENS',
    'BLACKLIST_AFTER_ROTATION', 'AUTH_HEADER_TYPES', 'ALGORITHM', 'SIGNING_KEY',
    'VERIFYING_KEY', 'AUDIENCE', 'ISSUER', 'LEEWAY',
)


def sibling(name):
    spec = importlib.util.spec_from_file_location('dana_audit_' + name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def option_signatures(value, names):
    # Unknown option names/values never appear in the report, including on errors.
    if not isinstance(value, dict):
        return {'other_options': digest(value)}
    result = {name: digest(value[name]) for name in names if name in value}
    result['other_options'] = digest({k: v for k, v in value.items() if k not in names})
    return result


def same_secret(left, right):
    import hmac
    return (isinstance(left, str) and isinstance(right, str) and bool(right)
            and hmac.compare_digest(left.encode(), right.encode()))


def key_checks(settings, expected):
    from rest_framework_simplejwt.settings import api_settings
    return {
        'django_key_matches_active_environment': same_secret(settings.SECRET_KEY, expected.get('DJANGO_SECRET_KEY')),
        'jwt_signer_matches_active_environment': same_secret(api_settings.SIGNING_KEY, expected.get('DJANGO_JWT_SIGNING_KEY')),
        'django_fallbacks_empty': not settings.SECRET_KEY_FALLBACKS,
    }


def settings_child(cfg, root, expected):
    helper = sibling('database')
    result = helper.runtime_signature(cfg, root)
    if not result['success']:
        # Only the existing safe diagnostic fields; never return a raw exception.
        return {'success': False, 'steps': result['steps']}
    from django.conf import settings
    helper.require(isinstance(settings.REST_FRAMEWORK, dict) and isinstance(settings.SIMPLE_JWT, dict),
                   'framework_settings_must_be_dicts')
    host = urlsplit(cfg['health_url']).hostname
    from django.http.request import validate_host
    paths = {}
    for name, suffix in (('MEDIA_ROOT', 'media'), ('STATIC_ROOT', 'staticfiles')):
        value = helper.normalize_filesystem_path(getattr(settings, name), Path(root).resolve(), cfg['app_dir'])
        path = Path(value) if isinstance(value, str) and value else None
        paths[name] = {
            'absolute': bool(path and path.is_absolute()),
            'is_app_default': bool(path and path == Path(cfg['app_dir']) / suffix),
            'directory_exists': bool(path and path.is_dir()),
            'readable': bool(path and os.access(path, os.R_OK | os.X_OK)),
            'writable': bool(path and os.access(path, os.W_OK | os.X_OK)),
        }
    base = sys.modules.get('config.settings')
    tracked = ('ALLOWED_HOSTS', 'MEDIA_ROOT', 'STATIC_ROOT', 'REST_FRAMEWORK', 'SIMPLE_JWT',
               'MOBILE_API_KEY_HASHES', 'SECURE_SSL_REDIRECT', 'SESSION_COOKIE_SECURE',
               'CSRF_COOKIE_SECURE', 'SECURE_HSTS_SECONDS')
    # Scalar policies are emitted as booleans, not arbitrary setting values.
    summary = {
        'health_host_allowed': bool(host and validate_host(host, settings.ALLOWED_HOSTS)),
        'allowed_hosts_has_wildcard': '*' in settings.ALLOWED_HOSTS,
        'paths': paths,
        'channel_security_file_exists': (Path(root) / 'core/security.py').is_file(),
        'uses_channel_authentication': list(settings.REST_FRAMEWORK.get('DEFAULT_AUTHENTICATION_CLASSES', ())) == ['core.security.ChannelAuthentication'],
        'mobile_hashes_configured': bool(getattr(settings, 'MOBILE_API_KEY_HASHES', [])),
        'https_policies': {name: getattr(settings, name) is True for name in (
            'SECURE_SSL_REDIRECT', 'SESSION_COOKIE_SECURE', 'CSRF_COOKIE_SECURE')},
        'hsts_is_one_year': settings.SECURE_HSTS_SECONDS == 31536000,
        'effective_differs_from_base': {name: digest(getattr(settings, name, None)) != digest(getattr(base, name, None)) for name in tracked},
    }
    # This command intentionally doesn't initialize the app registry or Redis/DB.
    # Effective SimpleJWT defaults are checked by health-current after django.setup.
    summary['django_key_matches_active_environment'] = same_secret(settings.SECRET_KEY, expected.get('DJANGO_SECRET_KEY'))
    summary['configured_jwt_signer_matches_active_environment'] = same_secret(settings.SIMPLE_JWT.get('SIGNING_KEY'), expected.get('DJANGO_JWT_SIGNING_KEY'))
    return {
        'success': True, 'summary': summary,
        '_signature': result['_signature'],
        '_setting_signatures': result['_setting_signatures'],
        '_option_signatures': {
            'REST_FRAMEWORK': option_signatures(settings.REST_FRAMEWORK, RF_OPTIONS),
            'SIMPLE_JWT': option_signatures(settings.SIMPLE_JWT, JWT_OPTIONS),
        },
    }


def health_child(cfg, expected):
    helper = sibling('database')
    report, state = helper.DiagnosticReport(), {}

    def startup():
        # Import the real startup, but call its documented factory directly ONLY
        # inside this short-lived CLI process. The live guard/file is untouched.
        marker = Path(cfg['state_dir']) / 'maintenance'
        helper.require(marker.is_file(), 'maintenance_required_for_private_probe')
        state['maintenance_before'] = marker.read_bytes()
        helper.require(Path(sys.prefix).resolve() == Path(cfg['venv_dir']).resolve(), 'virtualenv_prefix_mismatch')
        path = Path(cfg['app_dir']) / 'passenger_wsgi.py'
        helper.require(path.is_file() and not path.is_symlink(), 'inspect_actual_passenger_startup')
        spec = importlib.util.spec_from_file_location('dana_private_passenger_probe', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        factory = getattr(module, 'load_application', None)
        helper.require(callable(factory), 'documented_load_application_factory_required')
        state['application'] = factory()
        helper.require(callable(state['application']), 'wsgi_callable_required')

    loaded = report.step('current_passenger_factory', startup)

    def keys():
        from django.conf import settings
        checks = key_checks(settings, expected)
        state['key_checks'] = checks
        helper.require(settings.DEBUG is False, 'production_debug_must_be_false')
        helper.require(all(checks.values()), 'effective_keys_or_fallbacks_require_review')
        from django.core import signing
        from rest_framework_simplejwt.state import token_backend
        from datetime import datetime, timedelta, timezone
        signed = signing.dumps({'probe': True}, salt='dana-private-health')
        helper.require(signing.loads(signed, salt='dana-private-health') == {'probe': True}, 'django_signing_failed')
        # No user identity, issuance endpoint, outstanding-token row or blacklist write.
        payload = {'dana_private_health': True, 'exp': datetime.now(timezone.utc) + timedelta(seconds=30)}
        encoded = token_backend.encode(payload)
        helper.require(token_backend.decode(encoded)['dana_private_health'] is True, 'jwt_roundtrip_failed')
        helper.require(same_secret(token_backend.signing_key, expected.get('DJANGO_JWT_SIGNING_KEY')),
                       'cached_jwt_backend_key_mismatch')
        return checks

    keyed = report.step('current_keys_and_signing', keys, requires=loaded)
    if not keyed and 'key_checks' in state:
        report.steps[-1].update(state['key_checks'])

    def checks():
        from django.core.checks import run_checks, ERROR
        messages = run_checks(include_deployment_checks=True)
        # Check IDs are allowlisted syntax, never message text/object repr/hints.
        import re
        ids = sorted({m.id for m in messages if isinstance(m.id, str) and re.fullmatch(r'[A-Za-z0-9_.]{1,80}', m.id)})
        state['check_ids'] = ids
        helper.require(not any(m.level >= ERROR for m in messages), 'django_system_check_errors')
        return {'check_ids': ids}

    checked = report.step('current_django_checks', checks, requires=keyed)
    if state.get('check_ids') and not checked:
        report.steps[-1]['check_ids'] = state['check_ids']

    def migrations():
        from django.db import connections
        from django.db.migrations.executor import MigrationExecutor
        # Read applied migration metadata; never MigrationExecutor.migrate().
        executor = MigrationExecutor(connections['default'])
        executor.loader.check_consistent_history(connections['default'])
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
        helper.require(not pending, 'current_code_has_unapplied_migrations')

    report.step('current_migration_consistency', migrations, requires=checked)

    def cache():
        from django.conf import settings
        helper.require(settings.CACHES['default']['BACKEND'] == 'django_redis.cache.RedisCache',
                       'review_custom_cache_health_probe')
        from django_redis import get_redis_connection
        client = get_redis_connection('default')
        helper.require(client.ping() is True, 'redis_ping_failed')

    report.step('current_redis_ping', cache, requires=checked)

    def request(path):
        from django.test import RequestFactory
        host = urlsplit(cfg['health_url']).netloc
        helper.require(bool(host), 'health_host_missing')
        environ = RequestFactory().get(path, secure=True, HTTP_HOST=host).environ
        received = {}
        def start_response(status, headers, exc_info=None):
            received['status'] = int(status.split()[0])
        response = state['application'](environ, start_response)
        try:
            for _ in response:
                pass  # Render/consume the response, never emit HTML, cookies or headers.
        finally:
            if hasattr(response, 'close'):
                response.close()
        helper.require(received.get('status') == 200, 'current_wsgi_expected_200')
        return {'status_code': received['status'], 'synthetic_https': True}

    for path, label in (('/', 'home'), ('/login/', 'login')):
        report.step('current_wsgi_' + label, lambda path=path: request(path), requires=checked)
    def maintenance_unchanged():
        marker = Path(cfg['state_dir']) / 'maintenance'
        helper.require(marker.is_file() and marker.read_bytes() == state['maintenance_before'],
                       'maintenance_changed_during_probe')
    report.step('current_maintenance_unchanged', maintenance_unchanged,
                requires='maintenance_before' in state)
    result = report.output()
    result['diagnostic'] = 'current-runtime-health-v1'
    return result


def launch(cfg, env, config_path, command, root):
    result = subprocess.run([cfg['python'], str(Path(__file__).resolve()), command,
                             '--config', str(config_path), '--source-root', str(root)],
                            cwd=cfg['app_dir'], env={**env, 'PYTHONDONTWRITEBYTECODE': '1'},
                            capture_output=True, timeout=120)
    # Never relay raw child stdout/stderr (including fatal interpreter errors).
    value = json.loads(result.stdout)
    if result.returncode or value.get('success') is not True:
        return {'success': False, 'steps': value.get('steps', [])}
    return value


def audit(args):
    helper, worker_module = sibling('database'), sibling('worker')
    helper.check_file(args.config, private=True)
    cfg = json.loads(args.config.read_text())
    helper.require(cfg.get('DEPLOY_ENABLED') is False, 'deployment_must_remain_disabled')
    worker = worker_module.Worker(cfg)
    worker.config_path = args.config.resolve()
    if args.command == 'health-current':
        worker.verify_local(json.loads(worker.manifest.read_text()), {})
        return launch(cfg, worker.env, args.config.resolve(), '_health', worker.app)
    current = launch(cfg, worker.env, args.config.resolve(), '_settings', worker.app)
    latest = worker.git('rev-parse', 'refs/remotes/origin/main').decode().strip()
    files = worker.files_at(latest)
    worker.verify_local(json.loads(worker.manifest.read_text()), files)
    with tempfile.TemporaryDirectory(prefix='audit-candidate-', dir=worker.state) as temporary:
        root = Path(temporary)
        for name, data in files.items():
            target = worker_module.safe_path(root, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        candidate = launch(cfg, worker.env, args.config.resolve(), '_settings', root)
    result = {'success': current['success'] and candidate['success'],
              'current': {k: v for k, v in current.items() if not k.startswith('_')},
              'candidate': {k: v for k, v in candidate.items() if not k.startswith('_')}}
    if result['success']:
        result['settings_comparison'] = worker_module.setting_differences(current['_setting_signatures'], candidate['_setting_signatures'])
        result['settings_match'] = current['_signature'] == candidate['_signature']
        helper.require(result['settings_match'] == (not any(result['settings_comparison'].values())),
                       'comparison_metadata_inconsistent')
        result['option_differences'] = {
            name: worker_module.setting_differences(current['_option_signatures'][name], candidate['_option_signatures'][name])
            for name in ('REST_FRAMEWORK', 'SIMPLE_JWT')}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('settings', 'health-current', '_settings', '_health'))
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    parser.add_argument('--source-root', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    # Capture arbitrary imports/settings/startup/driver prints, even before failure.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            if args.command.startswith('_'):
                cfg = json.loads(args.config.read_text())
                expected = json.loads(Path(cfg['environment_file']).read_text())
                sys.path.insert(0, str(args.source_root.resolve()))
                result = (settings_child(cfg, args.source_root, expected) if args.command == '_settings'
                          else health_child(cfg, expected))
            else:
                result = audit(args)
        except Exception as error:
            # No exception args/repr/message/traceback/path/secret/hash output.
            result = {'success': False, 'steps': [{'stage': 'runtime_audit', 'status': 'failed',
                                                  **sibling('database').safe_exception(error)}]}
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['success'] else 1)


if __name__ == '__main__':
    main()
