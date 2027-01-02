"""Read-only local analytics. Never call the schema assistant or accept raw plans."""
import asyncio
from contextlib import contextmanager
from datetime import timedelta
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import threading
from time import monotonic

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from agentic import auth, config
from db import runtime
from modules.logistics import db, migrate
from modules.logistics.parcel_reports import Clarify
from modules.logistics.semantics.planner import PlanningRequest, describe
from umbrella import businesses, lifecycle, local_reports, logistics_adapter as adapter

ROOT = Path(__file__).resolve().parents[2]
LOCK = '51d87c6ed3159271d645032a522fc53acce8517b16e71efe27c08c2fd0b06533'
APPLICATION_SHA = 'cf9996d7cd94291cafd1c516fd1691fb537d6baef99e1384b4485d33c3f87074'
MODEL = 'mlx-community/Ministral-3-8B-Instruct-2512-4bit'
LOCAL = ('127.0.0.1', '::1', 'localhost')
SLOT = threading.Lock()
SESSION_KEY = secrets.token_bytes(32)
log = logging.getLogger('operations.local_ai')


class Question(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=1000)
    context: str | None = Field(default=None, min_length=1, max_length=24576, pattern=r'^[a-zA-Z0-9_-]+$')


def local_database(url):
    from psycopg.conninfo import conninfo_to_dict
    try:
        settings = conninfo_to_dict(url or '')
    except Exception:
        return False
    host = settings.get('host', '')
    return (not settings.get('service') and ',' not in host
            and (host in LOCAL or host.startswith('/'))
            and settings.get('hostaddr', '') in ('', '127.0.0.1', '::1')
            and not any(os.environ.get(k) for k in ('PGHOSTADDR', 'PGSERVICE', 'PGSERVICEFILE')))


def available(request):
    return (os.getenv('OPERATIONS_LOCAL_AI') == '1' and businesses.configured()
            and not config.is_production() and request.client is not None
            and request.client.host in LOCAL and request.url.hostname in LOCAL
            and request.headers.get('sec-fetch-site', 'same-origin') == 'same-origin'
            and local_database(runtime.control_database_url())
            and local_database(runtime.current_database_url()))


def combined_enabled():
    return os.getenv('OPERATIONS_COMBINED_AI') == '1' and crm_enabled() and accounting_enabled()


def hr_enabled():
    return os.getenv('OPERATIONS_HR_AI') == '1'


def accounting_enabled():
    return os.getenv('OPERATIONS_ACCOUNTING_AI') == '1'


def crm_enabled():
    return os.getenv('OPERATIONS_CRM_AI') == '1'


def inventory_enabled():
    return os.getenv('OPERATIONS_INVENTORY_AI') == '1'


def permitted(request):
    """Run before business routing so a disabled local path never contacts a remote registry."""
    return (available(request)
            and request.headers.get('origin') == f'{request.url.scheme}://{request.headers.get("host")}'
            and request.headers.get('content-type', '').split(';')[0].strip().lower() == 'application/json')


def check_history(conn):
    # Reading analytics must never run migrations as a side effect.
    expected = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in migrate.MIGRATIONS.glob('*.sql')}
    actual = {row['version']: row['checksum'] for row in conn.execute(
        'SELECT version, checksum FROM logistics.schema_migrations')}
    if actual != expected or not migrate.SOURCE_CHECKSUMS.items() <= expected.items():
        raise HTTPException(409, 'The installed Logistics schema needs review.')


@contextmanager
def snapshot(request, bid, *, inventory=False):
    """One short transaction per read. No locks or open connections across inference."""
    if not permitted(request) or (inventory and not inventory_enabled()):
        raise HTTPException(403, 'Local analytics is unavailable.')
    actor = auth.current_account(request)['id']
    registration = businesses._registry(actor, bid)
    if runtime.current_database_url() != businesses.connection_url(registration['database_name']):
        raise HTTPException(403, 'The selected workspace changed.')
    bindings = lifecycle.installed_bindings(actor, bid)
    with adapter._connection(actor, bid, bindings) as (conn, _, _), conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        conn.execute("SET LOCAL statement_timeout='2500ms'")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        db.verify_business(conn, f'business:{bid}')
        check_history(conn)
        clean, _ = adapter._owned_spec(conn, actor, bid, bindings)
        row = conn.execute("""SELECT b.current_version, n.proposal_id, n.version, current_date AS today
            FROM core.businesses b CROSS JOIN core.nerd_installations n
            WHERE b.id=%s AND n.nerd_id='logistics'""", (bid,)).fetchone()
        if inventory:
            from umbrella import inventory_reports
            try:
                names = inventory_reports.catalog(conn, bid, clean)
            except Clarify as error:
                # Static workflow guidance remains available even for large catalogs.
                names = {'unavailable': str(error)}
        else:
            names = local_reports.catalog(conn, bid, clean)
        scope = local_reports.ReportScope(row['today'] - timedelta(days=1), names)
        # Authorization epochs include the exact enabled installation, CRM label
        # identities and the completed day. A restart invalidates outstanding tokens.
        data = [actor, bid, registration['database_name'], row['current_version'], row['proposal_id'],
                row['version'], clean, names, str(scope.through), auth._token_hash(request.cookies[auth.SESSION_COOKIE])]
        if inventory:
            data.append('inventory.v1')
        identity = hmac.digest(SESSION_KEY, json.dumps(data, sort_keys=True).encode(), 'sha256').hex()
        yield identity, scope, conn, clean


def open_scope(request, bid):
    with snapshot(request, bid) as (identity, scope, _, _):
        return identity, scope


def execute(request, bid, identity, plan):
    with snapshot(request, bid) as (current, scope, conn, bindings):
        if current != identity:
            raise HTTPException(409, 'Workspace changed. Start a new question.')
        return local_reports.calculate(conn, bid, bindings, scope.names, plan)


def verify_files():
    # Frozen reference hashes are pinned at export, not inferred from the fork's Git tags.
    manifest = ROOT / 'local_ai' / 'application.sha256'
    raw = manifest.read_bytes()
    if hashlib.sha256(raw).hexdigest() != APPLICATION_SHA:
        raise ValueError('Changed application manifest')
    for line in raw.decode().splitlines():
        expected, name = line.split('  ', 1)
        path = ROOT / name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('Changed frozen runtime')


class Inference:
    async def __aenter__(self):
        import httpx
        path = ROOT / '.local/pre7/token'
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1 or info.st_uid != os.getuid()):
            raise ValueError('Private runtime key required')
        self.token = path.read_text('ascii')
        if not re.fullmatch('[0-9a-f]{64}', self.token):
            raise ValueError('Invalid runtime key')
        self.client = httpx.AsyncClient(base_url='http://127.0.0.1:11448', trust_env=False,
                                        follow_redirects=False, timeout=30)
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()

    async def select(self, raw):
        challenge = secrets.token_hex(32)
        health = await self.client.get('/api/pre7', headers={'X-Pre7-Challenge': challenge}, timeout=6)
        info = health.raise_for_status().json()
        proof = hmac.digest(self.token.encode(), f'pre7:{LOCK}:{challenge}'.encode(), 'sha256').hex()
        if (info.get('variant') != 'pre7' or info.get('lock') != LOCK
                or not hmac.compare_digest(info.get('proof', ''), proof)):
            raise ValueError('Wrong inference service')
        response = await self.client.post('/api/chat', content=raw.encode(), headers={
            'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'})
        reply = response.raise_for_status().json()
        if reply.get('model') != MODEL or reply.get('done_reason') != 'stop':
            raise ValueError('Incomplete decision')
        return json.loads(reply['message']['content'])


async def run_turn(request, bid, payload):
    identity, scope = await run_in_threadpool(open_scope, request, bid)
    verify_files()
    node = shutil.which('node')
    if not node:
        raise RuntimeError('Missing Node runtime')
    # Do not inherit provider keys, DSNs, NODE_OPTIONS, proxy settings or browser credentials.
    proc = await asyncio.create_subprocess_exec(
        node, str(ROOT / 'local_ai/operations.mjs'), cwd=ROOT, env={},
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=131072)
    try:
        reply = dict(identity=identity, key=hmac.digest(SESSION_KEY, identity.encode(), 'sha256').hex(),
                     question=payload.question, context=payload.context)
        preview = verified = native = result = failure = None
        disputed = output = None
        async with Inference() as inference:
            for _ in range(40):
                if await request.is_disconnected():
                    raise HTTPException(409, 'Local question cancelled.')
                proc.stdin.write(json.dumps(reply, ensure_ascii=False).encode() + b'\n')
                await proc.stdin.drain()
                message = json.loads(await proc.stdout.readline())
                value = message['value']
                if message['type'] == 'model':
                    decision = await inference.select(value)
                    if 'output' in decision:
                        output = decision['output']
                    if (not payload.context and output == 'count' and
                            decision == {'coverage': 'missing data', 'status': 'all', 'rank': 'none'}):
                        from umbrella import native_review
                        disputed = await native_review.review(inference, payload.question, scope.names)
                        if disputed:
                            decision = dict(decision, coverage='available')
                    reply = {'result': decision}
                    if preview is not None and 'verdict' in decision:
                        verified = decision == {'missing': 'none', 'verdict': 'correct'}
                    if verified and 'native_scope' in decision:
                        unit = local_reports.counting_unit(preview[1])
                        native = decision == {'native_scope': unit}
                        reply['accepted'] = native
                elif message['type'] == 'planner':
                    call = PlanningRequest.model_validate(value)
                    if call.question != payload.question:
                        raise ValueError('Unexpected turn')
                    try:
                        plan = scope.resolve(call)
                        if call.selection is None:
                            reply = plan
                        elif call.validate_only:
                            if disputed and (local_reports.counting_unit(plan) != disputed or plan.filters
                                             or plan.group or plan.target or plan.order or plan.metric != 'count'):
                                raise Clarify(local_reports.UNAVAILABLE)
                            preview = (call.model_copy(update={'validate_only': False}), plan)
                            verified = native = None
                            reply = {'resolved': describe(plan)}
                        elif verified and native and preview == (call, plan) and result is None:
                            result = reply = await run_in_threadpool(execute, request, bid, identity, plan)
                        else:
                            raise ValueError('Unverified plan')
                    except Clarify as error:
                        if call.selection and not call.validate_only:
                            failure = str(error)
                        reply = {'verified': False, 'answer': str(error)}
                elif message['type'] == 'answer':
                    if value.get('checked') and (not result or value.get('answer') != result['answer']):
                        raise ValueError('Unverified result')
                    current, _ = await run_in_threadpool(open_scope, request, bid)
                    if current != identity:
                        raise HTTPException(409, 'Workspace changed. Start a new question.')
                    if failure or native is False:
                        return {'checked': False, 'answer': failure or local_reports.UNAVAILABLE,
                                'context': payload.context}
                    return value
                else:
                    raise ValueError('Unknown planner message')
        raise ValueError('Too many decisions')
    finally:
        proc.stdin.close()
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()


async def answer(request: Request, business_id: int, payload: Question, *, inventory=False, crm=False, accounting=False, hr=False, combined=False):
    if not SLOT.acquire(blocking=False):
        raise HTTPException(429, 'The local model is busy. Try again shortly.')
    start = monotonic()
    try:
        async with asyncio.timeout(40):
            if combined:
                from umbrella import combined_ai
                async with asyncio.timeout(35):
                    return await combined_ai.run_turn(request, business_id, payload)
            if hr:
                from umbrella import hr_ai
                async with asyncio.timeout(35):
                    return await hr_ai.run_turn(request, business_id, payload)
            if accounting:
                from umbrella import accounting_ai
                async with asyncio.timeout(35):
                    return await accounting_ai.run_turn(request, business_id, payload)
            if crm:
                from umbrella import crm_ai
                async with asyncio.timeout(35):
                    return await crm_ai.run_turn(request, business_id, payload)
            if inventory:
                from umbrella import inventory_ai
                return await inventory_ai.run_turn(request, business_id, payload)
            return await run_turn(request, business_id, payload)
    except HTTPException:
        raise
    except Clarify as error:
        if inventory:
            return {'answer': str(error), 'checked': False, 'context': None, 'kind': 'clarify'}
        return {'answer': str(error), 'checked': False, 'context': None}
    except Exception as error:
        log.warning('Local analytics unavailable (%s)', type(error).__name__)
        raise HTTPException(503, 'Local analytics is unavailable. Check the Pre7 service.') from None
    finally:
        SLOT.release()
        log.info('Local analytics turn completed in %d ms', int((monotonic()-start)*1000))
