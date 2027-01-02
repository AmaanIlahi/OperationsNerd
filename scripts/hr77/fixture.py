"""Synthetic owner records and canaries. Never called by the application."""
from uuid import uuid4

import psycopg
from psycopg import sql

CANARY = 'CedarSecret79'


def enable(t, business):
    entities = {e['label']: e for e in business['spec']['entities']}
    mapping = {}
    for label in ('Employee', 'Location'):
        entity = entities[label]
        key = next(f['key'] for f in entity['fields'] if f['label'] == 'Name')
        mapping[label.lower()] = dict(entity=entity['key'], fields={'name': key}, links={})
    base = f"/api/businesses/{business['id']}/nerds/hr/proposals"
    proposal = t.response(t.owner.post(base, json=dict(base_version=business['current_version'], bindings=mapping)), 201)
    t.response(t.owner.post(f"{base}/{proposal['id']}/approve", json={}))


def command(t, operation, **fields):
    return t.response(t.owner.post(t.base+'/hr/commands/'+operation,
                                   json=dict(fields, idempotency_key=uuid4().hex)))


def seed(t):
    person = t.record('Employee', {'Name': CANARY, 'Email': 'canary@example.test'})
    staff = command(t, 'hire_employee', employee_record_id=person['id'], employee_number='ZZ9382',
                    job_title=CANARY, start_date='2024-01-01')
    for code, amount, tracked in [('pto', 37, True), ('unpaid', 0, False)]:
        command(t, 'set_leave_allowance', leave_type=code, name=CANARY+' '+code, reason=CANARY,
                annual_allowance_half_days=amount, paid=tracked, tracks_balance=tracked)
    command(t, 'accrue_annual_leave', staff_id=staff['id'], leave_type='pto', year=2024)
    command(t, 'request_leave', staff_id=staff['id'], leave_type='pto', start_date='2024-10-15',
            end_date='2024-10-15', half='pm', note=CANARY)
    command(t, 'add_onboarding_task', staff_id=staff['id'], title=CANARY)
    return staff['id']


def snapshot(t):
    with psycopg.connect(t.fixture.business_url(t.bid)) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        tables = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='hr'").fetchall()
        rows = {}
        for name, in tables:
            query = sql.SQL('SELECT row_to_json(t)::text FROM hr.{} t ORDER BY 1').format(sql.Identifier(name))
            rows[name] = conn.execute(query).fetchall()
    return rows, t.fixture.core_snapshot(t.bid), t.fixture.core_snapshot(t.gym['id'])
