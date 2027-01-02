"""Synthetic test-only history on a newly provisioned disposable business."""
from agentic import store
from agentic.spec import Spec, SpecEntity, SpecField, SpecLink
from db import db


def seed(t):
    spec = Spec.model_validate(t.toy['spec'])
    lead = SpecEntity(key='crm_lead', label='Lead', fields=[
        SpecField(key='f_full', label='Full name', type='text', required=True),
        SpecField(key='f_email', label='Email', type='email'),
        SpecField(key='f_stage', label='Stage', type='select', options=['New', 'Qualified', 'Waiting']),
        SpecField(key='f_priority', label='Priority', type='select', options=['Standard', 'Rush']),
        SpecField(key='f_next', label='Next follow-up', type='date'),
        SpecField(key='f_src', label='Source', type='text'),
        SpecField(key='f_old', label='Legacy code', type='text')])
    spec.entities.append(lead)
    for label, target in [('Company', 'Customer'), ('Assigned rep', 'Employee')]:
        spec.links.append(SpecLink(key='l_'+target.lower(), label=label, from_=lead.key,
                                   to=t.entities[target]['key'], cardinality='many_to_one'))
    ids = [t.record('Customer', {'Name': name, 'Shipping address': 'Warehouse district'})['id']
           for name in ('Vale Paper', 'Twin Kite', 'Twin Kite')]
    with db.get_conn(t.fixture.business_url(t.bid)) as conn:
        actor = int(conn.execute('SELECT owner_key FROM businesses WHERE id=?', (t.bid,)).fetchone()['owner_key'])
        store.append_version(conn, t.bid, 1, spec.model_dump(by_alias=True), [], 'agent', actor)
        employee = t.entities['Employee']
        rep = db.create_entity(conn, t.bid, employee['key'], {employee['fields'][0]['key']: 'Private sentinel'})
        for i in range(513):
            values = {'f_full': 'Visitor ' + str(i % 512), 'f_stage': 'Waiting' if i < 9 else 'Qualified',
                      'f_priority': 'Rush' if i % 3 == 0 else 'Standard', 'l_customer': ids[i % 3],
                      'l_employee': rep, 'f_src': 'Counter', 'f_old': 'Archived sentinel'}
            if i >= 13:
                values['f_email'] = f'visitor{i}@example.test'
            if i % 2 == 0:
                values['f_next'] = '2027-01-15'
            key = db.create_entity(conn, t.bid, lead.key, values)
            if not i:
                first = key
        for key in (first, ids[-1]):
            conn.raw.execute("""UPDATE core.entities SET created_at=to_char(date_trunc('month', current_date)
                - interval '1 second','YYYY-MM-DD HH24:MI:SS') WHERE id=%s""", (key,))
        lead.fields[1].required = True
        lead.fields[2].options.remove('Waiting')
        lead.fields[-2].label = 'Channel'
        lead.fields[-1].archived = True
        employee_spec = next(e for e in spec.entities if e.key == employee['key'])
        employee_spec.label = 'Crew directory'
        store.append_version(conn, t.bid, 2, spec.model_dump(by_alias=True), [], 'agent', actor)
    return first
