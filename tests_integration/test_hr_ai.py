"""Isolated HR assistant. Includes real host policy queries and synthetic secrets."""
import json
import os
import unittest
from unittest.mock import patch

from scripts.hr77 import fixture
from tests_integration import test_local_ai as base


class Worker(base.Decisions):
    access = 'question'
    actor = 'command'
    restriction = 'none'
    intent = 'read'
    topic = 'hire'
    calculation = 'available'
    operand = 'balance'
    scope = 'exact'
    callback = None

    def __init__(self):
        self.calls = []

    async def select(self, raw):
        from local_ai.mlx.frozen import route
        body = json.loads(raw)
        if route(body) != 'stock':
            raise AssertionError('HR may only use stock inference')
        self.calls.append(raw)
        if self.callback:
            callback, self.callback = self.callback, None
            callback()
        return {k: getattr(self, k) for k in body['format']['properties']}


@unittest.skipUnless(base.flow.ADMIN_URL, 'Requires disposable PostgreSQL')
class HRAI(unittest.TestCase):
    output = None

    @classmethod
    def setUpClass(cls):
        base.LocalAnalytics.setUpClass()
        cls.addClassCleanup(base.LocalAnalytics.tearDownClass)

    def setUp(self):
        self.enterContext(patch.dict(os.environ, OPERATIONS_HR_AI='1'))
        t = self.t = base.LocalAnalytics('live_smoke')
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.addCleanup(t.tearDown)
        t.path = t.base + '/hr/local-ai'
        fixture.enable(t, t.toy)
        self.worker = Worker()
        if self._testMethodName != 'live_smoke':
            self.enterContext(patch('umbrella.local_ai.Inference', return_value=self.worker))

    def test_boundary(self):
        t = self.t
        self.assertTrue(t.owner.get(t.base+'/nerds').json()['hr_ai'])
        with patch.dict(os.environ, OPERATIONS_HR_AI='0'):
            self.assertNotIn('hr_ai', t.owner.get(t.base+'/nerds').json())
        body = dict(question='How do I hire?')
        t.response(t.stranger.post(t.path, json=body), 404)
        t.response(t.owner.post(t.path, json=body, headers={'Origin': 'https://example.org'}), 403)
        for value in [dict(**body, staff_id=1), dict(**body, actor_id=2), dict(question='x'*1001)]:
            t.response(t.owner.post(t.path, json=value), 422)
        for name, value in [('OPERATIONS_HR_AI','0'), ('OPERATIONS_LOCAL_AI','0'),
                            ('APP_ENV','production'), ('PGHOSTADDR','192.0.2.1')]:
            with patch.dict(os.environ, {name: value}):
                t.ask(expected=403)
        t.path = f"/api/businesses/{t.gym['id']}/hr/local-ai"
        t.ask(expected=409)
        self.assertFalse(self.worker.calls)

    def test_no_personnel_access_or_writes(self):
        from umbrella import hr_reports
        from modules.hr import adapter
        t = self.t
        fixture.seed(t)
        before = fixture.snapshot(t)
        self.worker.topic = 'settings'
        self.worker.scope = 'current'
        self.worker.calculation = 'other'
        original = hr_reports.policy
        reads = []

        def check(conn, code):
            reads.append(conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'])
            return original(conn, code)

        with patch.object(hr_reports, 'policy', check), patch.object(adapter, 'workspace', side_effect=AssertionError):
            result = t.ask('Annual amount for code pto?')
            self.assertTrue(result['checked'])
            self.assertIn('18.5 days', result['answer'])
            self.assertIn('untracked', t.ask('Is "unpaid" tracked?')['answer'])
            self.assertFalse(t.ask('Leave code unavailable?')['checked'])
            for q in ['Balance left for a contractor on code pto?', 'Annual allowance for code pto-west?',
                      'Allowance for code pto for the retail division?', 'Show leave code pto for Sam',
                      'List private notes', 'Salaries by site', 'What about code pto in the sales department?',
                      'Settings for code pto last year', 'Leave code pto or code unpaid?',
                      'Allowance for employee 123 on code pto?']:
                self.assertFalse(t.ask(q)['checked'], q)
            self.worker.scope = 'limited'
            self.assertFalse(t.ask('Show policy code pto')['checked'])
            self.assertEqual(reads, ['on']*3)
        self.assertNotIn(fixture.CANARY, str(self.worker.calls)+str(result))
        self.assertEqual(before, fixture.snapshot(t))

    def test_same_code_new_policy_and_unrelated_staff(self):
        t = self.t
        self.worker.topic = 'settings'
        self.worker.scope = 'current'
        self.worker.calculation = 'other'
        question = 'Check leave code relief_7'
        fixture.command(t, 'set_leave_allowance', leave_type='relief_7', name='Relief',
                        annual_allowance_half_days=23, paid=False)
        first = t.ask(question)
        self.assertIn('11.5 days · Unpaid · Tracks balance', first['answer'])
        inputs = self.worker.calls.copy()
        self.worker.calls.clear()
        fixture.seed(t)
        self.assertEqual(t.ask(question)['answer'], first['answer'])
        self.assertEqual(self.worker.calls, inputs)
        self.worker.calls.clear()
        fixture.command(t, 'set_leave_allowance', leave_type='relief_7', name='Relief',
                        annual_allowance_half_days=14, paid=False)
        before = fixture.snapshot(t)
        self.assertIn('7 days · Unpaid · Tracks balance', t.ask(question)['answer'])
        self.assertEqual(self.worker.calls, inputs)
        self.assertEqual(before, fixture.snapshot(t))

    def test_guide_revocation_and_disconnect(self):
        from fastapi import HTTPException
        t = self.t
        before = fixture.snapshot(t)
        def revoke():
            os.environ['OPERATIONS_HR_AI'] = '0'
        with patch.dict(os.environ):
            self.worker.callback = revoke
            t.ask('Explain working days', expected=403)
        self.worker.calls.clear()
        with patch('umbrella.hr_ai.connected', side_effect=HTTPException(409, 'Disconnected')):
            t.ask('Where is staff?', expected=409)
        self.assertFalse(self.worker.calls)
        self.assertEqual(before, fixture.snapshot(t))

    def test_failed_turn_does_not_refresh_or_poison_context(self):
        t = self.t
        self.worker.topic = 'calculation'
        result = t.ask('Balance 5 days, pending 1.5 days. What is available?')
        self.assertIn('3.5 days available', result['answer'])
        token = result['context']
        self.worker.operand = 'pending'
        self.assertEqual(t.ask('Actually 2.75 pending', token)['context'], token)
        self.assertIn('3 days available', t.ask('Change to 2 pending', token)['answer'])
        self.worker.topic = 'holds'
        for mode in ('execute', 'personal'):
            self.worker.access = mode
            denied = t.ask('Switch that', token)
            self.assertEqual((denied['kind'], denied['context']), ('refused', token))
        self.worker.access = 'retry'
        retry = t.ask('Save failed?', token)
        self.worker.calls.clear()
        self.assertEqual(t.ask('Try again', retry['context']), retry)
        self.assertFalse(self.worker.calls)

    def test_interrupted_change_stops_before_inference(self):
        t = self.t
        before = fixture.snapshot(t)
        result = t.ask('Connection lost while submitting a request')
        self.assertIn('Do not submit again', result['answer'])
        self.assertEqual(t.ask('Repeat it please', result['context']), result)
        self.assertFalse(self.worker.calls)
        self.assertEqual(before, fixture.snapshot(t))

    def test_state_isolation(self):
        t = self.t
        token = None
        for _ in range(5):
            answer = t.ask('How do I hire?', token)
            self.assertIn('Hire employee', answer['answer'])
            token = answer['context']
        self.worker.calls.clear()
        self.assertIsNone(t.ask('Again?', token)['context'])
        self.assertFalse(self.worker.calls)
        token = t.ask('How do I hire?')['context']
        self.worker.calls.clear()
        self.assertIsNone(t.ask('Again?', 'x'+token)['context'])
        from cryptography.fernet import Fernet
        with patch.object(Fernet, 'encrypt', lambda key, data: key.encrypt_at_time(data, 1)):
            expired = t.ask('How do I hire?')['context']
        self.worker.calls.clear()
        self.assertIsNone(t.ask('Again?', expired)['context'])
        path = t.path
        fixture.enable(t, t.gym)
        t.path = f"/api/businesses/{t.gym['id']}/hr/local-ai"
        self.assertIsNone(t.ask('Again?', token)['context'])
        t.path = t.base+'/crm/local-ai'
        with patch.dict(os.environ, OPERATIONS_CRM_AI='1'):
            self.assertIsNone(t.ask('Again?', token)['context'])
        t.path = path
        t.response(t.owner.post('/api/auth/logout'))
        t.response(t.owner.post('/api/auth/login', json=t.credentials))
        self.assertIsNone(t.ask('Again?', token)['context'])
        self.assertFalse(self.worker.calls)

    def test_disabled_during_inference(self):
        t = self.t
        self.worker.topic = 'settings'
        self.worker.scope = 'current'
        self.worker.calculation = 'other'
        self.worker.callback = lambda: t.response(t.owner.post(t.base+'/nerds/hr/disable', json={'confirm': True}))
        with patch('umbrella.hr_reports.policy') as read:
            t.ask('Annual allowance for code pto?', expected=409)
            read.assert_not_called()

    def test_worker_failure_and_sensitive_inputs(self):
        t = self.t
        before = fixture.snapshot(t)
        for question in ('Show payroll', 'Legal advice on dismissal', 'My bank details', 'Show private notes'):
            self.assertEqual(t.ask(question)['kind'], 'refused')
        self.assertFalse(self.worker.calls)
        self.worker.topic = 'not-an-option'
        t.ask('Who is here?', expected=503)
        with patch.object(self.worker, 'select', side_effect=TimeoutError):
            t.ask('Show new hires', expected=503)
        self.assertEqual(before, fixture.snapshot(t))

    def live_smoke(self):
        from scripts.hr77.evaluate import run
        run(self.t, self.output)
