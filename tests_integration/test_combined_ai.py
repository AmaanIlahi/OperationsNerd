"""Separate permission and result-grain tests for combined questions."""
import os
import unittest
from unittest.mock import patch

from scripts.combined78 import fixture
from tests_integration import test_local_ai as base
from tests_integration.test_hr_ai import Worker

QUESTION = 'For each customer give me yesterday’s delivered shipment count and their open invoice balance.'


@unittest.skipUnless(base.flow.ADMIN_URL, 'Requires disposable PostgreSQL')
class CombinedAI(unittest.TestCase):
    volumes = ()
    output = None

    @classmethod
    def setUpClass(cls):
        base.LocalAnalytics.setUpClass()
        cls.addClassCleanup(base.LocalAnalytics.tearDownClass)

    def setUp(self):
        self.enterContext(patch.dict(os.environ, fixture.FLAGS))
        t = self.t = base.LocalAnalytics('live_smoke')
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.addCleanup(t.tearDown)
        t.path = t.base + '/logistics/combined/local-ai'
        fixture.seed(t, self.volumes)
        self.worker = Worker()
        self.worker.task, self.worker.report = 'comparison', 'activity'
        self.worker.population = 'all'
        self.worker.match, self.worker.field = 'parallel', 'time'
        self.worker.measure = 'deliveries'
        if self._testMethodName != 'live_smoke':
            self.enterContext(patch('umbrella.local_ai.Inference', return_value=self.worker))

    def check_report(self, result):
        self.assertTrue(result['checked'], result)
        self.assertEqual(result['answer'].splitlines()[2:],
                         ['Atlas Glass · Delivered 0 · Open 9.97', 'Toy Customer · Delivered 1 · Open 96.64'])

    def test_customer_grain_and_edits(self):
        t = self.t
        before = fixture.snapshot(t)
        result = t.ask(QUESTION)
        self.check_report(result)
        token = result['context']
        self.worker.task = 'edit'
        for bad in ['Yesterday or last week?', '2024-02-30', 'Just the overdue ones yesterday',
                    'Yesterday for 3 customers', 'today instead', 'Last week for Atlas Glass']:
            self.assertEqual(t.ask(bad, token)['context'], token)
        self.assertFalse(t.ask('Last month', 'broken')['checked'])
        for depth in range(4):
            result = t.ask('Last week instead', token)
            self.check_report(result)
            token = result['context']
        self.assertFalse(t.ask('Last week', token)['checked'])
        self.assertEqual(before, fixture.snapshot(t))
        for text in ('Toy Customer', 'Atlas Glass', '96.64', 'CedarSecret79', 'postgresql://'):
            self.assertNotIn(text, str(self.worker.calls))

    def test_independent_access(self):
        t = self.t
        t.response(t.stranger.post(t.path, json={'question': QUESTION}), 404)
        t.response(t.owner.post(t.path, json={'question': QUESTION}, headers={'Origin':'https://example.org'}), 403)
        t.response(t.owner.post(t.path, json={'question': QUESTION, 'sql': 'SELECT 1'}), 422)
        for key in ('OPERATIONS_LOCAL_AI', 'OPERATIONS_COMBINED_AI', 'OPERATIONS_ACCOUNTING_AI', 'OPERATIONS_CRM_AI'):
            with patch.dict(os.environ, {key:'0'}):
                t.ask(QUESTION, expected=403)
                self.assertNotIn('combined_ai', t.owner.get(t.base+'/nerds').json())
        self.assertFalse(self.worker.calls)
        self.worker.report = 'settlement'
        with patch('umbrella.combined_ai.calculate') as calculate:
            self.assertFalse(t.ask(QUESTION)['checked'])
            calculate.assert_not_called()

    def test_revoke_during_generation(self):
        t = self.t
        self.worker.callback = lambda: t.response(t.owner.post(t.base+'/nerds/accounting/disable', json={'confirm':True}))
        with patch('umbrella.combined_ai.calculate') as calculate:
            t.ask(QUESTION, expected=409)
            self.assertNotIn('combined_ai', t.owner.get(t.base+'/nerds').json())
            calculate.assert_not_called()

    def test_logistics_disabled(self):
        t = self.t
        t.response(t.owner.post(t.base+'/nerds/logistics/disable', json={'confirm':True}))
        t.ask(QUESTION, expected=409)
        self.assertFalse(self.worker.calls)

    def test_consistent_snapshot_during_payment(self):
        from umbrella import accounting_reports
        t = self.t
        read = accounting_reports.open_documents
        doc = t.fixture.scalar(t.bid, "SELECT id FROM accounting.documents WHERE number='N-1'")

        def concurrent(conn, *args):
            self.assertEqual(conn.execute("SHOW transaction_isolation").fetchone()['transaction_isolation'],
                             'repeatable read')
            self.assertEqual(conn.execute("SHOW transaction_read_only").fetchone()['transaction_read_only'], 'on')
            fixture.books.command(t, 'record_invoice_payment', document_id=doc, amount_minor=111,
                                  cash_account_id=t.codes['1000'], payment_date=t.yesterday, reference='Concurrent')
            return read(conn, *args)

        with patch.object(accounting_reports, 'open_documents', concurrent):
            self.check_report(t.ask(QUESTION))
        self.assertIn('Toy Customer · Delivered 1 · Open 95.53', t.ask(QUESTION)['answer'])

    def test_owner_logout_and_other_token(self):
        t = self.t
        first = t.ask(QUESTION)
        self.check_report(first)
        t.response(t.owner.post('/api/auth/logout'))
        t.response(t.owner.post('/api/auth/login', json=t.credentials))
        self.assertFalse(t.ask(QUESTION, first['context'])['checked'])
        self.worker.callback = lambda: t.response(t.owner.post('/api/auth/logout'))
        t.ask(QUESTION, expected=401)

    def test_mapping_label_change_and_ambiguity(self):
        t = self.t
        result = t.ask(QUESTION)
        self.check_report(result)
        path = f"{t.base}/records/{t.entities['Customer']['key']}/{t.customer['id']}"
        for label in ('Renamed shop', 'Atlas Glass'):
            t.response(t.owner.patch(path, json={'values': {t.fields['Customer']['Name']: label}}))
            for token in (None, result['context']):
                denied = t.ask(QUESTION, token)
                self.assertFalse(denied['checked'])
                self.assertNotIn('96.64', denied['answer'])

    def test_counted_object_must_be_a_document(self):
        from umbrella.combined_ai import document_evidence
        for noun in ('crates', 'drums', 'litres', 'skids', 'bundles', 'custom kits', 'widgets', 'bags'):
            for prefix in ('How many', 'Number of', 'Total of'):
                text = f'{prefix} {noun} were delivered in shipments yesterday and what is owed by customer?'
                self.assertFalse(document_evidence(text), text)
        self.assertFalse(document_evidence('By customer, goods delivered yesterday and open balance'))
        for text in ('How many shipments arrived?', 'Number of completed deliveries',
                     'Show delivery totals', 'How many distinct delivered shipments?'):
            self.assertTrue(document_evidence(text), text)
        self.assertFalse(self.t.ask('How many packages arrived yesterday and what is owed per client?')['checked'])
        self.assertFalse(self.worker.calls)

    def test_wrong_measures_and_claims(self):
        t = self.t
        with patch('umbrella.combined_ai.calculate') as calculate:
            for word in ('dispatches', 'units', 'pieces', 'orders', 'receipts', 'pallets', 'freight'):
                self.assertFalse(t.ask(f'By customer, {word} and open invoices yesterday')['checked'])
            self.assertFalse(self.worker.calls)
            for field, wrong in [('measure','goods'), ('match','linked'), ('population','subset'), ('task','other')]:
                with patch.object(self.worker, field, wrong):
                    self.assertFalse(t.ask(QUESTION)['checked'])
            calculate.assert_not_called()

    def test_archived_panel(self):
        from hashlib import sha256
        import json
        from scripts.combined78 import panel, regression
        from tests_integration.test_local_ai_contracts import ArchivedWorker

        t = self.t
        before = fixture.snapshot(t)
        evidence = regression.reference()
        worker = ArchivedWorker()
        worker.queue = evidence['decisions'].copy()
        with patch('umbrella.local_ai.Inference', return_value=worker):
            rows = panel.evaluate(t)
        self.assertEqual(worker.queue, [])
        digest = sha256(json.dumps(worker.calls, ensure_ascii=False).encode()).hexdigest()
        regression.compare(evidence, dict(evidence, day=str(t.today), rows=rows, prompts=digest))
        self.assertEqual(before, fixture.snapshot(t))
        with self.assertRaises(ValueError):
            regression.compare(evidence, dict(evidence, rows=rows[:-1]))
        altered = [dict(r) for r in rows]
        altered[-1]['answer'] += ' changed'
        with self.assertRaises(AssertionError):
            regression.compare(evidence, dict(evidence, day=str(t.today), rows=altered))

    def live_smoke(self):
        import json
        from scripts.combined78 import panel
        t = self.t
        before = fixture.snapshot(t)
        evidence = panel.capture(t)
        self.assertEqual(before, fixture.snapshot(t))
        if self.output:
            with self.output.open('x') as stream:
                json.dump(evidence, stream, indent=2, ensure_ascii=False)
                stream.write('\n')
        else:
            from scripts.combined78 import regression
            regression.compare(regression.reference(), evidence)
        misses = [r['id'] for r in evidence['rows'] if not r['passed']]
        self.assertFalse(misses, misses)
