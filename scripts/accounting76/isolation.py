"""Check the inference boundary independently of case selection and scoring."""
from pathlib import Path
import re
import unicodedata


def normalize(text):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFKC', text).casefold()))


def check(groups):
    root = Path(__file__).resolve().parents[2]/'operations_nerd'/'umbrella'
    sources = [root/name for name in ('accounting_ai.py','accounting_guide.py','accounting_reports.py')]
    raw = '\n'.join(p.read_text() for p in sources)
    runtime = normalize(raw)
    if re.search(r'\b(?:accounting76|scripts|workbook|trial\d+|panel\.json|field\.json|Q\d+)\b', raw, re.I):
        raise AssertionError('Evaluation dependency in Accounting runtime')
    for families in groups.values():
        for family in families:
            for question, _ in family:
                if normalize(question) in runtime:
                    raise AssertionError('Evaluation question appears in Accounting runtime')
    for literal in ('Toy Customer', 'Toy Supplier', 'Indigo Clay', '2024-02-29', '120.35', '180.25'):
        if literal in raw:
            raise AssertionError('Fixture literal appears in Accounting runtime')
