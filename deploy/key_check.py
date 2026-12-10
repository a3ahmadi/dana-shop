"""Secret-free checks and offline preparation. Never activates a key or imports Django."""
import argparse
import ast
import json
import os
from pathlib import Path
import secrets
import subprocess

DEFAULT_CONFIG = Path('/home/daftard1/.config/dana-shop/config.json')


def key_status(value):
    is_string = isinstance(value, str)
    present = is_string and bool(value)
    length_ok = is_string and len(value) >= 50
    prefix = is_string and value.startswith('django-insecure-')
    distinct_ok = is_string and len(set(value)) >= 5
    return {
        'is_string': is_string,
        'present': present,
        'length_at_least_50': length_ok,
        'development_prefix_present': prefix,
        'at_least_5_distinct_characters': distinct_ok,
        'has_outer_whitespace': is_string and value != value.strip(),
        'passes_project_production_guard': bool(present and length_ok and not prefix),
        'passes_django_deploy_heuristic': bool(present and length_ok and distinct_ok and not prefix),
        'randomness_verified': False,
    }


def load_private(config_path):
    cfg = json.loads(config_path.read_text())
    if cfg.get('DEPLOY_ENABLED') is not False:
        raise ValueError('deployment_must_remain_disabled')
    path = Path(cfg['environment_file'])
    if not path.is_absolute() or path.is_symlink():
        raise ValueError('private_environment_path_required')
    for key in ('app_dir', 'repo_dir'):
        if Path(cfg[key]).resolve() in path.resolve().parents:
            raise ValueError('environment_must_be_outside_application_and_repository')
    for file in (config_path, path):
        if os.name == 'posix' and file.stat().st_mode & 0o077:
            raise ValueError('private_files_require_0600')
    env = json.loads(path.read_text())
    if not isinstance(env, dict) or any(not isinstance(value, str) for value in env.values()):
        raise ValueError('environment_values_must_be_strings')
    return cfg, path, env


def matches_history(repo, value):
    # Scoped check of literal SECRET_KEY assignments; never claim a full secret scan.
    result = subprocess.run(['git', '-C', str(repo), 'log', '--all', '-p', '--format=',
                             '--', 'config/settings.py'], capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError('history_check_failed')
    for line in result.stdout.decode('utf-8', 'replace').splitlines():
        if line.startswith(('+++', '---')):
            continue
        source = line[1:] if line[:1] in ('+', '-', ' ') else line
        if not source.startswith('SECRET_KEY'):
            continue
        try:
            tree = ast.parse(source)
            assignment = tree.body[0]
            if isinstance(assignment, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == 'SECRET_KEY' for target in assignment.targets):
                historical = ast.literal_eval(assignment.value)
                if isinstance(historical, str) and secrets.compare_digest(historical.encode(), value.encode()):
                    return True
        except (ValueError, SyntaxError, TypeError, IndexError):
            continue
    return False


def prepare(config_path):
    cfg, active, env = load_private(config_path)
    target = active.with_name('production.env.next.json')
    if target == active:
        raise ValueError('pending_path_must_differ_from_active_path')
    pending = {**env, 'DJANGO_SECRET_KEY': secrets.token_urlsafe(64),
               'DJANGO_JWT_SIGNING_KEY': secrets.token_urlsafe(64)}
    # O_EXCL: never overwrite a previously prepared key; file is private from creation.
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(pending, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return {'prepared': True, 'activated': False, 'active_environment_unchanged': True,
            'django_key': key_status(pending['DJANGO_SECRET_KEY']),
            'jwt_key': key_status(pending['DJANGO_JWT_SIGNING_KEY'])}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=('check', 'prepare'))
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    parser.add_argument('--check-history', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.command == 'prepare':
            result = prepare(args.config)
        else:
            cfg, _, env = load_private(args.config)
            value = env.get('DJANGO_SECRET_KEY')
            result = {'environment_key': key_status(value), 'active_environment_unchanged': True}
            if args.check_history:
                result['matches_literal_key_in_settings_history'] = (
                    matches_history(cfg['repo_dir'], value) if isinstance(value, str) and value else False)
        print(json.dumps(result, indent=2))
        if args.command == 'check' and (
                not result['environment_key']['passes_django_deploy_heuristic'] or
                result.get('matches_literal_key_in_settings_history') is True):
            raise SystemExit(1)
    except Exception as error:
        # Exception messages, paths, source, argv and values are intentionally omitted.
        print(json.dumps({'success': False, 'exception': type(error).__name__}))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
