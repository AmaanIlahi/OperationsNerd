"""Fast release checks independent of the local GPU and private workbook."""
from hashlib import sha256
import json
import unittest

from scripts.crm75.evaluate import ROOT, PANEL, TRANSFER, FIELD, COUNTER, OWNER, WORKFLOWS, compare, load_panels
from scripts.local_ai_regression import API_SUITES
from scripts.crm75.review import ARCHIVES, calendar_errors, changes, expected_ids, read, review


class RegressionTests(unittest.TestCase):
    def test_panels_and_registry(self):
        self.assertTrue({'crm', 'logistics', 'inventory'} <= API_SUITES.keys())
        self.assertEqual(len(WORKFLOWS), 24)
        questions = []
        for path, expected in [('panel.json', PANEL), ('transfer.json', TRANSFER), ('field.json', FIELD), ('counter.json', COUNTER), ('owner.json', OWNER)]:
            raw = (ROOT / path).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), expected)
            groups = json.loads(raw)
            for families in groups.values() if isinstance(groups, dict) else [groups]:
                for family in families:
                    for question, kind, *facts in family:
                        self.assertTrue(kind == 'clarify' or facts)
                        questions.append(question.strip().casefold())
        self.assertEqual(len(questions), len(set(questions)))

    def test_runner_actually_loads_every_pinned_family(self):
        panels = load_panels()
        ids = {f'{name}.{i}.{j}' for name, families in panels.items()
               for i, family in enumerate(families, 1) for j in range(1, len(family)+1)}
        self.assertEqual(ids, {key for key in expected_ids(True, True, True)
                              if not key.startswith('workbook.')})

    def test_changed_lost_duplicate_and_missing(self):
        first = dict(id='easy.1.1', kind='guide', checked=False, passed=True, answer='Advice')
        second = dict(first, id='medium.2.1', passed=False, answer='Unknown')
        before = [first, second]
        for changed in ([second], [dict(first, answer='Changed'), second],
                        [dict(first, passed=False), dict(second, passed=True)]):
            with self.assertRaises(AssertionError):
                compare(before, changed)
        with self.assertRaises(ValueError):
            compare(before, [first, first])

    def test_first_two_runs_are_preserved(self):
        before, after = [read(ROOT / (name+'.jsonl'), digest, False)
                         for name, digest in ARCHIVES.items()]
        delta = changes(before, after)
        self.assertEqual((len(delta['lost']), len(delta['gained'])), (8, 27))
        self.assertIn('challenge.5.1', delta['lost'])
        self.assertEqual(len(expected_ids(True)), 100)
        self.assertEqual(len(expected_ids(True, True)), 121)
        self.assertEqual(len(expected_ids(True, True, True)), 142)
        self.assertFalse(calendar_errors(after))
        broken = dict(after['easy.10.1'], answer='Missing date range')
        self.assertEqual(calendar_errors({'bad': broken}), ['bad'])

    def test_new_and_repeated_scores_are_separate(self):
        result = review(ROOT / 'trial4.jsonl')
        self.assertEqual(result['previous_panel']['passed'], 83)
        self.assertEqual(result['repeat_panel']['passed'], 88)
        self.assertEqual(result['new_panel']['passed'], 16)
        self.assertEqual(result['new_panel']['complete'], 11)
        self.assertEqual(result['new_panel']['followups'], 5)
        self.assertIn('counter.10.1', result['clarifications_to_read'])

    def test_calendar_windows(self):
        before = dict(id='a', day='2027-01-02', kind='report', checked=True, passed=True,
                      answer='2026-12-01 through 2026-12-31 UTC')
        after = dict(before, day='2028-03-01', answer='2028-02-01 through 2028-02-29 UTC')
        compare([before], [after])
        with self.assertRaises(AssertionError):
            compare([before], [dict(after, answer='2028-02-01 through 2028-02-28 UTC')])
