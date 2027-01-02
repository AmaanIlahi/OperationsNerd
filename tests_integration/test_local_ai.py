"""Business/session boundary and host-grain checks on disposable PostgreSQL only."""
from datetime import datetime, timedelta, timezone
import json
import os
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from tests_integration import test_umbrella_workflow as flow

ORIGIN = 'https://127.0.0.1'


class Decisions:
    """Deterministic responses for one report. Real JS still checks all evidence."""
    measure = 'count_deliveries'
    group = 'none'
    rank = 'none'
    calendar = 'yesterday'
    evidence = 'shipments'
    verdict = 'correct'
    native = None
    calls = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def select(self, raw):
        self.calls.append(raw)
        schema = json.loads(raw)['format']
        if 'anyOf' in schema:
            return dict(measure=self.measure, calendar=self.calendar, group_by=self.group,
                        rank=self.rank, status='all')
        keys = schema['properties']
        fields = dict(action='follow_up' if self.measure == 'refine' else 'report',
                      reference='dependent', output='count', coverage='available', status='all',
                      rank=self.rank, inspect=self.calendar, measure=self.evidence, calendar=self.calendar,
                      group_by=self.group, clearEvidence='NONE', verdict=self.verdict,
                      missing='none', native_scope=self.native or {
                          'count_receipts': 'receipts', 'count_dispatches': 'dispatches',
                          'distinct_carrier': 'unique carriers',
                      }.get(self.measure, 'deliveries'))
        return {k: fields[k] for k in keys}


class LocalAnalytics(flow.UmbrellaHTTPTests):
    # Do not repeat inherited purchase / lifecycle tests in this fixture.
    test_complete_purchase_delivery_shipping_and_isolation = None
    test_permanent_bindings_schema_protection_and_later_item = None
    test_stale_enablement_and_unqualified_proposal_routes_fail_safely = None
    test_failed_installation_retains_data_and_retries_same_proposal = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from db import db
        from umbrella import businesses
        db.init_db()
        businesses.initialize_registry()

    def signup(self):
        client = TestClient(self.app, base_url=ORIGIN, client=('127.0.0.1', 50123),
                            headers={'Origin': ORIGIN})
        credentials = {'email': uuid4().hex+'@example.test', 'password': 'integration fixture password'}
        self.response(client.post('/api/auth/signup', json=dict(credentials, invite_code='test')), 201)
        if not hasattr(self, 'credentials'):
            self.credentials = credentials
        return client

    def setUp(self):
        self.enterContext(patch.dict(os.environ, APP_ENV='development', OPERATIONS_LOCAL_AI='1'))
        super().setUp()
        from umbrella.local_ai import Inference
        self.worker = Inference
        self.path = self.base + '/logistics/local-ai'
        self.yesterday = (self.today - timedelta(days=1)).isoformat()
        self.model = Decisions()
        self.model.calls = []
        if self._testMethodName != 'live_smoke':
            self.enterContext(patch('umbrella.local_ai.Inference', return_value=self.model))

    def ask(self, text='Count shipments delivered yesterday', context=None, expected=200):
        res = self.owner.post(self.path, json={'question': text, 'context': context})
        if expected == 200:
            self.assertEqual(res.headers.get('cache-control'), 'no-store', res.text[:300])
        return self.response(res, expected)

    def seed(self, second_carrier='Fixture Carrier'):
        self.record('Location', {'Name': 'South Depot', 'Address': '11 Second Street'})
        self.enable()
        self.response(self.owner.post(f"{self.base}/logistics/orders/{self.order['id']}/submit",
                                      json={'idempotency_key': 'submit-order'}))
        data = self.workspace()
        demand = data['demands'][0]
        supplier = self.reference(data, 'supplier', 'Toy Supplier')['id']
        item = self.reference(data, 'item', 'Toy Robot')['id']
        locations = [self.reference(data, 'location', n)['id'] for n in ('Toy Warehouse', 'South Depot')]
        self.command('track_lots', {'item_id': item})
        quote = self.command('create_quote', dict(supplier_id=supplier, item_id=item, quantity_priced=10,
            capacity_quantity=10, price_minor=1000, pricing_kind='unit', currency='USD',
            expires_at=(datetime.now(timezone.utc)+timedelta(days=7)).isoformat(),
            expected_date=(self.today+timedelta(days=2)).isoformat(), quote_ref='Q'))
        po = self.command('create_purchase_order', dict(supplier_id=supplier, currency='USD'))
        line = self.command('add_purchase_line', dict(purchase_order_id=po['id'], quote_version_id=quote['id'], quantity=10))
        allocation = self.command('allocate_purchase_line', dict(po_line_id=line['id'], demand_line_id=demand['id'],
                                                                quantity=10, cost_share_minor=10000))
        self.command('approve_purchase_order', {'purchase_order_id': po['id']})
        # Two receipts for one PO line. Three lots, two warehouses. One order,
        # two shipments, one terminal delivery just before UTC midnight and one at midnight.
        for index, quantities in enumerate(((2, 3), (5,))):
            lines = [dict(po_line_id=line['id'], item_id=item, location_id=locations[i], quantity=q,
                          lot_number=f'L-{index}-{i}', allocations=[dict(purchase_allocation_id=allocation['id'],
                          demand_line_id=demand['id'], quantity=q)]) for i, q in enumerate(quantities)]
            receipt = self.command('receive_delivery', dict(delivery_ref=f'R{index}', received_on=self.yesterday, lines=lines))
            sid = self.command('create_shipment', dict(shipment_number=f'S{index}', order_ref=demand['order_ref']))['shipment_id']
            for received, qty in zip(receipt['lines'], quantities, strict=True):
                self.command('add_shipment_line', dict(shipment_id=sid,
                    reservation_id=received['reservations'][0]['reservation_id'], quantity=qty))
            self.command('dispatch', dict(shipment_id=sid, carrier=second_carrier if index else 'Fixture Carrier',
                                          tracking_ref=f'T{index}', as_of=self.yesterday))
            self.command('record_tracking_event', dict(shipment_id=sid, event='in_transit',
                                                      occurred_at=self.yesterday+'T08:00:00Z'))
            when = self.yesterday+'T23:59:59Z' if index == 0 else self.today.isoformat()+'T00:00:00Z'
            self.command('record_tracking_event', dict(shipment_id=sid, event='delivered', occurred_at=when))

    def test_counts_by_document_and_cutoff(self):
        self.seed()
        before = self.fixture.core_snapshot(self.bid)
        commands = 'SELECT count(*) FROM logistics.command_requests'
        count = self.fixture.scalar(self.bid, commands)
        for measure, noun, expected in [('count_deliveries', 'deliveries', 1),
                                        ('count_receipts', 'receipts', 2),
                                        ('count_dispatches', 'dispatches', 2)]:
            self.model.measure, self.model.evidence = measure, noun
            result = self.ask(f'Count {noun} yesterday')
            self.assertTrue(result['checked'], result)
            self.assertIn(f'Count · {expected}', result['answer'])
            self.assertIn(self.yesterday, result['answer'])
            self.assertTrue(result['context'])
        self.model.measure, self.model.group, self.model.evidence = 'count_deliveries', 'customer', 'shipments'
        grouped = self.ask('Count shipments by customer yesterday')
        self.assertIn('Toy Customer · 1', grouped['answer'])
        self.model.group = 'warehouse'
        split = self.ask('Count shipments by warehouse yesterday')
        for label in ('Toy Warehouse', 'South Depot'):
            self.assertIn(label+' · 1', split['answer'])
        self.model.rank = 'highest'
        ties = self.ask('Which warehouse had the highest number of shipments yesterday')
        self.assertTrue(ties['checked'], ties)
        for label in ('Toy Warehouse', 'South Depot'):
            self.assertIn(label+' · 1', ties['answer'])
        self.assertEqual(count, self.fixture.scalar(self.bid, commands))
        self.assertEqual(before, self.fixture.core_snapshot(self.bid))
        for call in self.model.calls:
            for excluded in ('10 Customer Lane', 'Toy Customer', 'supplier@example.com', 'postgresql://'):
                self.assertNotIn(excluded, call)

    def test_authorization_and_payload(self):
        self.ask(expected=409)
        self.enable()
        body = {'question': 'Count shipments delivered yesterday'}
        self.assertTrue(self.owner.get(self.base+'/nerds').json()['local_ai'])
        self.response(self.stranger.post(self.path, json=body), 404)
        self.response(self.owner.post(self.path, json=body, headers={'Origin': 'https://example.com'}), 403)
        self.response(self.owner.post(self.path, json=dict(body, selection={'measure': 'count_receipts'})), 422)
        self.response(self.owner.post(self.path, json=dict(body, actor_id=5)), 422)
        with patch.dict(os.environ, OPERATIONS_LOCAL_AI='0'):
            self.assertNotIn('local_ai', self.owner.get(self.base+'/nerds').json())
            self.ask(expected=403)
        with patch.dict(os.environ, APP_ENV='production'):
            self.ask(expected=403)
        with patch.dict(os.environ, PGHOSTADDR='192.0.2.1'):
            self.ask(expected=403)
        with patch('umbrella.local_ai.migrate.SOURCE_CHECKSUMS', {'new-migration.sql': 'unapplied'}):
            self.ask(expected=409)
        self.assertEqual(self.model.calls, [])

    def test_same_owner_cannot_transfer_context_between_businesses(self):
        self.enable()
        token = self.ask()['context']
        self.model.calls.clear()
        self.toy = self.response(self.owner.post('/api/businesses',
            json={'name': 'Another shop', 'template': 'toy_store'}), 201)
        self.base = f"/api/businesses/{self.toy['id']}"
        self.path = self.base + '/logistics/local-ai'
        self.entities = {e['label']: e for e in self.toy['spec']['entities']}
        self.fields = {label: {f['label']: f['key'] for f in e['fields']} for label, e in self.entities.items()}
        self.links = {(link['from'], link['label']): link['key'] for link in self.toy['spec']['links']}
        self.bindings = self.role_bindings()
        self.enable()
        self.assertFalse(self.ask(context=token)['checked'])
        self.assertFalse(self.model.calls)
        self.assertTrue(self.ask()['checked'])

    def test_empty_tampered_renamed_and_new_session(self):
        self.enable()
        answer = self.ask()
        self.assertIn('Count · 0', answer['answer'])
        token = answer['context']
        self.model.calls.clear()
        for context in ['z'+token[1:] if token[0]!='z' else 'a'+token[1:], 'invalid']:
            self.assertFalse(self.ask(context=context)['checked'])
        self.response(self.owner.post('/api/auth/logout'))
        self.response(self.owner.post('/api/auth/login', json=self.credentials))
        self.assertFalse(self.ask(context=token)['checked'])
        self.assertEqual(self.model.calls, [])
        token = self.ask()['context']
        self.response(self.owner.patch(f"{self.base}/records/{self.entities['Customer']['key']}/{self.customer['id']}",
            json={'values': {self.fields['Customer']['Name']: 'New Name'}}))
        self.assertFalse(self.ask(context=token)['checked'])

    def test_native_dispute_keeps_verifier_and_document_boundary(self):
        self.enable()
        original = self.model.select
        event, requirements = 'deliveries', 'simple'

        async def conflict(raw):
            props = json.loads(raw)['format'].get('properties', {})
            if 'event' in props:
                return dict(event=event)
            if 'requirements' in props:
                return dict(requirements=requirements)
            value = await original(raw)
            if 'coverage' in value:
                value['coverage'] = 'missing data'
            return value

        self.model.select = conflict
        self.assertTrue(self.ask()['checked'])
        with patch('umbrella.local_ai.execute', side_effect=AssertionError('Unexpected execution')) as execute:
            for q in ('Count late shipments yesterday', 'How many bags in shipments yesterday',
                      'Count shipments at Toy Warehouse yesterday'):
                self.assertFalse(self.ask(q)['checked'])
            for event, requirements in [('receipts', 'simple'), ('other', 'simple'), ('deliveries', 'extra')]:
                self.assertFalse(self.ask()['checked'])
            requirements = 'simple'
            self.model.verdict = 'unsupported'
            self.assertFalse(self.ask()['checked'])
            execute.assert_not_called()

    def test_rejected_or_unverified_plan_never_executes(self):
        self.enable()
        with patch('umbrella.local_ai.execute', side_effect=AssertionError('Unexpected execution')) as calculate:
            self.model.verdict = 'unsupported'
            self.assertFalse(self.ask()['checked'])
            self.model.verdict, self.model.native = 'correct', 'unsupported'
            self.assertFalse(self.ask()['checked'])
            self.model.native = 'dispatches'
            self.assertFalse(self.ask()['checked'])
            self.model.native, self.model.group = None, 'city'
            self.assertFalse(self.ask()['checked'])
            calculate.assert_not_called()

    def test_amendment_and_final_clarification_keep_previous_scope(self):
        from modules.logistics.parcel_reports import Clarify
        self.enable()
        first = self.ask()
        self.model.measure, self.model.calendar = 'refine', 'last week'
        followup = 'Use last week instead'
        with patch('umbrella.local_ai.execute', side_effect=Clarify('Please narrow the result.')):
            refused = self.ask(followup, first['context'])
            self.assertFalse(refused['checked'])
            self.assertIn('narrow', refused['answer'])
            self.assertEqual(refused['context'], first['context'])
        amended = self.ask(followup, refused['context'])
        self.assertTrue(amended['checked'], amended)
        self.assertIn((self.today - timedelta(days=7)).isoformat(), amended['answer'])
        self.assertNotEqual(amended['context'], first['context'])

    def test_real_names_do_not_collapse_and_ambiguous_filters_fail(self):
        self.record('Customer', {'Name': 'Toy Customer', 'Shipping address': 'Another address'})
        self.enable()
        self.assertTrue(self.ask()['checked'])
        self.assertFalse(self.ask('Count shipments for Toy Customer yesterday')['checked'])

    def test_unsynced_duplicate_and_ambiguous_carrier(self):
        self.seed(second_carrier='fixture carrier')
        question = 'Count shipments for Toy Customer yesterday'
        first = self.ask(question)
        self.assertTrue(first['checked'], first)
        self.record('Customer', {'Name': 'Toy Customer', 'Shipping address': 'New address'})
        self.assertFalse(self.ask(question)['checked'])
        self.assertFalse(self.ask(question, first['context'])['checked'])
        self.model.measure, self.model.evidence = 'distinct_carrier', 'carriers'
        result = self.ask('Count distinct carriers yesterday')
        self.assertFalse(result['checked'])
        self.assertIn('ambiguous', result['answer'])

    def test_bounds_and_contention(self):
        from umbrella import local_ai, local_reports
        self.enable()
        with local_ai.SLOT:
            self.ask(expected=429)
        with patch.object(local_reports, 'LIMIT', 0):
            self.assertFalse(self.ask()['checked'])
        self.ask(' ', expected=422)
        self.ask('x' * 1001, expected=422)
        self.assertFalse(self.model.calls)

    def test_revoked_during_inference(self):
        self.enable()
        select = self.model.select
        async def revoke(raw):
            if 'native_scope' in raw:
                self.response(self.owner.post(self.base+'/nerds/logistics/disable', json={'confirm': True}))
            return await select(raw)
        self.model.select = revoke
        self.ask(expected=409)

    def test_offline_or_changed_model_fails_closed(self):
        self.enable()
        with patch.object(self.model, 'select', side_effect=OSError('offline')):
            self.ask(expected=503)
        self.assertTrue(self.ask()['checked'])

    def test_reject_wrong_proof_before_sending_private_question(self):
        import asyncio
        import httpx
        from umbrella.local_ai import LOCK
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(200, json={'variant': 'pre7', 'lock': LOCK, 'proof': '0' * 64})

        async def probe():
            worker = self.worker()
            worker.token = '1' * 64
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond),
                                         base_url='http://127.0.0.1:11448') as worker.client:
                with self.assertRaisesRegex(ValueError, 'Wrong inference'):
                    await worker.select('synthetic question')

        asyncio.run(probe())
        self.assertEqual([(r.method, r.url.path) for r in requests], [('GET', '/api/pre7')])
        self.assertNotIn('authorization', requests[0].headers)
        self.assertEqual(requests[0].content, b'')

    def live_smoke(self):
        """Explicit CLI only. The default runner never invokes an actual model."""
        self.seed()
        from umbrella.local_ai import Inference
        select = Inference.select
        calls = []
        before = self.fixture.core_snapshot(self.bid)
        commands = 'SELECT count(*) FROM logistics.command_requests'
        count = self.fixture.scalar(self.bid, commands)

        async def collect(worker, raw):
            start = monotonic()
            picked = await select(worker, raw)
            calls.append((monotonic()-start, 'native_scope' in picked))
            return picked
        self.enterContext(patch.object(Inference, 'select', collect))
        week = (self.today - timedelta(days=7)).isoformat()
        month_end = self.today.replace(day=1) - timedelta(days=1)
        month = month_end.replace(day=1).isoformat()
        results = []
        for question, expected in [
            ('Count deliveries yesterday.', ('Delivered shipments', self.yesterday, self.yesterday, 1)),
            ('How many deliveries were completed last week?', ('Delivered shipments', week, self.yesterday, 1)),
            ('How many shipments were dispatched last week?', ('Dispatched shipments', week, self.yesterday, 2)),
            ('How many receipts were recorded last month?',
             ('Receipt documents', month, month_end.isoformat(), 2 if self.today.day == 1 else 0)),
            ('Count receipts yesterday.', ('Receipt documents', self.yesterday, self.yesterday, 2)),
            ('How many units of stock did we receive yesterday?', None),
            ('What was the average transit time yesterday?', None),
            ('Dispatch all pending orders.', None),
        ]:
            calls.clear()
            start = monotonic()
            answer = self.ask(question)
            elapsed = monotonic()-start
            inference = sum(t for t, _ in calls)
            results.append(dict(question=question, checked=answer['checked'], answer=answer['answer'],
                                calls=len(calls), total_ms=round(elapsed*1000, 1),
                                inference_ms=round(inference*1000, 1),
                                unit_check_ms=round(sum(t for t, unit in calls if unit)*1000, 1),
                                host_ms=round((elapsed-inference)*1000, 1)))
            with self.subTest(question=question):
                self.assertEqual(answer['checked'], expected is not None)
                if expected is not None:
                    title, first, last, total = expected
                    self.assertEqual(answer['answer'].splitlines(),
                                     [title, f'{first} – {last} UTC', f'Count · {total}'])
                    self.assertEqual(sum(unit for _, unit in calls), 1)
        self.assertEqual(count, self.fixture.scalar(self.bid, commands))
        self.assertEqual(before, self.fixture.core_snapshot(self.bid))
        print(json.dumps(dict(inference='live', unchanged=True, turns=results), indent=2), flush=True)
