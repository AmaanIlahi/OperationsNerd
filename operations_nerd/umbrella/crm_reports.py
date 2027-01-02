"""Core-only read contract. No proposals, free-form SQL, or record contents in replies."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import hmac
import json
import re

from fastapi import HTTPException
from psycopg.rows import dict_row

from agentic import auth, records
from agentic.spec import Spec
from agentic.values import coerce_value, is_empty
from db import db, runtime
from umbrella import businesses, local_ai
from umbrella.bindings import validate_bindings

READS = {
    'types': 'list the active CRM record types',
    'version': 'identify current approved version or available version numbers',
    'fields': 'show current field definitions on one type, including which are required',
    'links': 'describe current outgoing links on one type including direction and cardinality',
    'total': 'total row count for one record type without any restriction',
    'this_month': 'count rows created in the current calendar month',
    'last_month': 'count rows created in the previous calendar month',
    'missing': 'count blank or absent values in one field',
    'invalid': 'count present values failing current validation for one field',
    'duplicates': 'count groups sharing a value in one field',
    'breakdown': 'group record counts by a single dropdown field',
    'linked': 'count child records linked to a particular named parent',
}
FIELD_READS = ('missing', 'invalid', 'duplicates', 'breakdown')
GLOBAL = ('types', 'version')
PERSONNEL = re.compile(r'\b(?:hr|employees?|staff|personnel|workers?|payroll|salar(?:y|ies)|wages?|payslips?|compensation|private notes?|assigned reps?)\b', re.I)
PRIVATE = 'I cannot provide personnel information, including through links, or read another business.'
LIMIT = 10000


class Unclear(Exception):
    pass


@dataclass(frozen=True)
class Scope:
    identity: str
    version: int
    versions: tuple
    today: date
    entities: dict
    links: tuple
    logistics: bool


@dataclass(frozen=True)
class Plan:
    metric: str
    entity: str | None = None
    field: str | None = None
    parent: str | None = None
    link: str | None = None


def authorize(conn, request, actor, bid, name):
    rows = conn.execute("""SELECT b.current_version, v.version, v.spec_json, current_date AS today
        FROM core.businesses b JOIN core.spec_versions v ON v.business_id=b.id
        WHERE b.id=%s AND b.owner_key=%s AND current_database()=%s
        ORDER BY v.version DESC LIMIT 501""", (bid, str(actor), name)).fetchall()
    if not rows or len(rows) > 500 or rows[0]['current_version'] != rows[0]['version']:
        raise HTTPException(409, 'Review CRM history before using local help.')
    installs = conn.execute("""SELECT * FROM core.nerd_installations
        WHERE nerd_id IN ('hr','logistics') ORDER BY nerd_id""").fetchall()
    scope = catalog(rows, installs, [actor, bid, name, auth._token_hash(request.cookies[auth.SESSION_COOKIE])])
    return scope


def snapshot(request, bid, expected=None, plan=None):
    if not local_ai.permitted(request) or not local_ai.crm_enabled():
        raise HTTPException(403, 'Local CRM is unavailable.')
    actor = auth.current_account(request)['id']
    name = businesses._registry(actor, bid)['database_name']
    if runtime.current_database_url() != businesses.connection_url(name):
        raise HTTPException(403, 'Workspace changed.')
    with db.raw_postgres_conn() as conn, conn.transaction():
        conn.row_factory = dict_row
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        conn.execute("SET LOCAL statement_timeout='2500ms'")
        scope = authorize(conn, request, actor, bid, name)
        if expected and scope.identity != expected:
            raise HTTPException(409, 'Workspace changed. Reset local help.')
        if plan:
            return calculate(conn, bid, scope, plan)
        return scope


def catalog(rows, installs, session):
    # The starter Employee type has random keys. Retain exclusions across label
    # changes and disabled HR installations. Never traverse excluded link targets.
    excluded = set()
    for row in rows:
        for e in json.loads(row['spec_json'])['entities']:
            if PERSONNEL.search(e['label']):
                excluded.add(e['key'])
    current = rows[0]
    spec = Spec.model_validate_json(current['spec_json']).model_dump(by_alias=True)
    logistics = False
    for install in installs:
        bindings = json.loads(install['bindings_json'])
        if install['nerd_id'] == 'hr':
            excluded.add(bindings['employee']['entity'])
        elif install['status'] == 'enabled':
            validate_bindings(spec, bindings)
            logistics = True
    entities = {}
    for e in spec['entities']:
        if not e['archived'] and e['key'] not in excluded:
            entities[e['key']] = dict(e, fields=[f for f in e['fields']
                if not f['archived'] and not PERSONNEL.search(f['label'])])
    links = tuple(l for l in spec['links'] if not l['archived'] and l['from'] in entities
                  and l['to'] in entities and not PERSONNEL.search(l['label']))
    raw = json.dumps(['crm.v1', session, current['version'], str(current['today']), spec,
                      sorted(excluded), installs], sort_keys=True).encode()
    identity = hmac.digest(local_ai.SESSION_KEY, raw, 'sha256').hex()
    return Scope(identity, current['version'], tuple(r['version'] for r in rows), current['today'],
                 entities, links, logistics)


def mentions(text, objects):
    """Literal evidence, with ordinary inflections. Never resolve a name collision by row order."""
    hits = []
    for obj in objects:
        label = obj['label'].strip().casefold()
        forms = {label, label + 's', label + 'es'}
        if label.endswith('y'):
            forms.add(label[:-1] + 'ies')
        if label.endswith('s') and not label.endswith(('ss', 'us')):
            forms.add(label[:-1])
        for form in forms - {''}:
            for m in re.finditer(r'(?<!\w)' + re.escape(form) + r'(?!\w)', text.casefold()):
                hits.append((m.start(), m.end(), obj['key']))
    return {key for a, b, key in hits
            if not any(c <= a and b <= d and (c, d) != (a, b) for c, d, _ in hits)}


def resolve(scope, metric, question, prior=None):
    names = re.findall(r'["“]([^"“”\n]{1,100})["”]', question)
    text = re.sub(r'["“][^"“”\n]*["”]', ' ', question) if metric == 'linked' else question
    keys = mentions(text, scope.entities.values())
    if metric in GLOBAL:
        if keys:
            raise Unclear('Ask about the whole CRM or name one record type for a field check.')
        return Plan(metric)
    if metric == 'linked':
        if len(names) != 1:
            raise Unclear('Give one exact parent name in double quotes and the child record type.')
        candidates = [l for l in scope.links if l['cardinality'] in records.EDITABLE_CARDINALITIES
                      and (l['from'] in keys or (not keys and prior and prior.link == l['key']))
                      and keys <= {l['from'], l['to']}]
        if len(candidates) != 1:
            raise Unclear('I need one unambiguous, editable child-to-parent link.')
        link = candidates[0]
        return Plan(metric, link['from'], parent=names[0], link=link['key'])
    if not keys and prior and prior.entity:
        keys = {prior.entity}
    if len(keys) != 1:
        raise Unclear('Name one active CRM record type using its current label.')
    key, = keys
    fields = mentions(text, scope.entities[key]['fields'])
    if metric not in FIELD_READS:
        if fields and metric in ('total', 'this_month', 'last_month'):
            raise Unclear('An unrestricted count cannot apply a field condition. Ask for one field check.')
        return Plan(metric, key)
    if not fields and prior and prior.field and prior.entity == key and prior.metric != metric:
        fields = {prior.field}
    if len(fields) != 1:
        raise Unclear('Give one active field label on that record type.')
    field, = fields
    if any(f['key'] == field and f['type'] == 'long_text' for f in scope.entities[key]['fields']):
        raise Unclear('I can describe this long-text field but cannot inspect its contents.')
    return Plan(metric, key, field)


def values(conn, bid, key, field):
    rows = conn.execute("""SELECT a.value FROM core.entities e
        LEFT JOIN core.entity_attributes a ON a.entity_type=e.entity_type
        AND a.entity_id=e.id AND a.attribute_name=%s
        WHERE e.business_id=%s AND e.entity_type=%s LIMIT %s""", (field, bid, key, LIMIT+1)).fetchall()
    if len(rows) > LIMIT:
        raise Unclear('Too many records for this field check. No partial count was returned.')
    return [json.loads(r['value']) if r['value'] is not None else None for r in rows]


def calculate(conn, bid, scope, plan):
    metric, key = plan.metric, plan.entity
    if metric == 'version':
        return f'Current CRM version {scope.version}. History (newest first) · ' + ', '.join(map(str, scope.versions[:20]))
    if metric == 'types':
        return 'Visible CRM types · ' + (', '.join(e['label'] for e in scope.entities.values()) or 'none')
    entity = scope.entities[key]
    prefix = entity['label'] + ' · '
    if metric == 'fields':
        return prefix + 'visible fields\n' + ('\n'.join(
            f"{f['label']} · {f['type']} · " + ('required' if f['required'] else 'optional')
            for f in entity['fields']) or 'none')
    if metric == 'links':
        return prefix + 'visible outgoing links\n' + ('\n'.join(
            f"{l['label']} → {scope.entities[l['to']]['label']} · {l['cardinality'].replace('_',' ')} · "
            + ('editable' if l['cardinality'] in records.EDITABLE_CARDINALITIES else 'definition only')
            for l in scope.links if l['from'] == key) or 'none')
    if metric == 'total':
        n = conn.execute('SELECT count(*) AS n FROM core.entities WHERE business_id=%s AND entity_type=%s',
                         (bid, key)).fetchone()['n']
        return f'{prefix}{n} record' + ('' if n == 1 else 's')
    if metric in ('this_month', 'last_month'):
        start = scope.today.replace(day=1)
        end = scope.today
        if metric == 'last_month':
            end = start - timedelta(days=1)
            start = end.replace(day=1)
        rows = conn.execute('SELECT created_at FROM core.entities WHERE business_id=%s AND entity_type=%s LIMIT %s',
                            (bid, key, LIMIT+1)).fetchall()
        if len(rows) > LIMIT:
            raise Unclear('Too many rows for a complete timestamp check.')
        try:
            dates = [datetime.strptime(r['created_at'], '%Y-%m-%d %H:%M:%S').date() for r in rows]
        except (ValueError, TypeError):
            raise Unclear('Missing or invalid creation timestamps prevent a reliable count.') from None
        n = sum(start <= d <= end for d in dates)
        return f'{prefix}{n} created · {start} through {end} UTC as recorded so far. This uses CRM creation time.'
    if metric == 'linked':
        link, = [l for l in scope.links if l['key'] == plan.link and l['from'] == key
                 and l['cardinality'] in records.EDITABLE_CARDINALITIES]
        fields = [f for f in scope.entities[link['to']]['fields']
                  if f['label'].casefold() in ('name', 'full name', 'company name') and f['type'] == 'text']
        if len(fields) != 1:
            raise Unclear('The parent needs a single active name field.')
        targets = conn.execute("""SELECT e.id FROM core.entities e JOIN core.entity_attributes a
            ON e.entity_type=a.entity_type AND e.id=a.entity_id WHERE e.business_id=%s
            AND e.entity_type=%s AND a.attribute_name=%s AND lower(trim(a.value::jsonb #>> '{}'))=lower(trim(%s))
            LIMIT 2""", (bid, link['to'], fields[0]['key'], plan.parent)).fetchall()
        if len(targets) != 1:
            raise Unclear('That parent name matches multiple records.' if targets else 'No exact parent name matched.')
        n = sum(type(v) is int and v == targets[0]['id'] for v in values(conn, bid, key, link['key']))
        return f"{prefix}{n} linked via {link['label']} to “{plan.parent}”"
    field, = [f for f in entity['fields'] if f['key'] == plan.field]
    if field['type'] == 'long_text':
        raise Unclear('Long-text contents are unavailable.')
    data = values(conn, bid, key, plan.field)
    present = [v for v in data if not is_empty(v)]
    valid = [coerce_value(field['type'], field['options'], v) for v in present]
    missing = len(data) - len(present)
    invalid = sum(not ok for ok, _, _ in valid)
    label = field['label']
    if metric in ('missing', 'invalid'):
        return (f'{prefix}{label} {metric} · {missing if metric == "missing" else invalid} of {len(data)} records. '
                'Invalid excludes blanks.')
    if metric == 'duplicates':
        counts = Counter(json.dumps(v, ensure_ascii=False).casefold() for v in present)
        return (f'{prefix}{label} · {sum(n>1 for n in counts.values())} repeated values across '
                f'{sum(n for n in counts.values() if n>1)} records. Case ignored, blanks excluded. Verify identities manually.')
    if metric == 'breakdown' and field['type'] == 'select' and len(field['options'] or []) <= 20:
        counts = Counter(v for ok, v, _ in valid if ok)
        return (prefix + label + ' · ' + ', '.join(f'{k} {counts[k]}' for k in field['options'])
                + f' · missing {missing}, invalid {invalid} · {len(data)} records')
    raise Unclear('Choose one single-select dropdown with at most 20 choices.')
