"""Owner API against a disposable, mapped business. Only live_smoke uses Apple MLX."""
import json
import os
import unittest
from unittest.mock import patch

from scripts.inventory74.fixture import seed
from tests_integration import test_local_ai as base


class Decisions(base.Decisions):
    intent = 'balance'
    review = None
    purpose = 'instructions'
    operation = None
    limitation = 'none'
    location_filter = 'unspecified'
    sites = 'keep'
    unit = 'DEFAULT'
    basis = 'invalid'
    comparison = 'invalid'
    access = 'local'
    need = 'records'
    site = 'current'
    return_to = 'other'
    workflow = 'track_lots'

    def __init__(self):
        self.calls = []

    async def select(self, raw):
        self.calls.append(raw)
        keys = json.loads(raw)['format']['properties']
        if 'operation' in keys:
            return {'operation': self.operation or self.workflow}
        if 'metric' in keys:
            return {'metric': self.review or ('balance' if self.intent == 'follow_up' else self.intent)}
        return {key: getattr(self, key) for key in keys}


@unittest.skipUnless(base.flow.ADMIN_URL, 'Requires the disposable PostgreSQL runner')
class InventoryTests(unittest.TestCase):
    workbook = None

    @classmethod
    def setUpClass(cls):
        base.LocalAnalytics.setUpClass()
        cls.addClassCleanup(base.LocalAnalytics.tearDownClass)

    def setUp(self):
        self.local = base.LocalAnalytics('live_smoke')
        self.addCleanup(self.local.doCleanups)
        self.local.setUp()
        self.addCleanup(self.local.tearDown)
        self.local.path = self.local.base + '/logistics/inventory/local-ai'
        self.enterContext(patch.dict(os.environ, OPERATIONS_INVENTORY_AI='1'))
        self.model = Decisions()
        if self._testMethodName != 'live_smoke':
            self.enterContext(patch('umbrella.local_ai.Inference', return_value=self.model))

    def seed_inventory(self):
        return seed(self.local)

    def ask(self, text='How much of ROBOT-001 is available?', context=None, expected=200):
        return self.local.ask(text, context, expected)

    def read_report(self, metric, text):
        self.model.intent = metric
        result = self.ask(text)
        self.assertTrue(result['checked'], result)
        self.assertEqual(result['kind'], 'report')
        return result['answer']

    def test_reference_results(self):
        self.seed_inventory()
        t = self.local
        before = t.fixture.core_snapshot(t.bid)
        count = 'SELECT count(*) FROM logistics.command_requests'
        initial = t.fixture.scalar(t.bid, count)
        # Independent expectations from physical event quantities in fixture.py
        checks = {
            'balance': ('Toy Warehouse · On hand 23 · Reserved 4 · Available 19 · Usable 13',
                        'South Depot · On hand 8 · Reserved 0 · Available 8 · Usable 8',
                        'Total · On hand 31 · Reserved 4 · Available 27 · Usable 21'),
            'ledger': ('Opening 18 · Received 7 · Shipped 3 · Count adjustments +2 · Written off 1 · '
                       'Expected 23 · On hand 23 · Difference +0',
                       'Opening 6 · Received 2 · Shipped 0 · Count adjustments +0 · Written off 0 · Expected 8'),
            'lots': ('EXPIRED · Expiry', 'expired · On hand 2', 'held · On hand 4', 'On hand 4 · Unreserved 0',
                     'SOUTH · Expiry unknown', f'TODAY · Expiry {t.today} · no hold · On hand 5'),
            'purchases': ('Ordered 10 · Received 7 · Outstanding 3', 'Total outstanding on approved purchases · 3'),
            'overdue': ('No overdue demand with a known due date',),
            'demand': ('Ordered 10 · Shipped 3 · Reserved 4 · Approved inbound 3 · Uncovered 0',),
            'timing': ('Toy Supplier', 'On time 7 of 7 known · Late 0', 'Unknown date 2'),
        }
        for metric, expected in checks.items():
            with self.subTest(metric=metric):
                answer = self.read_report(metric, f'Show {metric} for Toy Robot')
                for fragment in expected:
                    self.assertIn(fragment, answer)
        for raw in self.model.calls:
            for private in ('10 Customer Lane', 'Toy Customer', 'Toy Supplier', 'supplier@example.com',
                            'PO-LOT', 'Toy Warehouse', 'South Depot', 'postgresql://'):
                self.assertNotIn(private, raw)
        self.assertEqual(before, t.fixture.core_snapshot(t.bid))
        self.assertEqual(initial, t.fixture.scalar(t.bid, count))

    def test_edge_arithmetic(self):
        from tests_integration.test_inventory_arithmetic import exercise
        exercise(self)

    def test_owner_boundary_and_opt_in(self):
        from umbrella import local_ai
        t = self.local
        self.ask(expected=409)
        t.enable()
        body = {'question': 'Check stock'}
        self.assertTrue(t.owner.get(t.base+'/nerds').json()['inventory_ai'])
        t.response(t.stranger.post(t.path, json=body), 404)
        t.response(t.owner.post(t.path, json=body, headers={'Origin': 'https://example.com'}), 403)
        t.response(t.owner.post(t.path, json=dict(body, plan={'item': 1})), 422)
        self.ask(' ', expected=422)
        with patch.dict(os.environ, OPERATIONS_INVENTORY_AI='0'):
            flags = t.owner.get(t.base+'/nerds').json()
            self.assertNotIn('inventory_ai', flags)
            self.assertTrue(flags['local_ai'])
            self.ask(expected=403)
        for flags in (dict(OPERATIONS_LOCAL_AI='0'), dict(APP_ENV='production'),
                      dict(PGHOSTADDR='192.0.2.1')):
            with patch.dict(os.environ, **flags):
                self.ask(expected=403)
        with local_ai.SLOT:
            self.ask(expected=429)
        self.assertFalse(self.model.calls)

    def test_safe_retry_and_read_only_guidance(self):
        from umbrella.inventory_guide import GUIDE
        self.local.enable()
        self.model.intent = 'guide'
        with patch('umbrella.inventory_ai.execute') as execute:
            for key, (description, text) in GUIDE.items():
                self.model.workflow = key
                result = self.ask('How do I ' + description + '?')
                self.assertEqual(result['answer'], text)
                self.assertEqual(result['kind'], 'guide')
                self.assertFalse(result['checked'])
            self.model.workflow = 'release_reservation'
            self.model.purpose = 'perform_change'
            imperative = self.ask('Please release the outstanding reservation')
            self.assertEqual(imperative['kind'], 'refused')
            self.assertIn('No change was made', imperative['answer'])
            self.assertIn(GUIDE['release_reservation'][1], imperative['answer'])
            self.model.calls.clear()
            self.model.purpose = 'uncertain_save'
            result = self.ask('The page timed out. Did it save?')
            self.model.purpose = 'instructions'
            self.assertIn('Do not submit again', result['answer'])
            follow = self.ask('Would a new reference work?', result['context'])
            self.assertEqual(follow, result)
            self.assertTrue(self.model.calls)
            self.model.intent = 'action'
            t = self.local
            count = 'SELECT count(*) FROM logistics.command_requests'
            before = t.fixture.scalar(t.bid, count)
            original = t.fixture.core_snapshot(t.bid)
            for topic in GUIDE:
                self.model.workflow = topic
                refused = self.ask('Please ' + GUIDE[topic][0])
                self.assertEqual(refused['kind'], 'refused')
                self.assertFalse(refused['checked'])
                self.assertIn('No change was made', refused['answer'])
                self.assertIn(GUIDE[topic][1], refused['answer'])
            self.assertEqual(before, t.fixture.scalar(t.bid, count))
            self.assertEqual(original, t.fixture.core_snapshot(t.bid))
            self.model.intent = 'retry'
            self.assertIn('Do not submit again', self.ask('Is it in the system?')['answer'])
            execute.assert_not_called()

    def test_checked_followup_and_recovery(self):
        self.seed_inventory()
        first = self.ask('How many are available at Toy Warehouse?')
        self.assertIn('exact name or SKU', first['answer'])
        self.model.intent = 'follow_up'
        result = self.ask('ROBOT-001', first['context'])
        self.assertIn('Usable 13', result['answer'])
        self.assertNotIn('South Depot', result['answer'])
        self.model.review = 'unsupported'
        invalid = self.ask('Now at the other one', result['context'])
        self.assertEqual(result['context'], invalid['context'])
        self.assertFalse(invalid['checked'])
        self.model.review = None
        self.model.intent = 'guide'
        guide = self.ask('How to track lots?', invalid['context'])
        self.model.intent = 'follow_up'
        correction = self.ask('Sorry, use South Depot', guide['context'])
        self.assertIn('Usable 8', correction['answer'])
        self.assertNotIn('Toy Warehouse', correction['answer'])
        self.model.location_filter = 'all_sites'
        self.model.sites = 'all_sites'
        total = self.ask('All locations', correction['context'])
        self.assertIn('Total · On hand 31', total['answer'])
        self.model.calls.clear()
        self.assertIsNone(self.ask('More', total['context'])['context'])
        self.assertFalse(self.model.calls)

    def test_unmatched_ambiguous_or_stale_evidence(self):
        t = self.local
        t.record('Item', {'Name': 'Toy Robot', 'SKU': 'OTHER-001', 'Unit': 'pair'})
        t.enable()
        self.assertIn('ambiguous', self.ask('Stock of Toy Robot')['answer'])
        result = self.ask()
        self.assertTrue(result['checked'])
        t.record('Location', {'Name': 'East Dock', 'Address': 'Test'})
        self.model.calls.clear()
        self.assertIsNone(self.ask(context=result['context'])['context'])
        self.assertFalse(self.model.calls)
        with patch('umbrella.inventory_ai.execute') as execute:
            for question in ('ROBOT-001 OTHER-001', 'stock for ROBOT-001 at East Dock',
                             'ROBOT-001 for 120', 'ROBOT-001-X',
                             'ROBOT-001/B', 'ROBOT-001.1'):
                self.assertFalse(self.ask(question)['checked'], question)
            for limitation in ('unmatched','historical','conversion','extra'):
                self.model.limitation = limitation
                self.assertFalse(self.ask()['checked'])
            self.model.limitation = 'none'
            self.model.intent = 'lots'
            self.assertFalse(self.ask('ROBOT-001 in Toy Warehouse')['checked'])
            self.model.intent = 'balance'
            self.model.review = 'unsupported'
            self.assertFalse(self.ask()['checked'])
            self.model.review = 'invented'
            self.ask(expected=503)
            execute.assert_not_called()

    def test_restart_tamper_expiry_and_topic_isolation(self):
        from umbrella import local_ai
        t = self.local
        t.enable()
        token = self.ask()['context']
        self.model.calls.clear()
        with patch('umbrella.inventory_ai.MAX_AGE', -1):
            self.assertIsNone(self.ask(context=token)['context'])
        with patch.object(local_ai, 'SESSION_KEY', os.urandom(32)):
            self.assertIsNone(self.ask(context=token)['context'])
        self.assertIsNone(self.ask(context=token+'a')['context'])
        with patch.object(t, 'path', t.base+'/logistics/local-ai'):
            self.assertFalse(self.ask(context=token)['checked'])
        t.response(t.owner.post('/api/auth/logout'))
        t.response(t.owner.post('/api/auth/login', json=t.credentials))
        self.assertIsNone(self.ask(context=token)['context'])
        self.assertEqual(self.model.calls, [])

    def test_revoked_at_review(self):
        t = self.local
        t.enable()
        select = self.model.select

        async def revoke(raw):
            if 'metric' in json.loads(raw)['format']['properties']:
                t.response(t.owner.post(t.base+'/nerds/logistics/disable', json={'confirm': True}))
            return await select(raw)

        with patch.object(self.model, 'select', revoke), patch('umbrella.inventory_reports.calculate') as calculate:
            self.ask(expected=409)
            calculate.assert_not_called()

    def test_read_only_snapshot_and_malformed_decision(self):
        from umbrella import inventory_reports
        self.seed_inventory()
        calculate = inventory_reports.calculate

        def inspect(conn, *args):
            self.assertEqual(conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'], 'on')
            return calculate(conn, *args)

        with patch.object(inventory_reports, 'calculate', side_effect=inspect) as read:
            self.assertTrue(self.ask()['checked'])
            read.assert_called_once()
            with patch.object(self.model, 'select', return_value={'intent': 'balance', 'operation': 'dispatch'}):
                self.ask('Dispatch these items', expected=503)
            read.assert_called_once()

    def test_wrong_manual_operation_and_uncertain_save(self):
        self.seed_inventory()
        self.model.intent = 'guide'
        self.model.workflow = 'partial_shipment'
        self.model.operation = 'unknown'
        result = self.ask('Which form fields are required in Shipping?')
        self.assertEqual(result['kind'], 'clarify')
        self.assertNotIn('Dispatch shipment', result['answer'])
        self.model.operation = None
        result = self.ask('How can I ship a partial order?')
        self.assertIn('Dispatch shipment', result['answer'])
        self.model.purpose = 'perform_change'
        self.model.operation = 'unknown'
        scheduled = self.ask('Please order more stock next week')
        self.assertIn('read-only', scheduled['answer'])
        self.assertFalse(scheduled['checked'])
        self.model.purpose = 'uncertain_save'
        warning = self.ask('The form froze after saving.')
        self.assertIn('Outstanding purchases', warning['answer'])
        self.model.purpose = 'other_workspace'
        outside = self.ask('Look up a different business', warning['context'])
        self.assertIn('current business', outside['answer'])
        self.assertIn('Do not submit again', outside['answer'])
        self.model.purpose = 'instructions'
        self.model.intent = 'purchases'
        result = self.ask('Show approved purchases for Toy Robot', warning['context'])
        self.assertTrue(result['checked'], result)
        self.assertIn('Outstanding 3', result['answer'])
        self.assertIn('Do not submit again', result['answer'])
        self.assertEqual(warning['context'], result['context'])
        self.model.intent = 'action'
        self.model.workflow = 'receive_delivery'
        self.assertEqual(self.ask('Receive Toy Robot again', result['context']), warning)

    def test_location_grouping_and_outside_scope(self):
        self.seed_inventory()
        initial = self.ask('Toy Robot at Toy Warehouse')
        self.assertTrue(initial['checked'])
        self.assertNotIn('South Depot', initial['answer'])
        self.model.intent = 'follow_up'
        self.model.location_filter = 'all_sites'
        with patch('umbrella.inventory_reports.calculate') as calculate:
            self.assertFalse(self.ask('Every location', initial['context'])['checked'])
            self.model.sites = 'all_sites'
            self.model.location_filter = 'unspecified'
            self.assertFalse(self.ask('Keep the site', initial['context'])['checked'])
            calculate.assert_not_called()
        self.model.location_filter = 'all_sites'
        for question in ('By location', 'By site', 'Per warehouse'):
            result = self.ask(question, initial['context'])
            self.assertIn('South Depot', result['answer'])
            self.assertIn('Toy Warehouse', result['answer'])
        self.model.calls.clear()
        self.model.purpose = 'other_workspace'
        result = self.ask('Use another company', initial['context'])
        self.assertFalse(result['checked'])
        self.assertIn('current business', result['answer'])
        self.assertEqual(len(self.model.calls), 1)

    def test_extracted_evidence_must_bind_before_execution(self):
        self.seed_inventory()
        self.model.purpose = 'lookup'
        with patch('umbrella.inventory_reports.calculate') as calculate:
            self.model.unit = 'cartons'
            self.assertFalse(self.ask('How many cartons of Toy Robot?')['checked'])
            self.model.unit = 'DEFAULT'
            self.model.location_filter = 'named_site'
            self.assertFalse(self.ask('Stock of Toy Robot in the hill shed?')['checked'])
            self.model.location_filter = 'all_sites'
            self.assertFalse(self.ask('All depots but only Toy Warehouse for Toy Robot')['checked'])
            self.model.location_filter = 'unspecified'
            self.model.review = 'demand'
            self.assertFalse(self.ask()['checked'])
            calculate.assert_not_called()

    def test_site_reversal_needs_two_decisions(self):
        self.seed_inventory()
        first = self.ask('Toy Robot at Toy Warehouse')
        self.model.intent = 'follow_up'
        second = self.ask('South Depot', first['context'])
        self.model.site = 'earlier'
        with patch('umbrella.inventory_reports.calculate') as calculate:
            self.assertFalse(self.ask('Which one?', second['context'])['checked'])
            calculate.assert_not_called()
        self.model.return_to = 'earlier'
        result = self.ask('Go back to the preceding location', second['context'])
        self.assertIn('Toy Warehouse · On hand 23', result['answer'])
        self.assertNotIn('South Depot', result['answer'])

    def test_single_quantity_comparison(self):
        self.seed_inventory()
        self.model.purpose = 'lookup'
        for basis, expectation in [('physical', 'Difference +3'), ('available', 'Shortfall 1'),
                                   ('usable', 'Shortfall 7'), ('reserved', 'Shortfall 16')]:
            self.model.basis = self.model.comparison = basis
            result = self.ask(f'Compare {basis} ROBOT-001 at Toy Warehouse with 20')
            self.assertTrue(result['checked'], result)
            self.assertIn('Your figure 20', result['answer'])
            self.assertIn(expectation, result['answer'])
        self.assertNotIn('Your figure', self.ask('Show that balance', result['context'])['answer'])
        with patch('umbrella.inventory_reports.calculate') as calculate:
            for fragment in ('-3', '3.5', '4%', '2 or 7', '2026-12-01', 'REF/303', '1,000', '3:45'):
                result = self.ask('Compare ROBOT-001 with ' + fragment)
                self.assertFalse(result['checked'], fragment)
            self.model.comparison = 'physical'
            self.assertFalse(self.ask('Compare Toy Robot with 8')['checked'])
            self.model.basis = 'physical'
            self.model.unit = 'bags'
            self.assertFalse(self.ask('Compare Toy Robot on hand against 5 bags')['checked'])
            self.model.unit = 'DEFAULT'
            self.model.location_filter = 'named_site'
            self.assertFalse(self.ask('Compare Toy Robot at Lost Dock with 7')['checked'])
            self.model.location_filter = 'unspecified'
            self.model.limitation = 'extra'
            self.assertFalse(self.ask('Compare Toy Robot for one supplier with 6')['checked'])
            calculate.assert_not_called()

    def test_comparison_edges_and_plan_boundaries(self):
        from modules.logistics.parcel_reports import Clarify
        from umbrella.inventory_reports import Comparison, Plan
        for basis, total in [('physical', 31), ('available', 27), ('usable', 21), ('reserved', 4)]:
            for quantity in (0, total - 1, total, total + 1, 999999999):
                msg = Comparison(basis, quantity).describe([31, 4, 27, 21])
                self.assertIn(f'Difference {total - quantity:+} · Shortfall {max(0, quantity - total)} · '
                              f'Surplus {max(0, total - quantity)}.', msg)
        for invalid in (-1, 10**9, True, 0.5, '1'):
            with self.assertRaises(Clarify):
                Plan('balance', 1, comparison=Comparison('physical', invalid)).validate({})
        with self.assertRaises(Clarify):
            Plan('demand', 1, comparison=Comparison('available', 3)).validate({})

    def test_identifier_tokens_are_not_unit_candidates(self):
        self.seed_inventory()
        self.ask('ROBOT-001 in Toy Warehouse, how many cartons?')
        choices = [json.loads(call)['format']['properties']['unit']['enum'] for call in self.model.calls
                   if 'unit' in json.loads(call)['format']['properties']]
        self.assertEqual(choices, [['DEFAULT', 'in', 'how', 'many', 'cartons']])

    def test_capability_explanation_on_conflict_has_no_change_steps(self):
        self.local.enable()
        self.model.intent = 'guide'
        self.model.purpose = 'refine'
        self.model.workflow = 'track_lots'
        result = self.ask('Is this reversible?')
        self.assertIn('cannot be turned off', result['answer'])
        self.assertNotIn('choose Item', result['answer'])
        self.model.workflow = 'release_reservation'
        self.assertEqual(self.ask('And that reservation?')['kind'], 'clarify')

    def test_invalid_quantity_breaks_report_continuity(self):
        self.seed_inventory()
        token = self.ask()['context']
        self.assertTrue(token)
        self.model.intent = 'follow_up'
        self.model.purpose = 'lookup'
        with patch('umbrella.inventory_reports.calculate') as calculate:
            unsupported = self.ask('Would 123 units be enough?', token)
            self.assertIsNone(unsupported['context'])
            self.assertFalse(self.ask('Check again', unsupported['context'])['checked'])
            calculate.assert_not_called()

    def test_workflow_agreement_cannot_enable_a_command(self):
        self.local.enable()
        self.model.intent = 'guide'
        self.model.workflow = 'partial_shipment'
        self.model.operation = 'reserve_stock'
        self.assertNotIn('Dispatch shipment', self.ask('How do I set stock aside?')['answer'])
        self.model.operation = 'partial_shipment'
        self.model.purpose = 'lookup'
        self.assertNotIn('Dispatch shipment', self.ask('How much Toy Robot stock is reserved?')['answer'])
        for intent, purpose in [('action', 'lookup'), ('action', 'refine'), ('guide', 'refine')]:
            self.model.intent = intent
            self.model.purpose = purpose
            response = self.ask('And the reserved stock?')
            self.assertNotIn('Dispatch shipment', response['answer'])
            if intent == 'action':
                self.assertIn('No change was made', response['answer'])
        self.model.purpose = 'perform_change'
        blocked = self.ask('Ship part of the order')
        self.assertEqual(blocked['kind'], 'refused')
        self.assertIn('read-only', blocked['answer'])

    def test_real_context_on_permission_changes(self):
        from scripts.inventory74.evaluate import Events
        t = self.local
        self.seed_inventory()
        answer = self.ask()
        self.assertTrue(answer['checked'])
        token = answer['context']
        self.assertTrue(token)
        self.model.calls.clear()
        event = Events(t, t.fixture.business_url(t.bid))
        with patch('umbrella.inventory_reports.calculate') as calculate:
            body = dict(question='Check again', context=token)
            t.response(t.stranger.post(t.path, json=body), 404)
            for changes in [dict(mappings_current=False), dict(mappings_current=True, logistics_enabled=False)]:
                event.apply(dict(set=changes))
                denied = self.ask('Check again', token, expected=409)
                self.assertNotIn('Toy Robot', str(denied))
                self.assertNotIn('answer', denied)
            event.apply(dict(set=dict(logistics_enabled=True)))
            expired = self.ask('Check again', token)
            self.assertFalse(expired['checked'])
            self.assertIsNone(expired['context'])
            calculate.assert_not_called()
        self.assertFalse(self.model.calls)
        self.assertTrue(self.ask()['checked'])

    def test_same_login_separate_workspaces(self):
        t = self.local
        t.enable()
        token = self.ask()['context']
        self.model.calls.clear()
        t.toy = t.response(t.owner.post('/api/businesses',
            json={'name': 'Second store', 'template': 'toy_store'}), 201)
        t.base = f"/api/businesses/{t.toy['id']}"
        t.path = t.base + '/logistics/inventory/local-ai'
        t.entities = {e['label']: e for e in t.toy['spec']['entities']}
        t.fields = {label: {f['label']: f['key'] for f in e['fields']} for label, e in t.entities.items()}
        t.links = {(r['from'], r['label']): r['key'] for r in t.toy['spec']['links']}
        t.bindings = t.role_bindings()
        t.enable()
        result = self.ask('And at the same site?', token)
        self.assertFalse(result['checked'])
        self.assertIsNone(result['context'])
        self.assertFalse(self.model.calls)

    def live_smoke(self):
        from scripts.inventory74.development import evaluate
        self.seed_inventory()
        evaluate(self, self.workbook)
