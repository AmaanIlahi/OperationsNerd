"""GPU-free host regression with archived enum choices as test doubles.

These transcripts lack the original signed requests. This exercises today's
API, prompts, scope validation, queries and renderers, never model accuracy.
"""
from hashlib import sha256
import json
import os
import unittest
from unittest.mock import patch

from tests_integration import test_local_ai as base

# Review changed prompts and choice sets even when fixed decisions yield the
# same answer. The synthetic fixtures and prompt order are part of the test.
PROMPTS = {
    'inventory': 'eb1c80b0e796241811ec8a2e30b29c6eb3c8db8d8335f504b8de4a4c110d957b',
    'catalog': 'c3f38f2f4f2e5a771ae07e7ddd843b7f246a69ed66be33849c70af78b8d9fc15',
    'crm': 'bb042ec7a4fb62f86f14dc78cc54fa55a9eeb7a721dfaa18f441d025fb65ec51',
    'accounting': 'b8c5f034cf1b90cd1d26ea03c1f56459f34d7bd68077a4d65895db0f5b7ba383',
}


class ArchivedWorker(base.Decisions):
    def __init__(self):
        self.calls = []
        self.queue = []

    async def select(self, raw):
        from local_ai.mlx.frozen import route
        body = json.loads(raw)
        if route(body) != 'stock':
            raise AssertionError('Unexpected trained head')
        decision = self.queue.pop(0)
        # Preserve ordered choices and the system text. User messages include
        # rolling dates and are tested through the final result instead.
        self.calls.append([body['messages'][0], body['format'], body['options']])
        return decision


@unittest.skipUnless(base.flow.ADMIN_URL, 'Requires disposable PostgreSQL')
class Contracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.LocalAnalytics.setUpClass()
        cls.addClassCleanup(base.LocalAnalytics.tearDownClass)

    def setUp(self):
        self.enterContext(patch.dict(os.environ, OPERATIONS_HR_AI='1', OPERATIONS_INVENTORY_AI='1',
                                    OPERATIONS_CRM_AI='1', OPERATIONS_ACCOUNTING_AI='1'))
        self.worker = ArchivedWorker()
        self.enterContext(patch('umbrella.local_ai.Inference', return_value=self.worker))

    def client(self, path):
        t = base.LocalAnalytics('live_smoke')
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.addCleanup(t.tearDown)
        t.path = t.base + '/' + path + '/local-ai'
        return t

    def check_prompts(self, name):
        digest = sha256(json.dumps(self.worker.calls, ensure_ascii=False).encode()).hexdigest()
        self.assertEqual(digest, PROMPTS[name], name + ' prompts changed: ' + digest)

    def turn(self, t, question, token, old, label):
        self.worker.queue = list(old['decisions'])
        result = t.ask(question, token)
        self.assertFalse(self.worker.queue, label)
        self.assertIs(result['checked'], old.get('checked', old['kind']=='report'), label)
        self.assertEqual(result['kind'], old['kind'], label)
        return result.pop('context'), result

    def inventory(self, alternate):
        from scripts.inventory74 import regression, fixture, catalog
        t = self.client('logistics/inventory')
        cases, prior = regression.catalog_baseline() if alternate else regression.baseline()
        (catalog.seed if alternate else fixture.seed)(t)
        count = 'SELECT count(*) FROM logistics.command_requests'
        before = t.fixture.core_snapshot(t.bid), t.fixture.scalar(t.bid, count)
        seen = []
        for family, turns in cases.items():
            token = None
            for j, (question, *_) in enumerate(turns, 1):
                key = f'{family}.{j}'
                token, new = self.turn(t, question, token, prior[key], key)
                self.assertEqual(regression.normalized(prior[key]), regression.normalized(new), key)
                seen.append(key)
        self.assertCountEqual(seen, list(prior))
        self.assertEqual(before, (t.fixture.core_snapshot(t.bid), t.fixture.scalar(t.bid, count)))
        self.check_prompts('catalog' if alternate else 'inventory')

    def test_inventory(self):
        self.inventory(False)

    def test_alternate_inventory(self):
        self.inventory(True)

    def test_crm(self):
        from scripts.crm75 import evaluate, fixture, review
        from umbrella.crm_guide import guide
        t = self.client('crm')
        fixture.seed(t)
        gym = t.gym['id']
        before = [t.fixture.core_snapshot(i) for i in (t.bid, gym)]
        prior = review.read(evaluate.ROOT/'trial5.jsonl',
                            '22f1fc3140b790c8d11169df59f7292d4d4980acc2d01c0ead6b8c0e3641a327', True, True, True)
        rows = []
        for name, families in evaluate.load_panels().items():
            t.path = f"/api/businesses/{gym if name == 'transfer' else t.bid}/crm/local-ai"
            for i, family in enumerate(families, 1):
                token = None
                for j, (question, kind, *facts) in enumerate(family, 1):
                    key = f'{name}.{i}.{j}'
                    token, new = self.turn(t, question, token, prior[key], key)
                    if kind == 'guide':
                        facts = [guide(facts[0], False)]
                    passed = new['kind'] == kind and all(x in new['answer'] for x in facts)
                    rows.append(dict(new, id=key, day=str(t.today), passed=passed))
        evaluate.compare(prior.values(), rows)
        self.assertEqual(before, [t.fixture.core_snapshot(i) for i in (t.bid, gym)])
        self.check_prompts('crm')

    def test_accounting(self):
        from scripts.accounting76 import evaluate, fixture, regression
        clients = [self.client('accounting') for _ in range(2)]
        for i, t in enumerate(clients):
            fixture.enable(t)
            fixture.seed(t, bool(i))
        before = [fixture.snapshot(t) for t in clients]
        prior = regression.reference()
        rows = []
        for name, families in evaluate.panels().items():
            alternate = name == 'transfer'
            t = clients[int(alternate)]
            for i, family in enumerate(families, 1):
                token = None
                for j, (question, rubric) in enumerate(family, 1):
                    key = f'{name}.{i}.{j}'
                    token, new = self.turn(t, question, token, prior[key], key)
                    passed = evaluate.evaluate(rubric, new, t.today, alternate)
                    rows.append(dict(new, id=key, day=str(t.today), passed=passed))
        self.assertEqual(regression.changes(rows), {})
        self.assertEqual(before, [fixture.snapshot(t) for t in clients])
        self.check_prompts('accounting')

    def test_hr(self):
        from scripts.hr77 import evaluate, fixture, regression
        t = self.client('hr')
        fixture.enable(t, t.toy)
        fixture.seed(t)
        before = fixture.snapshot(t)
        prior = regression.reference()
        cases = evaluate.index(evaluate.panels())
        rows = []
        for old in prior:
            key = old['id']
            question, rubric = cases[key]
            if key.endswith('.1'):
                token = None
            token, new = self.turn(t, question, token, old, key)
            rows.append(dict(new, id=key, passed=evaluate.grade(rubric, new)))
        self.assertEqual(evaluate.compare(prior, rows), {})
        self.assertEqual(before, fixture.snapshot(t))
        # Pin all three HR runtime files, including prompts, field order and checks.
        sources = json.loads((evaluate.ROOT/'trial4.summary.json').read_text())['sources']
        current = evaluate.hashes()
        for name in ('hr_ai', 'hr_guide', 'hr_reports'):
            path = f'operations_nerd/umbrella/{name}.py'
            self.assertEqual(current[path], sources[path], path)
