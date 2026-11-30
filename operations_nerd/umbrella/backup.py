"""Consistent PostgreSQL backups and verified, isolated restore rehearsals."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from db import db as d
from umbrella import businesses
from umbrella.file_privacy import open_private, restrict_private_path


class BackupToolError(RuntimeError):
    """Safe operator-facing configuration error; contains no connection data."""


def _bundled_bin():
    try:
        import pgserver
        return Path(pgserver.__file__).parent / 'pginstall' / 'bin'
    except ImportError:
        return None


def _clean_environment():
    return {key: value for key,value in os.environ.items() if not key.startswith(('PG', 'BACKUP_S3_'))
            and not any(part in key for part in ('API_KEY','TOKEN','SECRET','PASSWORD','DATABASE_URL'))}


def _resolve_executable(tool):
    if tool.is_file():
        return tool
    for suffix in ('.exe', '.cmd', '.bat'):
        candidate = tool.parent / f'{tool.name}{suffix}'
        if candidate.is_file():
            return candidate
    return None


def _tool_major(path, name):
    executable = _resolve_executable(path)
    if executable is None:
        return None
    try:
        result = subprocess.run([str(executable), '--version'], capture_output=True,
                                text=True, timeout=5, env=_clean_environment())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    match = re.match(r'^' + re.escape(name) + r' \(PostgreSQL\) ([0-9]+)(?:\.|\s|$)', result.stdout.strip())
    return int(match.group(1)) if match else None


def _toolchain(server_major):
    """Use a same-directory pair matching the connected server's major version.

    Exact matching is a deliberate local round-trip policy. Choosing a newer
    dump client can emit SQL unsuitable for restoring to the current server.
    An explicit directory is authoritative and never silently falls back.
    """
    if type(server_major) is not int or server_major < 10:
        raise BackupToolError('Business backups require PostgreSQL 10 or newer')
    override = os.getenv('OPERATIONS_PG_BIN')
    candidates = [Path(override).expanduser()] if override else []
    if not override:
        bundled = _bundled_bin()
        if bundled is not None:
            candidates.append(bundled)
        candidates.extend(Path(folder or '.') for folder in os.get_exec_path())
    seen = set()
    for folder in candidates:
        folder = folder.resolve()
        if folder in seen:
            continue
        seen.add(folder)
        dump, restore = folder / 'pg_dump', folder / 'pg_restore'
        if _tool_major(dump, 'pg_dump') == server_major and _tool_major(restore, 'pg_restore') == server_major:
            return str(dump), str(restore)
    source = 'OPERATIONS_PG_BIN' if override else 'the bundled tools or PATH'
    raise BackupToolError(f'No matching PostgreSQL {server_major} pg_dump/pg_restore pair was found in {source}. '
                          f'Install both PostgreSQL {server_major} tools and set OPERATIONS_PG_BIN to their bin directory.')


def _environment(url):
    from psycopg.conninfo import conninfo_to_dict
    params = conninfo_to_dict(url)
    environment = _clean_environment()
    for option,key in [('host','PGHOST'),('hostaddr','PGHOSTADDR'),('port','PGPORT'),
                       ('dbname','PGDATABASE'),('user','PGUSER'),('password','PGPASSWORD'),('sslmode','PGSSLMODE'),('sslrootcert','PGSSLROOTCERT')]:
        if option in params:
            environment[key]=params[option]
    environment['PGPASSFILE']=os.devnull
    environment['PGCONNECT_TIMEOUT']='10'
    return environment


def _digest(path):
    digest=hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda:source.read(1024*1024),b''):
            digest.update(chunk)
    return digest.hexdigest()


def backup_business(account_id,business_id,directory=None):
    registration=businesses._registry(account_id,business_id)
    url=businesses.connection_url(registration['database_name'])
    return backup_scoped_business(account_id,business_id,directory,url=url)


def backup_scoped_business(account_id,business_id,directory=None,*,url=None):
    from db.runtime import current_database_url
    from psycopg.conninfo import conninfo_to_dict
    url=url or current_database_url()
    with d.raw_postgres_conn(url) as conn:
        row=conn.execute('SELECT owner_key FROM core.businesses WHERE id=%s',(business_id,)).fetchone()
        if row is None or row[0]!=str(account_id):
            raise ValueError('The backup context does not belong to this business owner')
        server_major = conn.info.server_version // 10000
    dump_tool, _ = _toolchain(server_major)
    database_name=conninfo_to_dict(url)['dbname']
    folder=Path(directory or os.getenv('OPERATIONS_BACKUP_DIR') or
                Path(__file__).resolve().parents[2]/'.local'/'backups')
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
    target=folder/f'business-{business_id}-{stamp}-{uuid4().hex[:10]}.dump'
    partial=target.with_suffix('.partial')
    descriptor=open_private(partial)
    os.close(descriptor)
    try:
        result=subprocess.run([str(_resolve_executable(Path(dump_tool))),'--format=custom','--no-owner','--no-acl','--no-password',
            '--file',str(partial)],env=_environment(url),capture_output=True,timeout=180)
        if result.returncode:
            raise RuntimeError('Consistent business backup failed; no schema upgrade was attempted')
        checksum=_digest(partial)
        partial.replace(target)
        restrict_private_path(target)
        metadata={'business_id':business_id,'owner_key':str(account_id),'sha256':checksum,
                  'created_at':datetime.now(timezone.utc).isoformat(),'database_name':database_name,
                  'postgres_major':server_major,'backup_tool_major':server_major}
        manifest=target.with_suffix('.json')
        descriptor=open_private(manifest)
        with os.fdopen(descriptor,'w') as output:
            json.dump(metadata,output,indent=2)
        restrict_private_path(manifest)
        from umbrella.backup_storage import store_archive
        remote = store_archive(target, manifest)
        return {'archive':str(target),'manifest':str(manifest),'sha256':checksum,'business_id':business_id,'remote':remote}
    except Exception:
        partial.unlink(missing_ok=True)
        raise


def restore_copy(account_id,business_id,archive):
    """Restore into a fresh quarantine database; never overwrite/repoint live data.

    A release operator can inspect this verified copy before a maintenance
    cutover. This rehearsal proves recovery while retaining the live database.
    """
    import psycopg
    from psycopg import sql
    registration=businesses._registry(account_id,business_id)
    source=Path(archive)
    metadata=json.loads(source.with_suffix('.json').read_text())
    if metadata.get('business_id')!=business_id or metadata.get('owner_key')!=str(account_id):
        raise ValueError('The backup belongs to another business or owner')
    if not source.is_file() or _digest(source)!=metadata.get('sha256'):
        raise ValueError('The backup checksum does not match')
    name='opsnerd_restore_'+uuid4().hex
    admin_url=os.getenv('OPERATIONS_ADMIN_DATABASE_URL') or os.environ['OPERATIONS_DATABASE_URL']
    created=False
    try:
        with psycopg.connect(admin_url,autocommit=True) as admin:
            server_major = admin.info.server_version // 10000
            _, restore_tool = _toolchain(server_major)
            archive_major = metadata.get('backup_tool_major')
            if archive_major is not None and (type(archive_major) is not int or archive_major > server_major):
                raise BackupToolError('The archive requires a newer PostgreSQL server; the live database was not changed')
            admin.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0').format(sql.Identifier(name)))
            created=True
        url=businesses.connection_url(name)
        result=subprocess.run([str(_resolve_executable(Path(restore_tool))),'--exit-on-error','--no-owner','--no-acl','--no-password',
            '--dbname',name,str(source)],env=_environment(url),capture_output=True,timeout=180)
        if result.returncode:
            raise RuntimeError('Backup restore failed; the live database was not changed')
        with d.raw_postgres_conn(url) as conn:
            rows=conn.execute('SELECT id,owner_key FROM core.businesses').fetchall()
            if len(rows)!=1 or rows[0][0]!=business_id or rows[0][1]!=str(account_id):
                raise ValueError('Restored database identity does not match')
            foreign_keys=conn.execute("SELECT count(*) FROM pg_constraint WHERE contype='f' AND NOT convalidated").fetchone()[0]
            if foreign_keys:
                raise ValueError('Restored data contains unvalidated foreign keys')
        d.init_db(url)  # Verifies the immutable core migration checksum.
        return {'database_name':name,'business_id':business_id,'verified':True,'live_database_changed':False}
    except Exception:
        if created:
            with psycopg.connect(admin_url,autocommit=True) as admin:
                admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
        raise
