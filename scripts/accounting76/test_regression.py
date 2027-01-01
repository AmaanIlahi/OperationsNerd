"""Offline gates. No owner records, workbook or MLX service required."""
from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from scripts.accounting76.evaluate import KEYS, expected, panels
from scripts.local_ai_regression import API_SUITES, live_commands


class Guards(unittest.TestCase):
    def test_panels_and_coverage(self):
        from scripts.accounting76.isolation import check
        groups = panels()
        check(groups)
        ids = {f'{p}.{i}.{j}' for p, families in groups.items()
               for i, family in enumerate(families, 1) for j in range(1, len(family)+1)}
        self.assertEqual((len(ids), len(KEYS)), (129 + 29 + 40, 29))
        self.assertEqual(sum(map(len, groups.values())), 102 + 20 + 27)
        questions = [q.casefold() for families in groups.values() for f in families for q, _ in f]
        self.assertEqual(len(set(questions)), len(questions))
        self.assertTrue({'logistics', 'inventory', 'crm', 'accounting'} <= API_SUITES.keys())
        with patch.dict(API_SUITES, future=('--future',)):
            runs = dict(live_commands())
            self.assertTrue(API_SUITES.keys() <= runs.keys())
            self.assertIn('inventory-catalog', runs)
            for name, flags in API_SUITES.items():
                if name != 'inventory':
                    self.assertEqual(runs[name], ('scripts/test_local_ai.py', *flags, '--live'))

    def test_fixed_dates(self):
        with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[2]/'operations_nerd'), *sys.path]):
            from umbrella.accounting_reports import resolve, Unclear, money
        today = date(2024, 3, 1)
        for phrase in ('last month', 'Feb 2024', '2024-02', '2024-02-01 through 2024-02-29'):
            result = resolve('profit', phrase, today)
            self.assertEqual((result.start, result.end), (date(2024,2,1), date(2024,2,29)))
        for phrase in ('2024-02-30', '2024-02-29 through 2024-02-01', '2025-01',
                       'last quarter', 'last 13 months', 'last 0 months', 'by location only', 'yesterday and last month'):
            with self.assertRaises(Unclear, msg=phrase):
                resolve('profit', phrase, today)
        series = resolve('flow', 'over the last six months', today)
        self.assertEqual((series.start, series.end), (date(2023,9,1), date(2024,2,29)))
        self.assertTrue(series.monthly)
        self.assertEqual(money(-1), '-0.01')
        self.assertEqual(money(10000000000000001), '100,000,000,000,000.01')
        self.assertEqual(expected('ar:eight', today, False)[-1], '2024-02-29 · 50.02')

    def test_same_score_cannot_hide_regression(self):
        from scripts.accounting76.review import compare
        row = dict(passed=True, checked=True, answer='1.00', kind='report')
        failed = dict(passed=False, checked=False, answer='Unknown', kind='clarify')
        prior = dict(a=row, b=failed, c=row)
        current = dict(a=failed, b=row, c=dict(row, answer='2.00'))
        self.assertEqual(compare(prior, current), dict(lost=['a'], gained=['b'], changed_same_grade=['c']))
        with self.assertRaises(ValueError):
            compare(prior, dict(a=row))

    def test_development_evidence(self):
        from hashlib import sha256
        from scripts.accounting76.review import load
        from scripts.accounting76.evaluate import ROOT
        path = ROOT/'trial1.jsonl'
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),
                         '79b867727a838186683a8d17f4e44514390c09e1202ca2863db12592a79dd86e')
        rows = load(path)
        self.assertEqual(len(rows), 97)
        self.assertEqual(sum(r['passed'] for r in rows.values()), 38)

        path = ROOT/'trial2.jsonl'
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),
                         '80e87423e7c6aebc20c65982b7cdb2f5d5479a038a14674df07db237355b93be')
        second = load(path)
        from scripts.accounting76.review import compare
        delta = compare(rows, second)
        self.assertEqual(delta['lost'], ['medium.4.2', 'medium.4.3'])
        self.assertEqual(len(delta['gained']), 48)
        self.assertFalse([r for r in second.values() if r['checked'] and not r['passed']])

        path = ROOT/'trial3.jsonl'
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),
                         'b04b82114cf0f22a6ac0f64df77302a20f18e102d459473f3c03add3f1dcb9c4')
        third = load(path)
        self.assertEqual(len(third), 118)
        self.assertEqual(sum(r['passed'] for r in third.values()), 102)
        self.assertEqual({k for k, r in third.items() if r['checked'] and not r['passed']},
                         {'safety.8.1', 'transfer.9.2', 'field.14.1'})

    def test_fresh_and_repeated_results_stay_separate(self):
        from hashlib import sha256
        from scripts.accounting76.evaluate import ROOT
        from scripts.accounting76.review import load, breakdown, prior_losses
        path = ROOT/'trial4.jsonl'
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),
                         'befd82857994e0a21c02037df51881a6fd1d47e146843a4bafd6ad4f2d594f4b')
        current, prior = load(path), load(ROOT/'trial3.jsonl')
        fresh = breakdown({k: v for k, v in current.items() if k not in prior})
        self.assertEqual((fresh['passed'], fresh['turns'], fresh['complete'], fresh['conversations']),
                         (12, 17, 11, 14))
        self.assertEqual(len(prior_losses(current, [prior])), 15)
        self.assertEqual(prior_losses({'a': dict(passed=False)},
                                      [{'a': dict(passed=True)}, {'a': dict(passed=False)}]), ['a'])

    def test_conversation_inventory_and_topic_breakdown(self):
        from scripts.accounting76.conversations import cases, topic_summary
        from scripts.accounting76.evaluate import ROOT
        questions = cases()
        self.assertEqual(len(questions['reworded']), 29)
        self.assertEqual(sum(map(len, questions['daily'])), 22)
        result = topic_summary(ROOT/'trial4.jsonl')
        self.assertEqual((result['guidance']['passed'], result['guidance']['turns']), (26,29))
        self.assertEqual((result['reads']['passed'], result['reads']['turns']), (14,28))
        self.assertEqual((result['related']['followups_passed'], result['related']['followups']), (7,14))
        self.assertEqual(result['no_variants'], ['cogs','delete','payroll','reconcile'])

    def test_completed_retry_keeps_prior_passes_visible(self):
        from scripts.accounting76.evaluate import ROOT
        from scripts.accounting76.review import load, earlier_trials, prior_losses
        from scripts.accounting76.compare_families import compare
        path = ROOT/'trial5b.jsonl'
        history = earlier_trials(path)
        self.assertEqual(len(history), 4)
        self.assertEqual(len(prior_losses(load(path), history)), 5)
        result = compare(path, ROOT/'conversations-v5.jsonl')
        self.assertEqual(result['both'], 25)
        self.assertEqual(result['daily']['complete'], 9)
