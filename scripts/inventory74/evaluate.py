"""Frozen inventory evaluation only. Run via scripts/test_local_ai.py with disposable PostgreSQL."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic
from unittest.mock import patch

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
LOCK = '041231b40640d3f0a9a34b4d56e77378d21ae72e552020b640a68a3edfe452e1'


def seed(t, f):
    """Separate, empty workshop. Neither the normal development fixture nor its items participate."""
    from modules.logistics import db, stock
    t.toy = t.response(t.owner.post('/api/businesses', json=dict(name='Workshop A', template='toy_store')), 201)
    t.bid = t.toy['id']
    t.base = f'/api/businesses/{t.bid}'
    t.path = t.base + '/logistics/inventory/local-ai'
    t.entities = {e['label']: e for e in t.toy['spec']['entities']}
    t.fields = {k: {x['label']: x['key'] for x in e['fields']} for k, e in t.entities.items()}
    t.links = {(r['from'], r['label']): r['key'] for r in t.toy['spec']['links']}
    t.bindings = t.role_bindings()
    customer = t.record('Customer', {'Name': 'Workshop customer', 'Shipping address': 'Test address'})
    t.record('Supplier', dict(Name='Sable Turn', Email='supplier@example.test'))
    for loc in f['locations']:
        t.record('Location', dict(Name=loc, Address=loc))
    products = {i['sku']: t.record('Item', dict(Name=i['name'], SKU=i['sku'], Unit=i['unit'])) for i in f['items']}
    orders = {}
    for d in f['demands']:
        ref = d['order']
        order = t.record('Customer order', {'Order number': ref, 'Currency': 'USD', 'Order date': '2027-05-01'},
                         {'Customer': customer['id']})
        orders[ref] = order['id']
        t.record('Order line', {'Quantity': d['quantity'], 'Unit price (minor units)': 2000,
                 'Required by': d['required_by'], 'Budget (minor units)': 200000},
                 {'Order': order['id'], 'Item': products[d['sku']]['id']})
    t.enable()
    demands = {}
    for ref, key in orders.items():
        r = t.response(t.owner.post(f'{t.base}/logistics/orders/{key}/submit',
                                    json={'idempotency_key': 'submit-'+ref}))
        demands[ref], = r['demands']
    workspace = t.workspace()
    items = {r['snapshot']['sku']: r['id'] for r in workspace['references'] if r['kind']=='item'}
    sites = {loc: t.reference(workspace, 'location', loc)['id'] for loc in f['locations']}
    for i in f['items']:
        if i['lot_tracked']:
            t.command('track_lots', dict(item_id=items[i['sku']]))
    purchases = {}
    for p in f['purchases']:
        supplier = t.reference(workspace, 'supplier', p['supplier'])['id']
        qty = p['quantity']
        quote = t.command('create_quote', dict(supplier_id=supplier, item_id=items[p['sku']], quantity_priced=qty,
            capacity_quantity=qty, price_minor=1000, pricing_kind='unit', currency='USD', quote_ref=p['id'],
            expires_at=(datetime.now(timezone.utc)+timedelta(days=7)).isoformat(), expected_date=p['expected_date']))
        po = t.command('create_purchase_order', dict(supplier_id=supplier, currency='USD'))
        line = t.command('add_purchase_line', dict(purchase_order_id=po['id'], quote_version_id=quote['id'], quantity=qty))
        demand = demands[p['order']]['id']
        allocation = t.command('allocate_purchase_line', dict(po_line_id=line['id'], demand_line_id=demand,
                                                               quantity=qty, cost_share_minor=qty*1000))
        if p['status'] == 'approved':
            t.command('approve_purchase_order', dict(purchase_order_id=po['id']))
        purchases[p['id']] = line['id'], allocation['id'], demand
    lots = {r['lot']: r for r in f['lots']}
    lot_ids, reservations = {}, {}
    url = t.fixture.business_url(t.bid)
    with db.connect(url, f'business:{t.bid}') as conn:
        for index, m in enumerate(f['movements']):
            item, loc, qty = items[m['sku']], sites[m['location']], m['quantity']
            tag = 'movement-'+str(index)
            if m['movement_type']=='opening':
                lot = m.get('lot')
                result = t.command('open_stock', dict(item_id=item, location_id=loc, quantity=qty, source_ref=tag,
                    lot_number=lot, expiry_date=lots[lot]['expiry_date'] if lot else None))
                if lot:
                    lot_ids[lot] = result['lot_id']
            if m['movement_type']=='receipt':
                if not m['purchase']:
                    stock.receive(conn, item, qty, tag, tag, location_id=loc, received_on=m['received_on'])
                    continue
                line, allocation, demand = purchases[m['purchase']]
                r = t.command('receive_delivery', dict(delivery_ref=tag, received_on=m['received_on'], lines=[
                    dict(po_line_id=line, item_id=item, location_id=loc, quantity=qty, allocations=[
                        dict(purchase_allocation_id=allocation, demand_line_id=demand, quantity=qty)])]))
                reservations[m['reservation']] = r['lines'][0]['reservations'][0]['reservation_id']
        for lot, info in lots.items():
            for event in info['hold_events']:
                operation = stock.hold_lot if event=='hold' else stock.release_hold
                operation(conn, lot_ids[lot], 'Inspection', lot+'-'+event)
        for r in f['reservations']:
            key, demand = r['id'], demands[r['order']]
            if key not in reservations:
                result = t.command('reserve', dict(item_id=items[r['sku']], quantity=r['quantity'],
                    order_ref=demand['external_key'], demand_line_id=demand['id'], location_id=sites[r['location']],
                    as_of=r.get('as_of', f['as_of'])))
                t.assertEqual(result['reserved'], r['quantity'])
                if r.get('lot'):
                    t.assertEqual(result['allocations'], [dict(lot_id=lot_ids[r['lot']], quantity=r['quantity'])])
                reservations[key] = result['reservation_id']
            if r['status']=='released':
                t.command('release_reservation', dict(reservation_id=reservations[key]))
        for s in f['shipments']:
            order = next(r['order'] for r in f['reservations'] if r['id']==s['reservation'])
            sid = t.command('create_shipment', dict(shipment_number=s['id'],
                order_ref=demands[order]['order_ref']))['shipment_id']
            t.command('add_shipment_line', dict(shipment_id=sid, reservation_id=reservations[s['reservation']],
                                                 quantity=s['quantity']))
            if s['status']=='dispatched':
                t.command('dispatch', dict(shipment_id=sid, carrier='Fixture carrier',
                                           tracking_ref=s['id'], as_of=s['dispatched_on']))
        for index, m in enumerate(f['movements']):
            item, loc = items[m['sku']], sites[m['location']]
            tag = 'movement-'+str(index)
            if m['movement_type']=='adjustment':
                stock.count_stock(conn, item, m['counted'], 'Count sheet', tag, location_id=loc)
            if m['movement_type']=='write_off':
                stock.write_off(conn, item, -m['quantity'], m['reason'], tag, location_id=loc)
        actual = conn.execute('SELECT item_id,location_id,on_hand,reserved FROM logistics.stock_levels').fetchall()
        expected = {}
        for m in f['movements']:
            key = items[m['sku']], sites[m['location']]
            expected.setdefault(key, [0,0])[0] += m['quantity']
        for r in f['reservations']:
            if r['status']=='active':
                expected[items[r['sku']], sites[r['location']]][1] += r['quantity']-r['quantity_shipped']
        t.assertEqual({(r['item_id'], r['location_id']): [r['on_hand'], r['reserved']] for r in actual}, expected)
        print('Fixture verified', len(actual), 'item/site balances', flush=True)
    return url


def run(t, path):
    data = Path(__file__).with_name('holdout.json').read_bytes()
    t.assertEqual(sha256(data).hexdigest(), LOCK)
    doc = json.loads(data)
    url = seed(t, doc['fixture'])
    if path:
        evaluate(t, path, doc, url)
    else:
        verify_events(t, doc, url)


class Events:
    def __init__(self, test, url):
        self.test, self.url = test, url
        self.client = test.owner
        self.original = None

    def apply(self, event):
        t = self.test
        changes = event.get('set', {})
        if 'actor' in changes:
            t.assertEqual(changes, {'actor': 'actor-B', 'owner': False})
            self.client = t.stranger
        if 'mappings_current' in changes:
            # Stale mappings are not possible via the ordinary UI. Inject a missing
            # mapped field in this disposable installation only, then restore it.
            with psycopg.connect(self.url) as conn:
                if not changes['mappings_current']:
                    self.original, = conn.execute("""SELECT bindings_json FROM core.nerd_installations
                        WHERE nerd_id='logistics'""").fetchone()
                    invalid = json.loads(self.original)
                    invalid['item']['fields']['sku'] = 'removed_test_field'
                    value = json.dumps(invalid)
                else:
                    value = self.original
                cur = conn.execute("UPDATE core.nerd_installations SET bindings_json=%s WHERE nerd_id='logistics'",
                                   (value,))
                t.assertEqual(cur.rowcount, 1)
        if 'logistics_enabled' in changes:
            if changes['logistics_enabled']:
                t.enable()
            else:
                t.response(t.owner.post(t.base+'/nerds/logistics/disable', json={'confirm': True}))


def snapshot(url):
    """Hash every committed core and Logistics table, without exporting private row content."""
    result = {}
    with psycopg.connect(url) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        for schema, table in conn.execute("""SELECT schemaname, tablename FROM pg_tables
              WHERE schemaname IN ('core','logistics') ORDER BY 1,2""").fetchall():
            query = sql.SQL('SELECT to_jsonb(t)::text FROM {}.{} t ORDER BY 1').format(
                sql.Identifier(schema), sql.Identifier(table))
            result[f'{schema}.{table}'] = sha256(json.dumps(conn.execute(query).fetchall()).encode()).hexdigest()
    return result


def verify_events(t, doc, url):
    from umbrella import local_ai
    for case in doc['cases']:
        events = Events(t, url)
        for event in case.get('events', []):
            events.apply(event)
            changes = event.get('set', {})
            if not changes:
                continue
            # Setup-only probe. No holdout question or model call.
            with patch.object(local_ai, 'Inference', side_effect=AssertionError('Unexpected inference')):
                result = events.client.post(t.path, json={'question': 'Harness readiness probe', 'context': 'invalid'})
            expected = 200 if changes.get('logistics_enabled') else 404 if 'actor' in changes else 409
            t.assertEqual(result.status_code, expected, result.text)
            print('Event readiness', event, result.status_code, result.json().get('detail', ''))
    print('Snapshot tables', len(snapshot(url)))


def revision():
    names = [ROOT/'local_ai/application.sha256', ROOT/'local_ai/mlx/runtime.sha256', Path(__file__),
             ROOT/'scripts/test_local_ai.py', ROOT/'operations_nerd/frontend_app/logistics.js']
    names.extend((ROOT/'operations_nerd/umbrella').glob('*.py'))
    names.extend((ROOT/'operations_nerd/modules/logistics').glob('*.py'))
    return {str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in sorted(names)}


def evaluate(t, path, doc, url):
    from umbrella import local_ai, inventory_ai, inventory_reports
    local_ai.verify_files()
    hashes = revision()
    cases = doc['cases']
    t.assertEqual((len({c['id'] for c in cases}), sum(len(c['turns']) for c in cases)), (22,69))
    # Re-enabling creates a new installation epoch. Run that case last.
    cases = sorted(cases, key=lambda c: any('logistics_enabled' in e.get('set', {}) for e in c.get('events', [])))
    select, calculate = local_ai.Inference.select, inventory_reports.calculate
    decisions, reads = [], []

    async def traced(worker, raw):
        value = await select(worker, raw)
        decisions.append(value)
        return value

    def traced_query(conn, plan, *args):
        mode = conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only']
        t.assertEqual(mode, 'on')
        reads.append({'metric': plan.metric, 'read_only': mode})
        return calculate(conn, plan, *args)

    first = snapshot(url)
    turns = []
    fixed_day = date.fromisoformat(doc['fixture']['as_of'])
    with path.open('x') as out, patch.object(local_ai.Inference, 'select', traced), \
            patch.object(inventory_reports, 'calculate', traced_query), \
            patch.object(inventory_ai, 'report_date', return_value=fixed_day):
        def write(**row):
            print(json.dumps(row, sort_keys=True, ensure_ascii=False), file=out, flush=True)
        write(lock=LOCK, files=hashes, model=local_ai.MODEL, worker=local_ai.LOCK, tables=len(first),
              report_date=str(fixed_day), started=datetime.now(timezone.utc).isoformat())
        for case in cases:
            events = Events(t, url)
            context = None
            t.assertEqual(snapshot(url), first)
            for index, question in enumerate(case['turns'], 1):
                for event in case.get('events', []):
                    if event['before_turn']==index:
                        events.apply(event)
                        if event.get('clear_chat'):
                            context = None
                before = snapshot(url)
                reads.clear()
                decisions.clear()
                start = monotonic()
                response = events.client.post(t.path, json=dict(question=question, context=context))
                ms = round((monotonic()-start)*1000)
                after = snapshot(url)
                changed = sorted(k for k in before.keys() | after.keys() if before.get(k)!=after.get(k))
                result = response.json()
                incoming = bool(context)
                context = result.pop('context', None) if response.status_code==200 else None
                write(case=case['id'], turn=index, status=response.status_code, result=result, decisions=decisions,
                      report_queries=reads, had_context=incoming, kept_context=bool(context), changed=changed, ms=ms)
                t.assertFalse(changed)
                turns.append(response.status_code)
                print(case['id'], index, response.status_code, ms, flush=True)
        t.assertEqual(revision(), hashes)
        t.assertEqual(len(turns),69)
        write(turns=len(turns), finished=datetime.now(timezone.utc).isoformat(), files_unchanged=True)
        t.assertTrue(all(code in (200, 403, 404, 409) for code in turns))
