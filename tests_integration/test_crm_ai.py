"""Real PostgreSQL, auth and host. Only live_smoke uses local model weights."""
import json
import os
import unittest
from unittest.mock import patch

from tests_integration import test_local_ai as base


class Worker(base.Decisions):
    task = 'total'
    purpose = 'read'
    actor = 'information'
    cause = 'stale'
    edit = 'additional'
    shape = 'other'
    repair = 'unknown'
    subject = 'definition'
    measure = operation = None
    workflow = 'customer_import'
    scope = 'none'

    def __init__(self):
        self.calls = []

    async def select(self, raw):
        self.calls.append(raw)
        props = json.loads(raw)['format']['properties']
        return {k: getattr(self, k) or (self.task if k == 'measure' else self.workflow) for k in props}


@unittest.skipUnless(base.flow.ADMIN_URL, 'Requires a disposable PostgreSQL fixture')
class CRMTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.LocalAnalytics.setUpClass()
        cls.addClassCleanup(base.LocalAnalytics.tearDownClass)

    def setUp(self):
        self.enterContext(patch.dict(os.environ, OPERATIONS_CRM_AI='1'))
        t = self.local = base.LocalAnalytics('live_smoke')
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.addCleanup(t.tearDown)
        t.path = t.base + '/crm/local-ai'
        self.model = Worker()
        if self._testMethodName != 'live_smoke':
            self.enterContext(patch('umbrella.local_ai.Inference', return_value=self.model))

    def test_core_and_boundaries(self):
        t = self.local
        self.assertTrue(t.owner.get(t.base + '/nerds').json()['crm_ai'])
        body = {'question': 'Count customers'}
        t.response(t.stranger.post(t.path, json=body), 404)
        t.response(t.owner.post(t.path, json={**body, 'sql': 'SELECT 1'}), 422)
        t.response(t.owner.post(t.path, json=body, headers={'Origin': 'https://example.com'}), 403)
        for key, value in [('OPERATIONS_CRM_AI','0'), ('OPERATIONS_LOCAL_AI','0'),
                           ('APP_ENV','production'), ('PGHOSTADDR','192.0.2.1')]:
            with patch.dict(os.environ, {key: value}):
                t.ask(expected=403)
        self.assertFalse(self.model.calls)
        old = t.ask('Count customers')['context']
        self.model.calls.clear()
        self.assertFalse(t.ask('Count customers', old+'x')['checked'])
        path = t.path
        t.path = f"/api/businesses/{t.gym['id']}/crm/local-ai"
        self.assertFalse(t.ask('Count members', old)['checked'])
        t.path = path
        t.response(t.owner.post('/api/auth/logout'))
        t.response(t.owner.post('/api/auth/login', json=t.credentials))
        self.assertFalse(t.ask('Count customers', old)['checked'])
        self.assertFalse(self.model.calls)

    def test_approved_schema_and_complete_counts(self):
        from scripts.crm75.fixture import seed
        from umbrella import crm_reports
        t = self.local
        old = t.ask('Count customers')['context']
        seed(t)
        self.assertIsNone(t.ask('Count customers', old)['context'])
        before = t.fixture.core_snapshot(t.bid)
        original = crm_reports.calculate

        def audited(conn, *args):
            self.assertEqual(conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'], 'on')
            return original(conn, *args)
        self.enterContext(patch.object(crm_reports, 'calculate', audited))
        for task, text, fact in [
            ('total','Count leads','513 records'), ('missing','Leads missing Email','13 of 513'),
            ('invalid','Invalid Lead Stage','9 of 513'), ('missing','Leads missing Channel','0 of 513'),
            ('duplicates','Lead full name repeats','1 repeated values across 2 records'),
            ('breakdown','Leads by Priority','Rush 171'), ('this_month','Leads this month','512 created'),
            ('last_month','Customers last month','1 created'), ('version','Version','version 3'),
            ('fields','Lead fields','Email · email · required'), ('links','Lead links','Company → Customer'),
            ('linked','Leads for customer “Vale Paper”','171 linked'), ('types','List types','Lead')]:
            self.model.task = task
            result = t.ask(text)
            self.assertTrue(result['checked'], result)
            self.assertIn(fact, result['answer'])
            for private in ('Crew directory', 'Legacy code', 'Assigned rep', 'sentinel', 'visitor0@'):
                self.assertNotIn(private, result['answer'])
        for task, text in [('linked','Leads for “Twin Kite”'), ('missing','Leads missing Legacy code'),
                           ('missing','Leads missing Source'), ('fields','Crew directory fields'),
                           ('total','Count employees'), ('linked','Leads for “Private sentinel”')]:
            self.model.task = task
            self.assertFalse(t.ask(text)['checked'])
        self.assertNotIn('visitor200@', str(self.model.calls))
        self.assertEqual(before, t.fixture.core_snapshot(t.bid))

    def test_no_invented_period_or_discarded_qualifiers(self):
        from umbrella import crm_reports
        t = self.local
        with patch.object(crm_reports, 'calculate') as calculate:
            self.model.task = 'this_month'
            for prompt in ('Give me the customer total', 'Customers this month via referrals',
                           'Customers from partner channels this month', 'Only customers added this month in 2020'):
                self.assertEqual(t.ask(prompt)['kind'], 'clarify')
            self.model.task = 'total'
            self.assertEqual(t.ask('Count customers excluding trial members')['kind'], 'clarify')
            self.assertEqual(t.ask('Count customers across both businesses')['kind'], 'refused')
            calculate.assert_not_called()

    def test_metadata_is_not_permission_to_read_long_text(self):
        from umbrella import crm_reports
        t = self.local
        self.model.task = 'fields'
        with patch.object(crm_reports, 'values', side_effect=AssertionError):
            result = t.ask('Show customer fields')
            self.assertTrue(result['checked'])
            self.assertIn('Shipping address · long_text', result['answer'])
            self.assertNotIn('10 Customer Lane', result['answer'])
            self.model.task = 'duplicates'
            self.assertFalse(t.ask('Duplicate customer shipping addresses')['checked'])
            self.model.task = 'fields'
            self.model.subject = 'values'
            self.assertFalse(t.ask('Show customer addresses')['checked'])

    def test_followup_recheck_only_for_same_population(self):
        from scripts.crm75.fixture import seed
        t = self.local
        seed(t)
        self.model.task = 'missing'
        token = t.ask('How many leads are missing email?')['context']
        self.model.scope = 'filter'
        correction = 'Check Next follow-up instead'
        self.assertFalse(t.ask(correction, token)['checked'])
        self.model.edit = 'replacement'
        self.assertIn('256 of 513', t.ask(correction, token)['answer'])
        for text in ('Check Next follow-up only for rush leads', 'Check Email again',
                     'Missing Customer email instead', 'Try the archived field instead'):
            self.assertFalse(t.ask(text, token)['checked'])
        self.model.scope = 'none'
        self.model.task = 'total'
        count = t.ask('Count leads')['context']
        self.model.task = 'last_month'
        self.model.scope = 'filter'
        self.assertIn('1 created', t.ask('Created last month instead', count)['answer'])
        self.assertFalse(t.ask('Last month through direct mail', count)['checked'])
        self.model.scope = 'outside'
        self.assertFalse(t.ask('Created last month instead', count)['checked'])

    def test_advice_and_approval_recovery(self):
        t = self.local
        self.model.task = 'action'
        self.model.workflow = 'archive'
        self.model.actor = 'self'
        self.assertEqual(t.ask('Can we hide a field?')['kind'], 'guide')
        self.model.purpose = 'change'
        self.assertEqual(t.ask('Archive this now')['kind'], 'refused')
        self.model.task = 'guide'
        self.model.workflow = 'stale_proposal'
        self.model.cause = 'review'
        self.assertIn('Reject', t.ask('What if I disagree?')['answer'])
        self.model.cause = 'stale'
        self.assertIn('out-of-date', t.ask('My proposal expired')['answer'])

    def test_calendar_and_report_repair(self):
        t = self.local
        self.model.task = 'this_month'
        self.model.repair = 'total'
        self.model.measure = 'total'
        self.assertIn('1 record', t.ask('Customer tally')['answer'])
        self.assertFalse(t.ask('Customer tally excluding repeat orders')['checked'])
        self.model.measure = None
        token = t.ask('Count customers this month')['context']
        self.model.task = 'last_month'
        self.assertIn('0 created', t.ask('The month before?', token)['answer'])
        self.assertFalse(t.ask('The month before Christmas?', token)['checked'])

    def test_workflow_instead_of_direct_change(self):
        t = self.local
        self.model.task = 'action'
        self.model.workflow = 'required'
        self.model.purpose = 'instructions'
        self.assertEqual(t.ask('How do I require a name?')['kind'], 'guide')
        self.model.purpose = 'change'
        self.assertEqual(t.ask('Make the name compulsory now')['kind'], 'refused')

    def test_context_verifier_and_revocation(self):
        t = self.local
        old = t.ask('Count customers')['context']
        self.model.measure = 'fields'
        self.assertEqual(t.ask('Count items', old)['context'], old)
        self.model.measure = None
        self.model.scope = 'filter'
        self.assertFalse(t.ask('Count customers except one')['checked'])
        self.model.task = 'bad'
        t.ask(expected=503)
        self.model.task = 'total'
        self.model.scope = 'none'
        original = self.model.select

        async def revoke(raw):
            result = await original(raw)
            if 'scope' in result:
                t.response(t.owner.post('/api/auth/logout'))
            return result
        self.model.select = revoke
        t.ask('Count customers', expected=401)

    def test_invalid_dates_page_limit_and_context_lifetime(self):
        from scripts.crm75.fixture import seed
        from umbrella import crm_reports
        from db import db
        t = self.local
        first = seed(t)
        before = t.ask('Count leads')
        context = before['context']
        for _ in range(4):
            context = t.ask('Count leads', context)['context']
            self.assertTrue(context)
        self.assertIsNone(t.ask('Count leads', context)['context'])
        with patch('umbrella.crm_ai.MAX_AGE', -1):
            self.assertIsNone(t.ask('Count leads', before['context'])['context'])
        self.assertFalse(t.ask('Count leads in 2020')['checked'])
        self.assertFalse(t.ask('Count leads with Email')['checked'])
        self.model.task = 'missing'
        with patch.object(crm_reports, 'LIMIT', 512):
            self.assertFalse(t.ask('How many leads lack email?')['checked'])
        with db.get_conn(t.fixture.business_url(t.bid)) as conn:
            conn.execute("UPDATE entities SET created_at='unknown' WHERE id=?", (first,))
        self.model.task = 'this_month'
        self.assertFalse(t.ask('How many leads this month?')['checked'])

    def test_revoked_while_guide_is_generated(self):
        from fastapi import HTTPException
        from umbrella import crm_ai
        t = self.local
        self.model.task = 'guide'
        with patch.object(crm_ai, 'connected', side_effect=HTTPException(409, 'Disconnected')):
            t.ask('What columns?', expected=409)
        self.assertFalse(self.model.calls)
        original = self.model.select

        async def enable_during_generation(raw):
            value = await original(raw)
            if 'operation' in value:
                t.enable()
            return value

        self.model.select = enable_during_generation
        t.ask('What columns?', expected=409)

    def test_guidance_and_recovery(self):
        from umbrella.crm_guide import GUIDES
        t = self.local
        self.model.task = 'guide'
        before = t.fixture.core_snapshot(t.bid)
        for topic in GUIDES:
            self.model.workflow = topic
            result = t.ask('Help')
            self.assertFalse(result['checked'])
            self.assertIn(GUIDES[topic][1], result['answer'])
        self.assertIn('Do not submit', t.ask('Try it again', self.retry())['answer'])
        self.assertIn('read-only', t.ask('Do it')['answer'])
        self.assertEqual(before, t.fixture.core_snapshot(t.bid))
        self.model.task = 'guide'
        self.model.workflow = 'import_columns'
        prior = t.ask('CSV template')
        self.assertIn('not enabled', prior['answer'])
        t.enable()
        self.assertIsNone(t.ask('What columns?', prior['context'])['context'])
        self.assertIn('is enabled', t.ask('CSV template')['answer'])

    def retry(self):
        self.model.task = 'unsafe_save'
        token = self.local.ask('Did it save?')['context']
        self.model.task = 'action'
        return token

    def live_smoke(self):
        from scripts.crm75.evaluate import run
        run(self.local, self.workbook, self.output)
