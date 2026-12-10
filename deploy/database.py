"""Runs with the application's Python/settings. Never prints credentials or SQL."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile


def identity(db):
    keys = ('ENGINE', 'NAME', 'HOST', 'PORT')
    return hashlib.sha256(json.dumps({k: str(db.get(k, '')) for k in keys}, sort_keys=True).encode()).hexdigest()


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
        metadata['sha256'] = hashlib.sha256(artifact.read_bytes()).hexdigest()
        (directory / 'database.json').write_text(json.dumps(metadata))
        return
    saved = json.loads((directory / 'database.json').read_text())
    if any(saved.get(k) != v for k, v in metadata.items()):
        raise ValueError('Restore target differs from the backed-up database')
    artifact = directory / ('database.sql' if engine.endswith('mysql') else 'db.sqlite3')
    if hashlib.sha256(artifact.read_bytes()).hexdigest() != saved.get('sha256'):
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
    try:
        from django.conf import settings
        from django.db import connections
        cfg = json.loads(Path(config_path).read_text())
        operate(action, directory, cfg, settings.DATABASES['default'], connections['default'])
    except Exception:
        # No exception repr/traceback: Django drivers may embed credentials in errors.
        print('Database operation failed; verify private settings, privileges, tools and backend.', file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
