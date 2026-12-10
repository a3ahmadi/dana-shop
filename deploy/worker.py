"""Private cPanel cron worker. Standard library only; never run from public_html."""
import argparse
import contextlib
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import traceback
import urllib.error
import urllib.request

CONFIG = Path('/home/daftard1/.config/dana-shop/config.json')
RUNTIME_DIRS = {'accounts', 'addresses', 'cart', 'checkouts', 'config', 'core',
                'orders', 'payment', 'products', 'storefront'}
RUNTIME_FILES = {'manage.py', 'requirements.txt'}
PROTECTED = {'.env', '.htaccess', 'passenger_wsgi.py', 'local_settings.py', 'media',
             'staticfiles', 'db.sqlite3', 'tmp', '.git', 'venv', '.venv'}


def diagnose_database(config_path):
    # Bypass Worker construction: broken paths/environment must also be diagnosable.
    spec = importlib.util.spec_from_file_location('dana_database_diagnostic', Path(__file__).with_name('database.py'))
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    report = helper.DiagnosticReport()
    state = {}

    def config_load():
        helper.check_file(config_path, private=True)
        state['cfg'] = json.loads(Path(config_path).read_text())
        helper.require(state['cfg'].get('DEPLOY_ENABLED') is False, 'disable_deployment_before_diagnosis')

    def path_check(key):
        cfg = state['cfg']
        path = Path(cfg[key])
        helper.require(path.is_absolute() and path.is_dir() and os.access(path, os.R_OK | os.X_OK), 'directory_unavailable')
        if key == 'state_dir' and os.name == 'posix':
            helper.require(not path.stat().st_mode & 0o077, 'state_directory_requires_0700')

    def interpreter_paths():
        cfg = state['cfg']
        helper.check_file(cfg['python'], executable=True)
        helper.check_file(Path(cfg['venv_dir']) / 'pyvenv.cfg')
        helper.check_file(Path(__file__).with_name('database.py').resolve())

    def environment():
        cfg = state['cfg']
        path = Path(cfg['environment_file'])
        helper.check_file(path, private=True)
        helper.require(not any(Path(cfg[key]).resolve() in path.resolve().parents
                               for key in ('app_dir', 'repo_dir')), 'environment_must_be_private')
        value = json.loads(path.read_text())
        helper.require(isinstance(value, dict) and all(isinstance(v, str) for v in value.values()), 'environment_values_must_be_strings')
        helper.require(bool(value.get('DJANGO_SETTINGS_MODULE')), 'settings_module_unset')
        state['env'] = {**os.environ, **value, 'DJANGO_DEBUG': 'false'}

    config_ok = report.step('config_file', config_load)
    path_results = [report.step('path_' + key, lambda key=key: path_check(key), requires=config_ok)
                    for key in ('app_dir', 'repo_dir', 'venv_dir', 'state_dir')]
    interpreter_ok = report.step('interpreter_files', interpreter_paths, requires=config_ok)
    paths_ok = all(path_results) and interpreter_ok
    env_ok = report.step('production_environment', environment, requires=config_ok)
    if paths_ok and env_ok:
        cfg = state['cfg']
        try:
            child = subprocess.run([cfg['python'], str(Path(__file__).with_name('database.py').resolve()),
                                    'diagnose', cfg['state_dir'], str(Path(config_path).resolve())],
                                   cwd=cfg['app_dir'], env=state['env'], capture_output=True, timeout=120)
            # Only structured allowlisted fields are forwarded. Never raw stderr/stdout.
            result = json.loads(child.stdout)
            helper.require(result.get('diagnostic') == 'diagnose-db-v1', 'invalid_child_report')
            allowed = {'stage', 'status', 'reason', 'exception', 'mysql_errno', 'os_errno', 'line',
                       'exit_code', 'engine', 'engine_matches', 'django_setup_executed',
                       'prefix_matches', 'manual_activation_required', 'dump_family', 'dump_version',
                       'client_family', 'client_version'}
            report.steps.extend({k: v for k, v in step.items() if k in allowed} for step in result['steps'])
            if child.returncode and result.get('success'):
                raise helper.DiagnosticFailure('child_exit_report_mismatch')
        except Exception as error:
            report.steps.append({'stage': 'diagnostic_subprocess', 'status': 'failed', **helper.safe_exception(error)})
    else:
        report.step('diagnostic_subprocess', lambda: None, requires=False)
    result = report.output()
    print(json.dumps(result, indent=2))
    return 0 if result['success'] else 1


def atomic_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2), encoding='utf-8')
    temporary.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def setting_differences(current, candidate):
    """Inputs are validated private digest maps; output is setting names only."""
    before, after = set(current), set(candidate)
    return {'added': sorted(after - before), 'removed': sorted(before - after),
            'changed': sorted(name for name in before & after if current[name] != candidate[name])}


def runtime_path(name):
    parts = PurePosixPath(name).parts
    if not parts or name.startswith('/') or '..' in parts or '\\' in name:
        raise ValueError('Unsafe archive/manifest path')
    managed = parts[0] in RUNTIME_DIRS or name in RUNTIME_FILES
    if managed and any(p in PROTECTED or p.startswith('.env.') for p in parts):
        raise ValueError('Protected runtime path')
    return managed


def safe_path(root, name):
    if not runtime_path(name):
        raise ValueError('Not a managed runtime path')
    target = root / name
    for path in (target, *target.parents):
        if path == root:
            break
        if path.is_symlink():
            raise ValueError('Symlink in managed application path')
    if root.resolve() not in target.resolve().parents:
        raise ValueError('Path escapes application root')
    return target


def archive_files(raw):
    result = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for member in archive:
            if member.isdir():
                continue
            # Never extract repository symlinks, hardlinks or special files.
            if not member.isfile():
                raise ValueError('Repository contains a link or special file')
            if runtime_path(member.name):
                result[member.name] = archive.extractfile(member).read()
    if not RUNTIME_FILES.issubset(result):
        raise ValueError('Missing Django runtime files')
    return result


class Worker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.config_path = CONFIG
        self.state = Path(cfg['state_dir'])
        self.app = Path(cfg['app_dir'])
        self.repo = Path(cfg['repo_dir'])
        self.venv = Path(cfg['venv_dir'])
        self.python = cfg['python']
        for path in (self.state, self.app, self.repo, self.venv):
            if not path.is_absolute() or path.is_symlink():
                raise ValueError('Expected absolute non-symlink root paths')
        roots = [p.resolve() for p in (self.state, self.app, self.repo, self.venv)]
        for i, root in enumerate(roots):
            if any(root == other or root in other.parents or other in root.parents
                   for other in roots[i + 1:]):
                raise ValueError('State, app, repository and virtualenv must be separate')
        if Path(self.python).parent.resolve() != (self.venv / 'bin').resolve():
            raise ValueError('Python must be in the configured virtualenv bin directory')
        if not (self.venv / 'pyvenv.cfg').is_file():
            raise ValueError('Configured virtualenv must contain pyvenv.cfg')
        self.maintenance = self.state / 'maintenance'
        self.manifest = self.state / 'manifest.json'
        env_file = Path(cfg.get('environment_file', CONFIG.parent / 'production.env.json'))
        if not env_file.is_absolute() or not env_file.is_file():
            raise ValueError('Private production environment JSON file required')
        if any(root.resolve() in env_file.resolve().parents for root in (self.app, self.repo)):
            raise ValueError('Production environment must remain outside app and repository')
        if os.name == 'posix' and env_file.stat().st_mode & 0o077:
            raise ValueError('Production environment file must have mode 0600')
        environment = json.loads(env_file.read_text())
        if not isinstance(environment, dict) or any(not isinstance(v, str) for v in environment.values()):
            raise ValueError('Production environment values must be strings')
        self.env = {**os.environ, **environment, 'GIT_TERMINAL_PROMPT': '0'}
        if not self.env.get('DJANGO_SETTINGS_MODULE'):
            raise ValueError('Explicit production DJANGO_SETTINGS_MODULE required')
        self.env['DJANGO_DEBUG'] = 'false'

    def run(self, args, *, cwd=None, capture=False, timeout=600):
        # Never log secrets, environment or remote URL (which may contain credentials).
        print('Running:', Path(str(args[0])).name,
              'git-operation' if Path(str(args[0])).name == 'git' else ' '.join(args[1:]), flush=True)
        try:
            result = subprocess.run(args, cwd=cwd or self.app, env=self.env,
                                    stdout=subprocess.PIPE if capture else sys.stdout,
                                    stderr=subprocess.PIPE,
                                    timeout=timeout, check=True)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            raise RuntimeError('Command failed or timed out; stderr suppressed to protect production credentials') from None
        return result.stdout if capture else None

    def database(self, action, directory):
        # Sensitive Django settings remain inside this child; output never contains them.
        self.run([self.python, str(Path(__file__).with_name('database.py').resolve()),
                  action, str(directory), str(self.config_path)])

    def validate_candidate(self, files):
        def signature(root):
            result = self.signature_result(root)
            if not result.get('success'):
                failed = next((s for s in result['steps'] if s['status'] == 'failed'), {})
                raise RuntimeError('runtime-signature failed at ' + failed.get('stage', 'unknown') +
                                   ' (' + failed.get('exception', 'DiagnosticFailure') + ')')
            return result['_signature']
        original = signature(self.app)
        with tempfile.TemporaryDirectory(prefix='candidate-', dir=self.state) as temporary:
            root = Path(temporary)
            for name, data in files.items():
                target = safe_path(root, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            if signature(root) != original:
                raise ValueError('Candidate changes effective production settings; preserve private overrides before deployment')

    def signature_result(self, root):
        """Capture private child IPC. Never print stdout, stderr or a fingerprint."""
        try:
            child = subprocess.run([self.python, str(Path(__file__).with_name('database.py').resolve()),
                                    'runtime-signature', str(root), str(self.config_path)],
                                   cwd=self.app, env={**self.env, 'PYTHONDONTWRITEBYTECODE': '1'},
                                   capture_output=True, timeout=120)
            result = json.loads(child.stdout)
            if result.get('diagnostic') != 'diagnose-preflight-v1':
                raise ValueError('Unexpected helper protocol')
            clean = []
            for entry in result['steps']:
                # Only names generated by the diagnostic protocol, no value strings.
                item = {}
                for key in ('stage', 'status', 'reason', 'exception'):
                    if key in entry:
                        value = entry[key]
                        if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,120}', value):
                            raise ValueError('Invalid diagnostic label')
                        item[key] = value
                for key in ('mysql_errno', 'os_errno', 'line', 'exit_code'):
                    if type(entry.get(key)) is int:
                        item[key] = entry[key]
                clean.append(item)
            success = (child.returncode == 0 and result.get('success') is True and
                       bool(clean) and all(s.get('status') == 'ok' for s in clean))
            if not success and not any(s.get('status') == 'failed' for s in clean):
                clean.append({'stage': 'signature_child_exit', 'status': 'failed', 'exit_code': child.returncode})
            digest = result.get('_signature')
            if success and (not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest)):
                raise ValueError('Missing fingerprint')
            fields = result.get('_setting_signatures')
            if success and (not isinstance(fields, dict) or not fields or any(
                    not isinstance(name, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,127}', name) or
                    not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value)
                    for name, value in fields.items())):
                raise ValueError('Missing or invalid per-setting comparison metadata')
            return {'success': success, 'steps': clean, '_signature': digest if success else None,
                    '_setting_signatures': fields if success else {}}
        except Exception as error:
            spec = importlib.util.spec_from_file_location('dana_signature_error', Path(__file__).with_name('database.py'))
            helper = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(helper)
            return {'success': False, '_signature': None, '_setting_signatures': {}, 'steps': [
                {'stage': 'signature_subprocess', 'status': 'failed', **helper.safe_exception(error)}]}

    def diagnose_preflight(self, sha=None):
        spec = importlib.util.spec_from_file_location('dana_preflight_report', Path(__file__).with_name('database.py'))
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        report = helper.DiagnosticReport()
        report.step('deployment_disabled', lambda: helper.require(
            self.cfg.get('DEPLOY_ENABLED') is False, 'disable_deployment_before_diagnosis'))
        if not report.output()['success']:
            return report.output()
        original = self.signature_result(self.app)
        report.steps.extend({**step, 'scope': 'current'} for step in original['steps'])
        state = {}
        def source():
            # Use already fetched origin/main; no fetch, checkout, install or DB access.
            latest = self.git('rev-parse', 'refs/remotes/origin/main').decode().strip()
            helper.require(not sha or sha == latest, 'requested_commit_not_local_origin_main')
            state['files'] = self.files_at(latest)
        available = report.step('candidate_archive', source)
        report.step('manifest_validation', lambda: self.verify_local(
            json.loads(self.manifest.read_text()), state['files']), requires=available)
        if available:
            try:
                with tempfile.TemporaryDirectory(prefix='diagnose-candidate-', dir=self.state) as temporary:
                    root = Path(temporary)
                    for name, data in state['files'].items():
                        target = safe_path(root, name)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(data)
                    candidate = self.signature_result(root)
                    report.steps.extend({**step, 'scope': 'candidate'} for step in candidate['steps'])
                    comparable = original['success'] and candidate['success']
                    if comparable:
                        differences = setting_differences(original['_setting_signatures'], candidate['_setting_signatures'])
                        def compare():
                            # Aggregate fingerprint remains authoritative. Never
                            # accept an equal/empty metadata map over a mismatch.
                            equal = original['_signature'] == candidate['_signature']
                            helper.require(equal == (not any(differences.values())),
                                           'comparison_metadata_inconsistent')
                            helper.require(equal and
                                           not any(differences.values()), 'effective_production_settings_differ')
                        report.step('settings_comparison', compare)
                        report.steps[-1].update(differences)
                    else:
                        report.step('settings_comparison', lambda: None, requires=False)
            except Exception as error:
                report.steps.append({'stage': 'candidate_staging', 'status': 'failed', **helper.safe_exception(error)})
        result = report.output()
        result['diagnostic'] = 'diagnose-preflight-v1'
        return result

    def preflight(self, sha=None):
        self.verify_python()
        self.git('fetch', '--no-tags', 'origin', 'main')
        latest = self.git('rev-parse', 'FETCH_HEAD').decode().strip()
        if sha and sha != latest:
            raise ValueError('Requested preflight SHA is not current main')
        files = self.files_at(latest)
        self.verify_local(json.loads(self.manifest.read_text()), files)
        self.validate_candidate(files)
        self.database('inspect', self.state)
        print('Preflight passed for commit:', latest)

    def git(self, *args):
        return self.run(['git', *args], cwd=self.repo, capture=True)

    def verify_python(self):
        code = ('import sys\nfrom pathlib import Path\n'
                f'if Path(sys.prefix).resolve()!=Path({str(self.venv)!r}).resolve():\n'
                '    raise SystemExit("Configured Python does not activate the application virtualenv")\n'
                'if sys.version_info[:2]!=(3,11):\n'
                '    raise SystemExit("Application Python must be 3.11")\n'
                'print(sys.version)')
        self.run([self.python, '-c', code])

    def github(self, route):
        headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'dana-shop-deploy',
                   'X-GitHub-Api-Version': '2022-11-28'}
        token_path = Path(self.cfg['github_token_file'])
        if token_path.is_file():
            headers['Authorization'] = 'Bearer ' + token_path.read_text().strip()
        url = f"https://api.github.com/repos/{self.cfg['repository']}/{route}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
            return json.load(response)

    def verify_ci(self, job):
        if not re.fullmatch('[0-9a-f]{40}', job['sha']):
            raise ValueError('Invalid SHA')
        for name in ('run_id', 'run_attempt'):
            if not re.fullmatch('[1-9][0-9]{0,19}', job[name]):
                raise ValueError('Invalid run identifier')
        if job['repository'] != self.cfg['repository'] or job['ref'] != 'refs/heads/main':
            raise ValueError('Wrong repository or branch')
        route = f"actions/runs/{job['run_id']}/attempts/{job['run_attempt']}"
        run = self.github(route)
        if (run['head_sha'] != job['sha'] or run['head_branch'] != 'main'
                or run['event'] not in ('push', 'workflow_dispatch')
                or run['path'] != '.github/workflows/ci-cd.yml'
                or run['repository']['full_name'] != self.cfg['repository']):
            raise ValueError('Run does not match approved workflow/commit')
        jobs = self.github(route + '/jobs?per_page=100')['jobs']
        succeeded = {j['name'] for j in jobs if j['conclusion'] == 'success'}
        if not {'Django checks and tests', 'MySQL backup and recovery'}.issubset(succeeded):
            raise ValueError('Required CI job has not succeeded')

    def files_at(self, sha):
        return archive_files(self.git('archive', '--format=tar', sha))

    def adopt(self):
        if self.manifest.exists():
            raise ValueError('Already adopted; do not overwrite manifest')
        inventory = {}
        for directory in RUNTIME_DIRS:
            root = self.app / directory
            if root.is_symlink():
                raise ValueError('Runtime directories must not be symlinks')
            if root.exists():
                for path in root.rglob('*'):
                    if '__pycache__' in path.parts or path.suffix == '.pyc':
                        continue
                    name = path.relative_to(self.app).as_posix()
                    if path.is_symlink():
                        raise ValueError('Resolve runtime symlinks before adoption')
                    if path.is_file():
                        safe_path(self.app, name)
                        inventory[name] = digest(path)
        for name in RUNTIME_FILES:
            path = safe_path(self.app, name)
            inventory[name] = digest(path)
        atomic_json(self.manifest, {'sha': None, 'files': inventory})
        print('Existing code inventory adopted; application files were not changed.')

    def verify_local(self, manifest, incoming):
        for name, expected in manifest['files'].items():
            path = safe_path(self.app, name)
            if not path.is_file() or digest(path) != expected:
                raise ValueError(f'Local managed file changed: {name}')
        for name in incoming:
            path = safe_path(self.app, name)
            if name not in manifest['files'] and path.exists():
                raise ValueError(f'Unmanaged file collision: {name}')

    def http(self, maintenance=False):
        request = urllib.request.Request(self.cfg['health_url'], headers={'Cache-Control': 'no-cache'})
        # Do not accept redirects as proof of this application's maintenance gate.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        try:
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as response:
                if maintenance:
                    raise ValueError('Maintenance guard did not return HTTP 503')
                if response.status != 200:
                    raise ValueError('Expected HTTP 200')
        except urllib.error.HTTPError as error:
            if maintenance and error.code == 503 and error.headers.get('X-Dana-Maintenance') == '1':
                return
            raise

    def restart(self):
        directory = self.app / 'tmp'
        if directory.is_symlink():
            raise ValueError('Passenger tmp must not be a symlink')
        directory.mkdir(exist_ok=True)
        restart = directory / 'restart.txt'
        if restart.is_symlink():
            raise ValueError('Passenger restart file must not be a symlink')
        restart.touch()

    def backup(self, directory, manifest):
        directory.mkdir()
        atomic_json(directory / 'manifest.json', manifest)
        for name in manifest['files']:
            source = safe_path(self.app, name)
            target = directory / 'code' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        # Capture exact virtualenv contents before pip mutates it, including symlinks.
        shutil.copytree(self.venv, directory / 'venv', symlinks=True)
        self.database('backup', directory)
        # Recovery copies only; never restore media or host settings automatically.
        with tarfile.open(directory / 'host-data.tar.gz', 'w:gz') as archive:
            for name in ('media', '.env', '.htaccess', 'passenger_wsgi.py', 'local_settings.py'):
                path = self.app / name
                if path.exists():
                    archive.add(path, arcname=name, recursive=True)
        if self.config_path.is_file():
            with tarfile.open(directory / 'private-production.tar.gz', 'w:gz') as archive:
                # Never recurse through an arbitrary --config parent (it might
                # contain state/backups and recursively archive the backup itself).
                sources = {
                    'config.json': self.config_path,
                    'production.env.json': Path(self.cfg['environment_file']),
                    'production_settings.py': self.config_path.parent / 'production_settings.py',
                }
                for key in ('secret_file', 'github_token_file'):
                    if self.cfg.get(key):
                        sources[key] = Path(self.cfg[key])
                for label, path in sources.items():
                    if path.is_file():
                        archive.add(path, arcname=label, recursive=False)
        (directory / 'complete').touch()

    def install_code(self, files, old):
        # Both plans are checked before the first write or delete.
        for name in set(files) | set(old['files']):
            path = safe_path(self.app, name)
            if path.exists() and not path.is_file():
                raise ValueError('File/directory collision')
        for name in set(old['files']) - set(files):
            safe_path(self.app, name).unlink(missing_ok=True)
        for name, content in files.items():
            target = safe_path(self.app, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + '.deploy-tmp')
            if temporary.exists() or temporary.is_symlink():
                raise ValueError('Unexpected temporary file collision')
            temporary.write_bytes(content)
            temporary.replace(target)
        # Timestamp based .pyc validation can otherwise reuse stale code after rollback.
        for directory in RUNTIME_DIRS:
            for cache in (self.app / directory).rglob('__pycache__'):
                if cache.is_symlink():
                    raise ValueError('Unexpected bytecode cache symlink')
                shutil.rmtree(cache)

    def deploy(self, job):
        self.verify_ci(job)
        self.verify_python()
        # Git Version Control supplies a private source checkout, never the live app.
        self.git('fetch', '--no-tags', 'origin', 'main')
        latest = self.git('rev-parse', 'FETCH_HEAD').decode().strip()
        if latest != job['sha']:
            return 'superseded'
        files = self.files_at(job['sha'])
        old = json.loads(self.manifest.read_text())
        if old['sha'] == job['sha']:
            return 'success'
        self.verify_local(old, files)
        self.validate_candidate(files)
        self.database('inspect', self.state)
        self.http()
        self.maintenance.touch()
        self.restart()
        self.http(maintenance=True)  # Fail closed before code/DB/dependencies change.
        time.sleep(max(30, int(self.cfg.get('drain_seconds', 30))))
        backup = self.state / 'backups' / job['sha']
        self.backup(backup, old)
        atomic_json(backup / 'incoming.json', {'files': list(files)})
        self.install_code(files, old)
        self.run([self.python, '-m', 'pip', 'install', '-r', 'requirements.txt'])
        self.run([self.python, 'manage.py', 'check', '--deploy'])
        (backup / 'migration-started').touch()
        self.run([self.python, 'manage.py', 'migrate', '--noinput'])
        self.run([self.python, 'manage.py', 'collectstatic', '--noinput'])
        atomic_json(self.manifest, {'sha': job['sha'], 'files': {
            name: hashlib.sha256(data).hexdigest() for name, data in files.items()}})
        self.restart()
        self.maintenance.unlink()
        for attempt in range(6):
            try:
                self.http()
                return 'success'
            except Exception:
                if attempt == 5:
                    self.maintenance.touch()
                    raise
                time.sleep(5)

    def rollback(self, sha, restore_db=False, confirmation=None):
        if self.cfg.get('DEPLOY_ENABLED', False) is not False:
            raise ValueError('Disable host deployment before rollback')
        if not re.fullmatch('[0-9a-f]{40}', sha):
            raise ValueError('Invalid backup ID')
        if restore_db and confirmation != sha:
            raise ValueError('Database restore requires --confirm-db-restore matching the backup SHA')
        backup = self.state / 'backups' / sha
        if not (backup / 'complete').is_file():
            raise ValueError('Backup incomplete; inspect logs and recover manually')
        if (backup / 'migration-started').exists() and not restore_db:
            raise ValueError('Migration started: inspect schema; explicit --restore-db required')
        if restore_db:
            self.database('validate-restore', backup)
        self.maintenance.touch()
        self.restart()
        self.http(maintenance=True)
        time.sleep(max(30, int(self.cfg.get('drain_seconds', 30))))
        old = json.loads((backup / 'manifest.json').read_text())
        names = json.loads((backup / 'incoming.json').read_text())['files']
        files = {name: (backup / 'code' / name).read_bytes() for name in old['files']}
        self.install_code(files, {'files': {name: '' for name in names} | old['files']})
        # Restore venv files in place: worker must run with system Python, not this venv.
        for entry in self.venv.iterdir():
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        shutil.copytree(backup / 'venv', self.venv, dirs_exist_ok=True, symlinks=True)
        if restore_db:
            self.database('restore', backup)
        self.run([self.python, 'manage.py', 'check'])
        self.run([self.python, 'manage.py', 'collectstatic', '--noinput'])
        atomic_json(self.manifest, old)
        record = self.state / 'queue' / f'{sha}.json'
        if record.is_file():
            value = json.loads(record.read_text())
            value['status'] = 'rolled_back'
            atomic_json(record, value)
        self.restart()
        # Deliberately keep maintenance enabled until the operator explicitly resumes.
        print('Rollback restored. Maintenance remains ON. Inspect then run resume.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('command', choices=['run', 'adopt', 'rollback', 'resume', 'check', 'check-db', 'diagnose-db', 'preflight', 'diagnose-preflight'])
    parser.add_argument('sha', nargs='?')
    parser.add_argument('--restore-db', action='store_true')
    parser.add_argument('--confirm-db-restore')
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == 'diagnose-db':
        raise SystemExit(diagnose_database(args.config))
    if args.command == 'diagnose-preflight':
        spec = importlib.util.spec_from_file_location('dana_preflight_bootstrap', Path(__file__).with_name('database.py'))
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                cfg = json.loads(args.config.read_text())
                worker = Worker(cfg)
                worker.config_path = args.config.resolve()
                result = worker.diagnose_preflight(args.sha)
        except Exception as error:
            result = {'diagnostic': 'diagnose-preflight-v1', 'read_only': True, 'success': False,
                      'steps': [{'stage': 'preflight_bootstrap', 'status': 'failed', **helper.safe_exception(error)}]}
        print(json.dumps(result, indent=2))
        raise SystemExit(0 if result['success'] else 1)
    cfg = json.loads(args.config.read_text())
    worker = Worker(cfg)
    worker.config_path = args.config.resolve()
    if Path(sys.executable).absolute().is_relative_to(worker.venv.absolute()):
        raise ValueError('Run worker with base Python outside the application virtualenv')
    worker.state.mkdir(parents=True, exist_ok=True)
    for directory in ('queue', 'logs', 'backups'):
        (worker.state / directory).mkdir(exist_ok=True)
    # fcntl is intentionally imported here: cPanel Linux only, helpers test on Windows.
    import fcntl
    with (worker.state / 'worker.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if args.command == 'run':
                return
            raise SystemExit('Another worker/operator command holds the deployment lock')
        if args.command == 'check-db':
            worker.database('inspect', worker.state)
            return
        if args.command == 'preflight':
            worker.preflight(args.sha)
            return
        if args.command == 'check':
            worker.git('--version')
            worker.verify_python()
            worker.http()
            print('Paths, Git, Python and HTTP checked; no deployment performed.')
            return
        if args.command == 'adopt':
            worker.adopt()
            return
        if args.command != 'run':
            with (worker.state / 'logs' / f'operator-{time.time_ns()}.log').open('a') as log:
                with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                    if args.command == 'rollback':
                        worker.rollback(args.sha or '', args.restore_db, args.confirm_db_restore)
                    elif args.command == 'resume':
                        worker.verify_local(json.loads(worker.manifest.read_text()), {})
                        worker.run([worker.python, 'manage.py', 'check'])
                        worker.maintenance.unlink(missing_ok=True)
                        worker.restart()
                        try:
                            worker.http()
                        except Exception:
                            worker.maintenance.touch()
                            raise
            return
        if cfg.get('DEPLOY_ENABLED') is not True:
            return
        # Never resume a crashed running job or proceed over an unresolved maintenance.
        jobs = sorted((worker.state / 'queue').glob('*.json'), key=lambda p: p.stat().st_mtime)
        if worker.maintenance.exists() or any(json.loads(p.read_text())['status'] == 'running' for p in jobs):
            return
        for path in jobs:
            job = json.loads(path.read_text())
            if job['status'] != 'queued':
                continue
            job['status'] = 'running'
            atomic_json(path, job)
            with (worker.state / 'logs' / f"{job['sha']}.log").open('a') as log:
                with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                    try:
                        print('Deployment start UTC:', time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), flush=True)
                        job['status'] = worker.deploy(job)
                    except Exception:
                        traceback.print_exc()
                        job['status'] = 'failed'
            job['finished_at'] = int(time.time())
            atomic_json(path, job)
            break


if __name__ == '__main__':
    main()
