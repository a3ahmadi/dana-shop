"""Runs with the application's Python/settings. Never prints credentials or SQL."""
import contextlib
import hashlib
import io
import importlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile

SAFE_STRICT_SQL = "SET SESSION sql_mode = CONCAT_WS(',', @@SESSION.sql_mode, 'STRICT_TRANS_TABLES')"


def safe_session_init(db):
    value = db.get('OPTIONS', {}).get('init_command')
    return not value or value.strip().rstrip(';') == SAFE_STRICT_SQL


def require_strict_mode(connection):
    with connection.cursor() as cursor:
        cursor.execute('SELECT @@SESSION.sql_mode')
        modes = set(cursor.fetchone()[0].upper().split(','))
    if not modes.intersection({'STRICT_TRANS_TABLES', 'STRICT_ALL_TABLES'}):
        raise DiagnosticFailure('mysql_strict_mode_missing')


class DiagnosticFailure(Exception):
    def __init__(self, code, mysql_errno=None):
        self.code = code
        self.mysql_errno = mysql_errno


def safe_exception(error):
    """Never serialize str/repr/args/traceback/source lines from an exception."""
    result = {'exception': type(error).__name__[:80]}
    if isinstance(error, DiagnosticFailure):
        result['reason'] = error.code
        if type(error.mysql_errno) is int:
            result['mysql_errno'] = error.mysql_errno
    current, visited = error, set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        args = getattr(current, 'args', ())
        if args and type(args[0]) is int and 1000 <= args[0] <= 9999:
            result['mysql_errno'] = args[0]
            break
        current = current.__cause__ or current.__context__
    if isinstance(error, OSError) and type(error.errno) is int:
        result['os_errno'] = error.errno
    if isinstance(error, SyntaxError) and type(error.lineno) is int:
        result['line'] = error.lineno
    if isinstance(error, subprocess.TimeoutExpired):
        result['reason'] = 'subprocess_timeout'
    if isinstance(error, subprocess.CalledProcessError):
        result['exit_code'] = error.returncode
    if isinstance(error, ModuleNotFoundError):
        # Arbitrary module names can themselves contain secrets.
        result['reason'] = {'django': 'django_missing', 'MySQLdb': 'mysql_driver_missing',
                            'pymysql': 'mysql_driver_missing',
                            'production_settings': 'production_settings_missing'}.get(error.name, 'module_missing')
    elif type(error).__name__ == 'ImproperlyConfigured':
        # Match known framework/project errors internally; emit only fixed labels.
        message = str(error)
        for marker, reason in (
            ('Set DJANGO_SECRET_KEY', 'django_secret_key_missing'),
            ('Production requires a strong DJANGO_SECRET_KEY', 'django_secret_key_invalid'),
            ('Error loading MySQLdb module', 'mysql_driver_missing'),
            ('DJANGO_SETTINGS_MODULE', 'settings_module_unset_or_invalid'),
        ):
            if marker in message:
                result['reason'] = reason
                break
    return result


class DiagnosticReport:
    def __init__(self):
        self.steps = []

    def step(self, name, operation, *, requires=True):
        if not requires:
            self.steps.append({'stage': name, 'status': 'skipped', 'reason': 'dependency_failed'})
            return False
        try:
            # Settings, drivers and plugins may print secrets even before raising.
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                details = operation() or {}
            self.steps.append({'stage': name, 'status': 'ok', **details})
            return True
        except Exception as error:
            self.steps.append({'stage': name, 'status': 'failed', **safe_exception(error)})
            return False

    def output(self):
        return {'diagnostic': 'diagnose-db-v1', 'read_only': True,
                'success': all(s['status'] == 'ok' for s in self.steps), 'steps': self.steps}


def require(condition, reason):
    if not condition:
        raise DiagnosticFailure(reason)


def check_file(path, *, private=False, executable=False):
    path = Path(path)
    require(path.is_absolute() and path.is_file(), 'file_missing_or_not_absolute')
    require(os.access(path, os.R_OK), 'file_not_readable')
    if executable:
        require(os.access(path, os.X_OK), 'file_not_executable')
    if private and os.name == 'posix':
        require(not path.stat().st_mode & 0o077, 'private_file_requires_0600')
    return {}


def diagnostic_tool_versions(cfg):
    try:
        dump, client = tools(cfg)
    except ValueError:
        raise DiagnosticFailure('mysql_tools_missing_or_not_executable') from None
    details = {}
    clean_env = {k: v for k, v in os.environ.items() if k not in ('MYSQL_PWD', 'MYSQL_HOME')}
    clean_env['MYSQL_TEST_LOGIN_FILE'] = os.devnull
    for role, executable in (('dump', dump), ('client', client)):
        result = subprocess.run([executable, '--no-defaults', '--version'],
                                capture_output=True, timeout=20, check=True, env=clean_env)
        text = result.stdout.decode('utf-8', 'replace')
        family = 'mariadb' if 'mariadb' in text.lower() else 'mysql'
        # Only numeric version information is allowed into the report.
        version = re.search(r'(?:Distrib\s+|Ver\s+)(\d+\.\d+(?:\.\d+)?)', text, re.I)
        details[role + '_family'] = family
        details[role + '_version'] = version.group(1) if version else 'unknown'
        help_result = subprocess.run([executable, '--no-defaults', '--help'],
                                     capture_output=True, timeout=20, check=True, env=clean_env)
        required = (b'--single-transaction', b'--quick', b'--hex-blob', b'--triggers', b'--no-tablespaces') if role == 'dump' else (b'--binary-mode',)
        require(all(flag in help_result.stdout for flag in required), 'required_client_option_missing')
    require(details['dump_family'] == details['client_family'], 'dump_client_family_mismatch')
    return details


def diagnostic_client_connection(db, cfg):
    _, client = tools(cfg)
    clean_env = {k: v for k, v in os.environ.items() if k not in ('MYSQL_PWD', 'MYSQL_HOME')}
    clean_env['MYSQL_TEST_LOGIN_FILE'] = os.devnull
    require(bool(re.fullmatch(r'[A-Za-z0-9_]+', str(db['NAME']))), 'unsupported_database_name')
    with credentials(db, cfg['state_dir']) as filename:
        result = subprocess.run([client, '--defaults-file=' + filename, '--batch', '--skip-column-names',
                                 '--execute=SELECT 1', str(db['NAME'])], capture_output=True,
                                timeout=30, env=clean_env)
    if result.returncode:
        match = re.search(rb'\bERROR (\d{4})\b', result.stderr)
        raise DiagnosticFailure('mysql_client_select_failed', int(match.group(1)) if match else None)
    require(result.stdout.strip() == b'1', 'mysql_client_select_unexpected_result')


def diagnose_child(cfg):
    """Independent stages, no django.setup(): no AppConfig.ready() side effects."""
    report = DiagnosticReport()
    state = {}

    def virtualenv():
        require(Path(sys.prefix).resolve() == Path(cfg['venv_dir']).resolve(), 'virtualenv_prefix_mismatch')
        require(sys.prefix != sys.base_prefix, 'base_python_instead_of_virtualenv')
        require(sys.version_info[:2] == (3, 11), 'python_version_mismatch')
        return {'prefix_matches': True, 'manual_activation_required': False}

    def framework():
        state['django'] = importlib.import_module('django')

    def settings_load():
        module = os.environ.get('DJANGO_SETTINGS_MODULE')
        require(bool(module), 'settings_module_unset')
        spec = importlib.util.find_spec(module)
        require(spec is not None and spec.origin is not None, 'settings_module_not_found')
        path = Path(spec.origin)
        check_file(path, private=Path(cfg['app_dir']).resolve() not in path.resolve().parents)
        from django.conf import settings
        state['db'] = settings.DATABASES['default']

    def engine():
        value = state['db']['ENGINE']
        require(value in ('django.db.backends.mysql', 'django.db.backends.sqlite3'), 'unsupported_engine')
        require(value == cfg.get('expected_database_engine'), 'engine_mismatch')
        return {'engine': value, 'engine_matches': True, 'django_setup_executed': False}

    def connection():
        from django.db import connections
        state['connection'] = connections['default']
        # No writes from OPTIONS.init_command during this diagnostic.
        require(safe_session_init(state['db']), 'init_command_requires_manual_review')
        with state['connection'].cursor() as cursor:
            cursor.execute('SELECT 1')
            require(cursor.fetchone()[0] == 1, 'select_one_unexpected_result')

    def metadata():
        with state['connection'].cursor() as cursor:
            cursor.execute('SELECT TABLE_NAME, ENGINE, TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()')
            state['tables'] = cursor.fetchall()
            for table, field in (('ROUTINES', 'ROUTINE_SCHEMA'), ('EVENTS', 'EVENT_SCHEMA')):
                cursor.execute(f'SELECT COUNT(*) FROM information_schema.{table} WHERE {field} = DATABASE()')
                require(cursor.fetchone()[0] == 0, 'routines_or_events_not_supported')

    def policy():
        require(all(kind != 'BASE TABLE' or (engine or '').upper() == 'INNODB'
                    for _, engine, kind in state['tables']), 'non_innodb_tables')

    def inspect_final():
        operate('inspect', cfg['state_dir'], cfg, state['db'], state.get('connection'))

    venv_ok = report.step('virtualenv', virtualenv)
    django_ok = report.step('django_import', framework, requires=venv_ok)
    settings_ok = report.step('production_settings', settings_load, requires=django_ok)
    engine_ok = report.step('database_engine', engine, requires=settings_ok)
    mysql = engine_ok and state['db']['ENGINE'] == 'django.db.backends.mysql'
    # SQLite check uses a read-only URI and never creates a missing database.
    if engine_ok and not mysql:
        def sqlite_connection():
            path = Path(state['db']['NAME']).resolve()
            with contextlib.closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
                require(db.execute('SELECT 1').fetchone()[0] == 1, 'select_one_unexpected_result')
        connection_ok = report.step('select_one', sqlite_connection)
        report.step('inspect', inspect_final, requires=connection_ok)
    else:
        connection_ok = report.step('select_one', connection, requires=mysql)
        report.step('mysql_strict_mode', lambda: require_strict_mode(state['connection']), requires=connection_ok)
        metadata_ok = report.step('table_metadata', metadata, requires=connection_ok)
        policy_ok = report.step('backup_policy', policy, requires=metadata_ok)
        tools_ok = report.step('mysql_tools', lambda: diagnostic_tool_versions(cfg))
        report.step('mysql_client_select_one', lambda: diagnostic_client_connection(state['db'], cfg),
                    requires=connection_ok and tools_ok)
        report.step('inspect', inspect_final, requires=policy_ok and tools_ok)
    if state.get('connection') is not None:
        with contextlib.suppress(Exception):
            state['connection'].close()
    return report.output()


def identity(db):
    keys = ('ENGINE', 'NAME', 'HOST', 'PORT')
    return hashlib.sha256(json.dumps({k: str(db.get(k, '')) for k in keys}, sort_keys=True).encode()).hexdigest()


def file_checksum(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


SIGNATURE_SETTINGS = (
    'DATABASES', 'SECRET_KEY', 'SECRET_KEY_FALLBACKS', 'DEBUG', 'CACHES', 'MEDIA_ROOT', 'STATIC_ROOT',
    'STORAGES', 'AUTH_USER_MODEL', 'ALLOWED_HOSTS', 'CSRF_TRUSTED_ORIGINS',
    'ZARINPAL_MERCHANT_ID', 'ZARINPAL_CALLBACK_URL', 'ZARINPAL_SANDBOX',
    'MELIPAYAMAK_USERNAME', 'MELIPAYAMAK_PASSWORD', 'MELIPAYAMAK_BODY_ID',
    'MOBILE_API_KEY_HASHES', 'REST_FRAMEWORK', 'SIMPLE_JWT',
    'AUTHENTICATION_BACKENDS', 'TIME_ZONE', 'LANGUAGE_CODE', 'MEDIA_URL',
    'STATIC_URL', 'LOGIN_URL',
)
SIGNATURE_PREFIXES = ('EMAIL_', 'SECURE_', 'SESSION_', 'CSRF_', 'CORS_', 'OTP_')
SETTING_NAME_PATTERN = r'[A-Z][A-Z0-9_]{0,127}'
FILESYSTEM_STORAGE_BACKENDS = {
    'django.core.files.storage.FileSystemStorage',
    'django.contrib.staticfiles.storage.StaticFilesStorage',
    'django.contrib.staticfiles.storage.ManifestStaticFilesStorage',
}


def normalize_filesystem_path(value, source_root, app_root):
    """Lexical deployment-root relocation; never resolve data paths/symlinks.

    Path removes redundant '.' and separators but deliberately retains '..':
    collapsing '..' could change meaning when a parent component is a symlink.
    Relative paths retain their relative meaning; URLs are never rewritten.
    """
    if value is None or value == '':
        return value
    if not isinstance(value, (str, os.PathLike)):
        # Preserve non-path types; coercing False/1 into strings would hide a
        # configuration change. Still surface a broken custom __str__ safely.
        str(value)
        return value
    text = os.fspath(value)
    if not isinstance(text, str):
        return value
    if '://' in text or text.startswith('file:') or text == ':memory:':
        return value
    path = Path(text)
    if path.is_absolute():
        try:
            suffix = path.relative_to(source_root)
        except ValueError:
            pass
        else:
            path = Path(app_root) / suffix
    return str(path)


def normalize_runtime_paths(values, source_root, app_root):
    """Only known filesystem fields. Never rewrite passwords, URLs or prefixes."""
    for name in ('MEDIA_ROOT', 'STATIC_ROOT'):
        if name in values:
            values[name] = normalize_filesystem_path(values[name], source_root, app_root)
    if 'DATABASES' in values:
        values['DATABASES'] = {alias: dict(db) for alias, db in values['DATABASES'].items()}
        for db in values['DATABASES'].values():
            if db.get('ENGINE') == 'django.db.backends.sqlite3':
                db['NAME'] = normalize_filesystem_path(db['NAME'], source_root, app_root)
    if isinstance(values.get('STORAGES'), dict):
        storages = dict(values['STORAGES'])
        for alias, storage in storages.items():
            if isinstance(storage, dict) and storage.get('BACKEND') in FILESYSTEM_STORAGE_BACKENDS:
                options = storage.get('OPTIONS', {})
                if isinstance(options, dict) and 'location' in options:
                    storages[alias] = {**storage, 'OPTIONS': {**options, 'location':
                        normalize_filesystem_path(options['location'], source_root, app_root)}}
        values['STORAGES'] = storages
    if isinstance(values.get('CACHES'), dict):
        caches = dict(values['CACHES'])
        for alias, cache in caches.items():
            if (isinstance(cache, dict) and cache.get('BACKEND') == 'django.core.cache.backends.filebased.FileBasedCache'
                    and 'LOCATION' in cache):
                caches[alias] = {**cache, 'LOCATION':
                    normalize_filesystem_path(cache['LOCATION'], source_root, app_root)}
        values['CACHES'] = caches


def runtime_signature(cfg, directory):
    """One shared implementation for the guard and diagnostics, no setup/DB I/O.

    The returned digest is private subprocess IPC, not user-facing diagnostic data.
    No storage/cache instances, Redis connections or model registry are initialized.
    """
    report, state, values, serialized = DiagnosticReport(), {}, {}, {}

    def paths():
        root = Path(directory).resolve()
        require(root.is_dir(), 'source_root_unavailable')
        sys.path.insert(0, str(root))
        state['root'] = root
        if cfg.get('venv_dir'):
            require(Path(sys.prefix).resolve() == Path(cfg['venv_dir']).resolve(), 'virtualenv_prefix_mismatch')
        return {'source_root_first': True}

    def framework():
        importlib.import_module('django')

    def location():
        module = os.environ.get('DJANGO_SETTINGS_MODULE')
        require(bool(module), 'settings_module_unset')
        spec = importlib.util.find_spec(module)
        require(spec is not None and spec.origin is not None, 'production_settings_missing')
        if cfg.get('expected_database_engine') == 'django.db.backends.mysql':
            origin = Path(spec.origin).resolve()
            require(not any(Path(root).resolve() in origin.parents for root in (cfg['app_dir'], directory)),
                    'mysql_production_settings_must_be_external')
            check_file(origin, private=True)

    def settings_load():
        from django.conf import settings
        # Force the lazy settings only here, after the source path and spec check.
        settings.DATABASES
        state['settings'] = settings

    def backend():
        from django.db import connections
        connections['default']  # import/construct only, no ensure_connection/cursor

    path_ok = report.step('signature_import_path', paths)
    django_ok = report.step('signature_django_import', framework, requires=path_ok)
    location_ok = report.step('signature_settings_location', location, requires=django_ok)
    loaded = report.step('signature_settings_load', settings_load, requires=location_ok)
    report.step('signature_backend_import', backend, requires=loaded)
    names = set(SIGNATURE_SETTINGS)

    def discover():
        state['dynamic_names'] = {name for name in dir(state['settings']) if name.startswith(SIGNATURE_PREFIXES)}
        names.update(state['dynamic_names'])
        require(all(re.fullmatch(SETTING_NAME_PATTERN, name) for name in names), 'setting_name_not_reportable')

    discovered = report.step('signature_setting_names', discover, requires=loaded)
    if discovered:
        from django.conf import global_settings
        known_names = set(dir(global_settings)) | set(SIGNATURE_SETTINGS)
        for name in sorted(names):
            # Unknown custom names may themselves contain secrets: do not echo them.
            label = name if name in known_names else 'custom_setting'
            def read(name=name):
                missing = object()
                value = (getattr(state['settings'], name) if name in state['dynamic_names']
                         else getattr(state['settings'], name, missing))
                # Missing is distinct from an explicitly configured None.
                if value is not missing:
                    values[name] = value
            report.step('setting.' + label, read)

    def debug_policy():
        require(values['DEBUG'] is False, 'production_debug_must_be_false')

    report.step('signature_production_debug', debug_policy, requires='DEBUG' in values)

    def normalize_path(name):
        values[name] = normalize_filesystem_path(values[name], state['root'], cfg['app_dir'])

    for name in ('MEDIA_ROOT', 'STATIC_ROOT'):
        report.step('normalize.' + name, lambda name=name: normalize_path(name), requires=name in values)

    def normalize_sqlite():
        subset = {'DATABASES': values['DATABASES']}
        normalize_runtime_paths(subset, state['root'], cfg['app_dir'])
        values.update(subset)

    report.step('normalize.DATABASES', normalize_sqlite, requires='DATABASES' in values)
    for name in ('STORAGES', 'CACHES'):
        def normalize_nested(name=name):
            subset = {name: values[name]}
            normalize_runtime_paths(subset, state['root'], cfg['app_dir'])
            values.update(subset)
        report.step('normalize.' + name, normalize_nested, requires=name in values)
    # Identify serialization failures by known setting name, never the value/repr.
    if discovered:
        for name in sorted(values):
            label = name if name in known_names else 'custom_setting'
            def serialize(name=name):
                serialized[name] = json.dumps(values[name], sort_keys=True, default=str)
            report.step('serialize.' + label, serialize)
    digest_value = None
    def fingerprint():
        nonlocal digest_value
        # Serialize each value once; the guard and per-setting metadata must be
        # based on exactly the same representation, including custom __str__.
        raw = ('{' + ', '.join(json.dumps(name) + ': ' + serialized[name]
                              for name in sorted(serialized)) + '}').encode()
        digest_value = hashlib.sha256(raw).hexdigest()

    report.step('signature_fingerprint', fingerprint,
                requires=all(s['status'] == 'ok' for s in report.steps))
    result = report.output()
    result['diagnostic'] = 'diagnose-preflight-v1'
    result['_signature'] = digest_value
    # Private child IPC only. Worker never includes this map in a public report.
    result['_setting_signatures'] = ({name: hashlib.sha256(value.encode()).hexdigest()
                                     for name, value in serialized.items()} if result['success'] else {})
    return result


def option(value):
    value = str(value)
    if '\x00' in value:
        raise ValueError('Invalid database option')
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '\\r') + '"'


@contextlib.contextmanager
def credentials(db, directory):
    # Password is in a short-lived 0600 file, never argv, MYSQL_PWD or command logs.
    fd, filename = tempfile.mkstemp(prefix='.mysql-', suffix='.cnf', dir=directory)
    try:
        os.chmod(filename, 0o600)
        values = {'user': db.get('USER', ''), 'password': db.get('PASSWORD', '')}
        host = str(db.get('HOST') or 'localhost')
        values['socket' if host.startswith('/') else 'host'] = host
        if db.get('PORT'):
            values['port'] = db['PORT']
        options = db.get('OPTIONS', {})
        allowed = {'ssl', 'unix_socket', 'charset', 'init_command', 'isolation_level',
                   'connect_timeout', 'use_unicode', 'client_flag'}
        if set(options) - allowed:
            raise ValueError('Unsupported MySQL connection options; review client mapping before deployment')
        if options.get('read_default_file') or options.get('read_default_group'):
            raise ValueError('Move database credentials from client defaults into private Django settings')
        for key, value in options.get('ssl', {}).items():
            if key not in ('ca', 'cert', 'key', 'capath', 'cipher'):
                raise ValueError('Unsupported MySQL TLS option; configure explicitly before deployment')
            values['ssl-' + key] = value
        if options.get('unix_socket'):
            values['socket'] = options['unix_socket']
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            fd = None
            stream.write('[client]\n' + ''.join(k + '=' + option(v) + '\n' for k, v in values.items()))
        yield filename
    finally:
        if fd is not None:
            os.close(fd)
        Path(filename).unlink(missing_ok=True)


def tools(cfg):
    dump = cfg.get('mysql_dump') or shutil.which('mariadb-dump') or shutil.which('mysqldump')
    client = cfg.get('mysql_client') or shutil.which('mariadb') or shutil.which('mysql')
    if not dump or not client or not os.access(dump, os.X_OK) or not os.access(client, os.X_OK):
        raise ValueError('MySQL/MariaDB dump and client executables are required')
    return dump, client


def execute(argv, *, output=None, source=None):
    env = {k: v for k, v in os.environ.items() if k not in ('MYSQL_PWD', 'MYSQL_HOME')}
    env['MYSQL_TEST_LOGIN_FILE'] = os.devnull
    result = subprocess.run(argv, stdin=source, stdout=output or subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env, timeout=600)
    if result.returncode:
        # Client stderr can include credentials, SQL data or server configuration.
        raise RuntimeError('Database client failed; raw output suppressed for confidentiality')


def inspect_mysql(connection):
    require_strict_mode(connection)
    with connection.cursor() as cursor:
        cursor.execute('SELECT 1')
        cursor.execute('SELECT TABLE_NAME, ENGINE, TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()')
        rows = cursor.fetchall()
        if any(kind == 'BASE TABLE' and (engine or '').upper() != 'INNODB' for _, engine, kind in rows):
            raise ValueError('Non-InnoDB tables require a different consistent backup strategy')
        for table in ('ROUTINES', 'EVENTS'):
            schema = 'ROUTINE_SCHEMA' if table == 'ROUTINES' else 'EVENT_SCHEMA'
            cursor.execute(f'SELECT COUNT(*) FROM information_schema.{table} WHERE {schema} = DATABASE()')
            if cursor.fetchone()[0]:
                raise ValueError('Stored routines/events need a separately reviewed backup strategy')
        if any(name == 'orders_order' for name, _, _ in rows):
            cursor.execute("SELECT user_id FROM orders_order WHERE status='pending' GROUP BY user_id HAVING COUNT(*) > 1 LIMIT 1")
            if cursor.fetchone() is not None:
                raise DiagnosticFailure('duplicate_pending_orders_require_manual_review')
    return rows


def mysql_backup(db, cfg, target, connection):
    inspect_mysql(connection)
    dump, client = tools(cfg)
    if not re.fullmatch(r'[A-Za-z0-9_]+', str(db['NAME'])):
        raise ValueError('Unsupported MySQL database name')
    with credentials(db, target.parent) as filename:
        args = [dump, '--defaults-file=' + filename, '--single-transaction', '--quick',
                '--skip-lock-tables', '--skip-add-locks', '--hex-blob', '--triggers', '--no-tablespaces']
        # MySQL's GTID flag is not accepted by all MariaDB versions.
        version = subprocess.run([dump, '--version'], capture_output=True, check=True).stdout.lower()
        if b'mariadb' not in version:
            args += ['--set-gtid-purged=OFF']
        temporary = target.with_suffix('.partial')
        try:
            with temporary.open('wb') as stream:
                execute(args + [str(db['NAME'])], output=stream)
            if not temporary.stat().st_size:
                raise ValueError('Empty database dump')
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def operate(action, directory, cfg, db, connection=None):
    directory = Path(directory)
    engine = db['ENGINE']
    if engine not in ('django.db.backends.mysql', 'django.db.backends.sqlite3'):
        raise ValueError('Unsupported production database backend')
    if cfg.get('expected_database_engine') != engine:
        raise ValueError('Production backend differs from explicit deployment configuration')
    metadata = {'engine': engine, 'identity': identity(db)}
    if action == 'inspect':
        if engine.endswith('mysql'):
            inspect_mysql(connection)
            tools(cfg)
        else:
            if not Path(db['NAME']).is_file():
                raise ValueError('Existing SQLite file required')
        print(json.dumps({'engine': engine, 'settings_module': os.environ.get('DJANGO_SETTINGS_MODULE'),
                          'environment_loaded': True, 'read_only_check': True}))
        return
    if action == 'backup':
        if engine.endswith('mysql'):
            mysql_backup(db, cfg, directory / 'database.sql', connection)
        else:
            path = Path(db['NAME']).resolve()
            if not path.is_file() or Path(db['NAME']).is_symlink():
                raise ValueError('Existing non-symlink SQLite file required')
            with contextlib.closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as source:
                with contextlib.closing(sqlite3.connect(directory / 'db.sqlite3')) as target:
                    source.backup(target)
        (directory / 'database.json').write_text(json.dumps(metadata))
        artifact = directory / ('database.sql' if engine.endswith('mysql') else 'db.sqlite3')
        metadata['sha256'] = file_checksum(artifact)
        (directory / 'database.json').write_text(json.dumps(metadata))
        return
    saved = json.loads((directory / 'database.json').read_text())
    if any(saved.get(k) != v for k, v in metadata.items()):
        raise ValueError('Restore target differs from the backed-up database')
    artifact = directory / ('database.sql' if engine.endswith('mysql') else 'db.sqlite3')
    if file_checksum(artifact) != saved.get('sha256'):
        raise ValueError('Database backup checksum mismatch')
    if action == 'validate-restore':
        return
    rescue = directory / ('pre-restore-' + str(__import__('time').time_ns()))
    rescue.mkdir()
    operate('backup', rescue, cfg, db, connection)
    if engine.endswith('mysql'):
        rows = inspect_mysql(connection)
        _, client = tools(cfg)
        # Remove objects introduced after the snapshot, too. This is intentionally
        # destructive and is reachable only through worker's explicit SHA confirmation.
        with credentials(db, directory) as filename, tempfile.TemporaryFile() as sql:
            sql.write(b'SET FOREIGN_KEY_CHECKS=0;\n')
            for name, _, kind in sorted(rows, key=lambda row: row[2] != 'VIEW'):
                quoted = '`' + name.replace('`', '``') + '`'
                sql.write(f"DROP {'VIEW' if kind == 'VIEW' else 'TABLE'} IF EXISTS {quoted};\n".encode())
            sql.write(b'SET FOREIGN_KEY_CHECKS=1;\n')
            with (directory / 'database.sql').open('rb') as dump:
                shutil.copyfileobj(dump, sql)
            sql.seek(0)
            execute([client, '--defaults-file=' + filename, '--binary-mode', str(db['NAME'])], source=sql)
    else:
        with contextlib.closing(sqlite3.connect(db['NAME'])) as live:
            with contextlib.closing(sqlite3.connect(directory / 'db.sqlite3')) as source:
                source.backup(live)


def main():
    os.umask(0o077)
    action, directory, config_path = sys.argv[1:]
    if action == 'runtime-signature':
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                cfg = json.loads(Path(config_path).read_text())
                result = runtime_signature(cfg, directory)
            except Exception as error:
                result = {'diagnostic': 'diagnose-preflight-v1', 'read_only': True,
                          'success': False, '_signature': None,
                          'steps': [{'stage': 'signature_bootstrap', 'status': 'failed', **safe_exception(error)}]}
        # Private IPC; worker strips the digest and never forwards raw output.
        print(json.dumps(result))
        raise SystemExit(0 if result['success'] else 1)
    if action == 'diagnose':
        report = DiagnosticReport()
        def diagnostic():
            cfg = json.loads(Path(config_path).read_text())
            # Script-directory invocation does not reliably include the app in sys.path.
            sys.path.insert(0, cfg['app_dir'])
            return diagnose_child(cfg)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                result = diagnostic()
            except Exception as error:
                result = {'diagnostic': 'diagnose-db-v1', 'read_only': True, 'success': False,
                          'steps': [{'stage': 'child_bootstrap', 'status': 'failed', **safe_exception(error)}]}
        print(json.dumps(result))
        raise SystemExit(0 if result['success'] else 1)
    try:
        from django.conf import settings
        from django.db import connections
        cfg = json.loads(Path(config_path).read_text())
        sys.path.insert(0, cfg['app_dir'])
        operate(action, directory, cfg, settings.DATABASES['default'], connections['default'])
    except Exception:
        # No exception repr/traceback: Django drivers may embed credentials in errors.
        print('Database operation failed; verify private settings, privileges, tools and backend.', file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
