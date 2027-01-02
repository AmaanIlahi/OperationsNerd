"""One real login across all modules. Only the owner setup uses the test API."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from scripts.combined78 import fixture
from scripts.pre7_parity.native_browser import web_server
from scripts.test_local_ai import main


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--playwright', required=True, type=Path)
    parser.add_argument('--olist', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--connected', action='store_true', help='Run one business day with owner actions')
    mode.add_argument('--fresh', action='store_true', help='Use the second panel with different quantities and balances')
    args = parser.parse_args()
    args.playwright = args.playwright.resolve()
    args.output = args.output.resolve()
    amounts = fixture.volumes(args.olist)

    if args.fresh:
        amounts.reverse()

    def walk(case):
        t = case.t
        if args.fresh:
            doc = t.fixture.scalar(t.bid, "SELECT id FROM accounting.documents WHERE number='N-1'")
            fixture.books.command(t, 'record_invoice_payment', document_id=doc, amount_minor=1321,
                                  cash_account_id=t.codes['1000'], payment_date=t.yesterday, reference='Fresh')
            t.record('Item', {'Name':'Spare wire', 'SKU':'WIRE-F', 'Unit':'each'})
            t.command('sync_records', {})
        before = fixture.snapshot(t)
        with web_server(t.app) as origin:
            config = dict(origin=origin, credentials=t.credentials, bid=t.bid, day=str(t.today), volumes=amounts, fresh=args.fresh, connected=args.connected)
            result = subprocess.run(['node', Path(__file__).with_suffix('.mjs'),
                                     (args.playwright.resolve()/'index.mjs').as_uri()],
                                    input=json.dumps(config), text=True, stdout=subprocess.PIPE,
                                    check=True, timeout=1200)
        after = fixture.snapshot(t)
        if args.connected:
            case.assertEqual(before[0][1:], after[0][1:])
            case.assertEqual(before[2], after[2])
            case.assertEqual(len(after[0][0]['payments']), len(before[0][0]['payments'])+1)
            case.assertEqual(len(after[1][0]['shifts']), len(before[1][0]['shifts'])+1)
            case.assertEqual(t.fixture.scalar(t.bid, """SELECT count(*) FROM accounting.payments p
                JOIN accounting.documents d ON d.id=p.document_id WHERE d.number='N-1'
                AND p.amount_minor=1321 AND p.payment_date=%s AND d.party_record_id=%s""",
                (t.yesterday, t.customer['id'])), 1)
            depot = t.reference(t.workspace(), 'location', 'South Depot')['id']
            case.assertEqual(t.fixture.scalar(t.bid, """SELECT count(*) FROM hr.shifts s
                JOIN logistics.core_bindings b ON b.external_key=%s || s.location_record_id::text
                WHERE b.id=%s AND s.work_date=%s""",
                (f"core:{t.bid}:{t.entities['Location']['key']}:", depot, t.today)), 1)
        else:
            case.assertEqual(before, after)
        evidence = json.loads(result.stdout)
        with args.output.open('x') as stream:
            json.dump(evidence, stream, indent=2, ensure_ascii=False)
            stream.write('\n')
        case.assertTrue(all(row['passed'] for row in evidence['turns']), 'Review missed turns')

    def suite(base):
        class Browser(base):
            volumes = amounts
            live_smoke = walk
        return Browser

    return main(['--combined', '--live'], combined_suite=suite)


if __name__ == '__main__':
    sys.exit(run())
