"""Accounting chat against disposable databases and loopback HTTP."""
import json
import os
import unittest
from unittest.mock import patch

from scripts.accounting76 import fixture
from tests_integration import test_local_ai as base


class Worker(base.Decisions):
    topic = 'ar'
    subject = None
    purpose = 'figures'
    scope = 'exact'
    period = 'new'
    population = 'all'
    actor = 'assistant'
    dependency = 'new'
    edit = 'date_only'
    issue = 'original'
    intent = 'help'
    step = 'next'
    restriction = 'none'
    direction = 'unclear'
    focus = 'setup'

    def __init__(self):
        self.calls = []

    async def select(self, raw):
        from local_ai.mlx.frozen import route
        if route(json.loads(raw)) != 'stock':
            raise AssertionError('Accounting cannot select a trained head')
        self.calls.append(raw)
        return {k: getattr(self, k) or self.topic for k in json.loads(raw)['format']['properties']}


@unittest.skipUnless(base.flow.ADMIN_URL, 'Requires disposable PostgreSQL')
class AccountingAI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.LocalAnalytics.setUpClass()
        cls.addClassCleanup(base.LocalAnalytics.tearDownClass)

    def setUp(self):
        self.enterContext(patch.dict(os.environ, OPERATIONS_ACCOUNTING_AI='1'))
        t = self.t = base.LocalAnalytics('live_smoke')
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.addCleanup(t.tearDown)
        t.path = t.base + '/accounting/local-ai'
        fixture.enable(t)
        self.model = Worker()
        if self._testMethodName != 'live_smoke':
            self.enterContext(patch('umbrella.local_ai.Inference', return_value=self.model))

    def test_report_date_revision_preserves_side_and_rejects_writes(self):
        t = self.t
        fixture.seed(t)
        before = fixture.snapshot(t)
        for topic, value in [('ar', 'Open invoices 180.25'), ('ap', 'Open bills 40.50')]:
            self.model.topic, self.model.purpose = topic, 'figures'
            token = t.ask(topic+' 2024-03-01')['context']
            self.model.purpose = 'change'
            for q in ('Shift the reporting date to 2024-02-29', 'Set the cutoff to 2024-02-29'):
                self.assertIn(value, t.ask(q, token)['answer'])
            for q in ('Change the due date to 2024-02-29', 'Move the cutoff to 2024-02-29 for one supplier',
                      'Set the reporting date to 2024-02-30'):
                self.assertFalse(t.ask(q, token)['checked'])
        self.assertEqual(before, fixture.snapshot(t))

    def test_ledger(self):
        t = self.t
        fixture.seed(t)
        before = fixture.snapshot(t)
        for topic, when, expected in [
            ('ar','2024-02-29','Open invoices 180.25 · overdue 100.25'),
            ('ar','2024-03-01','Open invoices 80.00 · overdue 80.00'),
            ('ar','2024-03-05','Open invoices 0.00'), ('ap','2024-02-29','Open bills 40.50'),
            ('profit','February 2024','Net profit 149.85'), ('profit','2024-03','Net profit -80.00'),
            ('cash','2024-03-01','Ending 1,110.35'), ('flow','2024-02','Opening 1,000.00 · change 10.10'),
            ('balance','2024-02-29','Net assets 1,149.85'), ('trial','2024-02-29','debits 1,240.85'),
            ('ar','last eight months','Ending 50.02'), ('flow','last six months','change 10.01')]:
            self.model.topic = topic
            result = t.ask(topic+' '+when)
            self.assertTrue(result['checked'], result)
            self.assertIn(expected, result['answer'])
        self.assertNotIn('Toy Customer', str(self.model.calls))
        self.assertEqual(before, fixture.snapshot(t))

    def test_authorization_and_context(self):
        t = self.t
        self.assertTrue(t.owner.get(t.base+'/nerds').json()['accounting_ai'])
        body = {'question': 'Who owes us?'}
        t.response(t.stranger.post(t.path, json=body), 404)
        t.response(t.owner.post(t.path, json={**body, 'actor_id': 1}), 422)
        t.response(t.owner.post(t.path, json=body, headers={'Origin': 'https://example.com'}), 403)
        for name, value in [('OPERATIONS_ACCOUNTING_AI','0'), ('OPERATIONS_LOCAL_AI','0'),
                            ('APP_ENV','production'), ('PGHOSTADDR','192.0.2.1')]:
            with patch.dict(os.environ, {name: value}):
                t.ask(expected=403)
        path = t.path
        t.path = f"/api/businesses/{t.gym['id']}/accounting/local-ai"
        t.ask(expected=409)
        t.path = path
        self.assertFalse(self.model.calls)
        token = None
        for _ in range(5):
            answer = t.ask('Open invoices?', token)
            self.assertTrue(answer['checked'])
            token = answer['context']
        self.model.calls.clear()
        self.assertIsNone(t.ask('Open invoices?', token)['context'])
        self.assertFalse(self.model.calls)
        token = t.ask('Open invoices?')['context']
        self.model.calls.clear()
        self.assertIsNone(t.ask('Open invoices?', 'x'+token)['context'])
        t.path = t.base+'/crm/local-ai'
        with patch.dict(os.environ, OPERATIONS_CRM_AI='1'):
            self.assertIsNone(t.ask('List types', token)['context'])
        t.path = path
        t.response(t.owner.post('/api/auth/logout'))
        t.response(t.owner.post('/api/auth/login', json=t.credentials))
        self.assertIsNone(t.ask('Open invoices?', token)['context'])
        self.assertFalse(self.model.calls)

    def test_no_writes_or_unsafe_retries(self):
        t = self.t
        before = fixture.snapshot(t)
        self.model.purpose = 'instructions'
        self.model.topic = 'invoice'
        guide = t.ask('How do I bill someone?')
        self.assertEqual(guide['kind'], 'guide')
        self.assertIn('neither sends', guide['answer'])
        self.model.dependency = 'continuation'
        self.assertEqual(t.ask('What are my next steps?', guide['context'])['kind'], 'guide')
        self.model.purpose = 'change'
        refused = t.ask('Post it', guide['context'])
        self.assertEqual(refused['kind'], 'refused')
        self.assertEqual(refused['context'], guide['context'])
        self.model.purpose = 'retry'
        unsafe = t.ask('Did my save go through?')
        self.assertIn('Do not submit', unsafe['answer'])
        self.model.calls.clear()
        self.assertEqual(t.ask('Try once more', unsafe['context']), unsafe)
        self.assertFalse(self.model.calls)
        self.assertEqual(before, fixture.snapshot(t))

    def test_scope_validation(self):
        from umbrella import accounting_reports
        with patch.object(accounting_reports, 'calculate') as calculate:
            for q in ('Open invoices 2024-02-30', 'Only invoices over $100', 'Open invoices in euros',
                      'Receivables as of 2099-01-31', 'Open invoices for the fiscal year',
                      'Show staff salaries', 'Open invoices for my other company'):
                self.assertFalse(self.t.ask(q)['checked'], q)
            self.model.subject = 'ap'
            self.assertFalse(self.t.ask('Receivables')['checked'])
            self.model.subject = None
            self.model.scope = 'extra'
            self.assertFalse(self.t.ask('Who owes us in California?')['checked'])
            self.model.scope = 'invalid'
            self.t.ask('Open invoices?', expected=503)
            calculate.assert_not_called()

    def test_revoked_during_inference(self):
        t = self.t
        select = self.model.select

        async def revoke(raw):
            if 'scope' in json.loads(raw)['format']['properties']:
                t.response(t.owner.post(t.base+'/nerds/accounting/disable', json={'confirm': True}))
            return await select(raw)
        self.model.select = revoke
        t.ask('Open invoices?', expected=409)

    def test_control_mismatch_and_duplicate_names(self):
        t = self.t
        fixture.seed(t)
        other = t.record('Customer', {'Name': 'Toy Customer', 'Shipping address': 'Another street'})
        doc = fixture.command(t, 'create_invoice', number='X-1', party_record_id=other['id'],
                              issue_date='2024-02-03', due_date='2024-02-04', currency='USD',
                              lines=[dict(description='Other', quantity=1, unit_price_minor=1, account_id=t.codes['4000'])])
        fixture.command(t, 'post_invoice', document_id=doc['id'])
        result = t.ask('Show receivables')
        self.assertFalse(result['checked'])
        self.assertIn('ambiguous', result['answer'])
        fixture.command(t, 'post_journal_entry', entry_date='2024-02-04', memo='Control correction', currency='USD',
                        lines=[dict(account_id=t.codes['1100'], debit_minor=1),
                               dict(account_id=t.codes['3000'], credit_minor=1)])
        result = t.ask('Show receivables')
        self.assertFalse(result['checked'])
        self.assertIn('disagree', result['answer'])

    def live_smoke(self):
        from scripts.accounting76.evaluate import run
        run(self.t, self.workbook, self.output)

    def test_all_cash_accounts_and_reversal_dates(self):
        t = self.t
        a = t.codes
        other = fixture.command(t, 'create_account', name='Reserve', code='1020',
                                account_type='asset', role='cash', is_capital=False)
        original = fixture.command(t, 'post_journal_entry', entry_date='2024-01-31', memo='Funding',
                                   currency='USD', lines=[dict(account_id=other['id'], debit_minor=3001),
                                                          dict(account_id=a['3000'], credit_minor=3001)])
        fixture.command(t, 'post_journal_entry', entry_date='2024-02-29', memo='General',
                        currency='USD', lines=[dict(account_id=a['1000'], debit_minor=499),
                                               dict(account_id=a['3000'], credit_minor=499)])
        fixture.command(t, 'reverse_entry', entry_id=original['id'], entry_date='2024-03-01', reason='Correction')
        self.model.topic = 'flow'
        for month, answer in [('2024-02','Opening 30.01 · change 4.99'), ('2024-03','Opening 35.00 · change -30.01')]:
            self.assertIn(answer, t.ask('Cash flow '+month)['answer'])
        self.model.topic = 'cash'
        self.assertIn('Ending 4.99', t.ask('Cash on 2024-03-01')['answer'])

    def test_owner_cannot_reuse_on_another_enabled_business(self):
        t = self.t
        token = t.ask('Receivables')['context']
        t.toy = t.response(t.owner.post('/api/businesses', json=dict(name='Second store', template='toy_store')), 201)
        t.bid = t.toy['id']
        t.base = f'/api/businesses/{t.bid}'
        t.path = t.base+'/accounting/local-ai'
        t.entities = {e['label']: e for e in t.toy['spec']['entities']}
        t.fields = {k: {f['label']: f['key'] for f in e['fields']} for k, e in t.entities.items()}
        fixture.enable(t)
        self.model.calls.clear()
        self.assertIsNone(t.ask('Receivables', token)['context'])
        self.assertFalse(self.model.calls)
        self.assertTrue(t.ask('Receivables')['checked'])

    def test_identical_prompts_follow_the_ledger(self):
        from datetime import timedelta
        from scripts.accounting76.variation import populate, questions, reference, matches
        t = self.t
        first = populate(t, 41, 2021)
        second = populate(t, 42, 2021)
        self.assertEqual(first[0], second[0])
        merged = (first[0], first[1]+second[1], first[2]+[
            (day, party+len(first[1]), due, sale, paid) for day, party, due, sale, paid in second[2]])
        before = fixture.snapshot(t)
        for offset in (0, 6, 12, 19, 26, 31, 50):
            day = first[0] + timedelta(days=offset)
            expected = reference(merged, day)
            for topic, question in questions(first[0], day).items():
                self.model.topic = topic
                result = t.ask(question)
                self.assertTrue(matches(result, expected[topic]), (question, expected[topic], result))
        self.assertEqual(before, fixture.snapshot(t))
        self.assertNotIn('Workshop ', str(self.model.calls))

    def test_paired_trial_harness(self):
        from scripts.accounting76.variation import paired
        t = self.t
        # Two independent businesses seeded as in the live harness. Only the
        # deterministic worker gets the ordered topics, never expected amounts.
        other = type(t)('live_smoke')
        self.addCleanup(other.doCleanups)
        other.setUp()
        self.addCleanup(other.tearDown)
        other.path = other.base+'/accounting/local-ai'
        fixture.enable(other)
        fixture.seed(t)
        fixture.seed(other, True)
        workers = []
        for topic in ('ar', 'cash', 'profit'):
            model = Worker()
            model.topic = topic
            workers.extend([model, model])
        with patch('umbrella.local_ai.Inference', side_effect=workers):
            rows = paired(t, other)
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(r['passed'] for r in rows), rows)
        for left, right in zip(rows[::2], rows[1::2]):
            self.assertEqual(left['question'], right['question'])
            self.assertNotEqual(left['answer'], right['answer'])

    def test_document_direction_and_intent_precedence(self):
        from umbrella.accounting_ai import GUIDES
        from umbrella import accounting_reports as reports
        self.model.purpose = 'instructions'
        self.model.topic = 'bill'
        self.model.issue = 'settlement'
        with patch.object(reports, 'calculate') as calculate:
            for side, guide in [('incoming', 'receipt'), ('outgoing', 'payment')]:
                self.model.direction = side
                self.assertEqual(self.t.ask('How can I log this transfer?')['answer'], GUIDES[guide][1])
            self.model.direction = 'unclear'
            self.assertEqual(self.t.ask('How do I apply the money?')['kind'], 'clarify')
            self.model.intent = 'command'
            self.assertEqual(self.t.ask('Pay this now')['kind'], 'refused')
            self.model.intent = 'help'
            self.model.topic = 'balance'
            self.assertEqual(self.t.ask('Where is the report?')['kind'], 'guide')
            calculate.assert_not_called()

    def test_qualifiers_veto_even_unanimous_read_votes(self):
        from umbrella import accounting_reports as reports
        with patch.object(reports, 'calculate') as calculate:
            for topic, text in [('ar', 'Receivables from the sports club'),
                                ('cash', 'Cash at our other store'),
                                ('ap', 'Vendors whose invoices have discounts'),
                                ('ar', 'Are our contractors overdue?'),
                                ('ap', 'What do we owe the regional suppliers?'),
                                ('ar', 'Debts twenty days overdue')]:
                self.model.topic = topic
                self.assertEqual(self.t.ask(text)['kind'], 'clarify')
            calculate.assert_not_called()

    def test_scope_veto_and_calendar_residue(self):
        from umbrella import accounting_reports as reports
        t = self.t
        old = t.ask('Open invoices on 2022-01-02')['context']
        self.model.restriction = 'segment'
        with patch.object(reports, 'calculate') as calculate:
            for text in ('What do wholesale buyers owe?', 'AR in the coastal district',
                         'And for hotels on 2022-01-01?', 'For partner accounts as of last month?'):
                result = t.ask(text, old)
                self.assertFalse(result['checked'])
                self.assertEqual(result['context'], old)
            calculate.assert_not_called()
        for text in ('Movement in July 2023', 'How about overdue suppliers on 2024-04-30?',
                     'Only for repairs last month'):
            self.assertTrue(reports.date_residue(text))
        self.assertFalse(reports.date_residue('And as of 2022-12-31?'))
