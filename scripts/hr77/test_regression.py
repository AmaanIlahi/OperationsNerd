"""Independent HR arithmetic, evidence isolation and cross-module guards."""
from datetime import date, timedelta
from random import Random
import sys
import unittest
from unittest.mock import patch

from scripts.hr77 import evaluate
from scripts.local_ai_regression import API_SUITES, live_commands


class Guards(unittest.TestCase):
    def test_api_registry_covers_local_routes(self):
        from scripts.test_local_ai import main
        import inspect
        with patch.object(sys, 'path', [str(evaluate.REPO/'operations_nerd'), *sys.path]):
            from umbrella.routes import router
        names = [r.path.split('/')[-2] for r in router.routes if r.path.endswith('/local-ai')]
        self.assertCountEqual(names, list(API_SUITES))
        self.assertTrue({'logistics','inventory','crm','accounting','hr'} <= API_SUITES.keys())
        self.assertTrue(API_SUITES.keys() <= dict(live_commands()).keys())
        for name, flags in API_SUITES.items():
            if name != 'logistics':
                self.assertEqual(flags, ('--'+name,))
                self.assertIn("modules.add_argument('--"+name+"'", inspect.getsource(main))

    def test_questions_and_rubrics_stay_out_of_runtime(self):
        groups = evaluate.panels()
        cases = evaluate.index(groups)
        self.assertEqual(len(cases), 112)
        self.assertEqual(len(set(q.casefold() for q, _ in cases.values())), len(cases))
        source = '\n'.join(p.read_text() for p in
                           (evaluate.REPO/'operations_nerd/umbrella').glob('hr_*.py'))
        self.assertNotRegex(source, r'scripts\.|hr77|panel\.json|trial\d|CedarSecret|ZZ9382')
        for q, key in cases.values():
            self.assertNotIn(q.lower(), source.lower())
            if ':' in key:
                self.assertTrue(evaluate.fields(key))
            else:
                self.assertIn(key, set(evaluate.FACTS)|set(evaluate.LIMITS)|{'ambiguous','invalid','restricted'})

    def test_same_score_and_changed_failures(self):
        first = dict(id='a', passed=True, kind='guide', checked=False, answer='First')
        second = dict(first, id='b', passed=False, answer='Second')
        old = [first, second]
        delta = evaluate.compare(old, [dict(first, passed=False), dict(second, passed=True)])
        self.assertEqual(delta, dict(lost=['a'], gained=['b']))
        self.assertEqual(evaluate.compare(old, [first, dict(second, answer='Other')]), dict(changed=['b']))
        for changed in ([first], [second, first], [first, first]):
            with self.assertRaises(ValueError):
                evaluate.compare(old, changed)

    def test_accounting_closeout_and_calendar(self):
        from scripts.accounting76.regression import changes, reference, normalized
        from scripts.accounting76.evaluate import expected
        rows = list(reference().values())
        self.assertEqual((len(rows), sum(r['passed'] for r in rows)), (198,183))
        self.assertEqual(changes(rows), {})
        changed = [dict(r) for r in rows]
        changed[0]['answer'] += '!'
        self.assertEqual(changes(changed), {'changed_same_grade':['easy.1.1']})
        with self.assertRaises(ValueError):
            changes(rows[:-1]+[rows[0]])
        old = next(r for r in rows if r['id']=='medium.12.1')
        day = date(2028,3,3)
        when, balance, party = expected('ar:now', day, False)
        new = dict(old, day=str(day), answer=f'USD · {when} · posted books\n{balance}\n{party}')
        self.assertEqual(normalized(old,'ar:now')['answer'], normalized(new,'ar:now')['answer'])
        with self.assertRaises(ValueError):
            normalized(dict(new,answer=new['answer'].replace('days late','day late')), 'ar:now')


class Examples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(sys, 'path', [str(evaluate.REPO/'operations_nerd'), *sys.path]):
            from umbrella import hr_reports
        cls.r = hr_reports

    def test_generated_operands_against_independent_calculators(self):
        rng = Random(77)
        for _ in range(250):
            balance = rng.randint(0, 200000)
            held = rng.randint(0, balance)
            start = date(1990,1,1)+timedelta(days=rng.randrange(25000))
            last = start + timedelta(days=rng.randint(3,400))
            stamps = [f'{n//60:02}:{n%60:02}' for n in
                      sorted(rng.sample(range(1440),2))+sorted(rng.sample(range(1440),2))]
            cases = [('available', [f'{held/2:g}',f'{balance/2:g}'], f'available:{balance}:{held}'),
                     ('weekdays', [str(start),str(last)], f'days:{start}:{last}'),
                     ('proration', [str(start),f'{balance/2:g}'], f'grant:{balance}:{start}'),
                     ('overlap', stamps, 'shifts:'+':'.join(stamps))]
            for task, values, key in cases:
                tokens = self.r.evidence(' '.join(values), task)
                plan = self.r.resolve(task, tokens, assignment='pending')
                self.assertTrue(evaluate.grade(key, dict(answer=self.r.calculate(plan), checked=True, kind='report')), key)

    def test_reject_bad_values_or_implicit_edits(self):
        for task, values in [('available','8.25 and 2'), ('available','2 and 3'), ('available','5 hours and 2'),
                             ('available','1 and -0.5'), ('available','2 plus 2 and 3'), ('available','4 and 0.25'),
                             ('available','5.0 and 1/2'), ('available','3% and 1'), ('available','2e2 and 3'),
                             ('available','3.5.5 and 3'), ('available','1,250 and 1'), ('weekdays','2027-13-01 2027-12-05'),
                             ('weekdays','2028-02-29 2027-02-20'), ('weekdays','2024-01-01 2050-01-01'),
                             ('weekdays','2024-01-01 2024-01-02 half day'), ('proration','2028-01-01 100001'),
                             ('overlap','08:00 19:00 22:00 05:00'), ('overlap','07:60 08:00 09:16 09:33')]:
            with self.assertRaises(self.r.Unclear, msg=values):
                self.r.calculate(self.r.resolve(task, self.r.evidence(values, task), assignment='balance'))
        old = self.r.Example('available', (8,1))
        with self.assertRaises(self.r.Unclear):
            self.r.resolve('available', ['3'], old, 'unknown')
        with self.assertRaises(self.r.Unclear):
            self.r.resolve('proration', ['3'], old, 'allowance')
        self.assertEqual(self.r.resolve('available',['2.5'],old,'pending').values,(8,5))
        self.assertEqual(old.values, (8,1))

    def test_policy_scope_vetoes(self):
        for bad in ('"xy" and "yz"', 'code xyz last month', 'code "xyz" for branch A',
                    'code xyz only', 'code a in 2024', 'code XYZ', 'code x-beta', 'code x.2', 'code x for our supervisor', 'code x for Jules', 'code xy and code ab', 'unquoted'):
            with self.assertRaises(self.r.Unclear, msg=bad):
                self.r.policy_code(bad)
        for good in ('code alpha_42', 'code "alpha_42"', '"alpha_42"'):
            self.assertEqual(self.r.policy_code(good), 'alpha_42')
