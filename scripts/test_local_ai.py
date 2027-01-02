"""Run only on a disposable PostgreSQL cluster. Add --live for the local GPU."""
import argparse
import atexit
from contextlib import ExitStack
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


def main(argv=None, *, combined_suite=None):
    import fasteners
    import pgserver
    from pgserver.postgres_server import PostgresServer
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    modules = parser.add_mutually_exclusive_group()
    modules.add_argument('--contracts', action='store_true', help='Offline host comparisons with archived decisions')
    modules.add_argument('--inventory', action='store_true')
    modules.add_argument('--crm', action='store_true')
    modules.add_argument('--accounting', action='store_true')
    modules.add_argument('--combined', action='store_true')
    modules.add_argument('--hr', action='store_true')
    parser.add_argument('--hr-output', type=Path, help='New HR transcript for a live trial')
    parser.add_argument('--accounting-output', type=Path, help='New Accounting transcript for a live trial')
    parser.add_argument('--crm-output', type=Path, help='New CRM transcript path for a live evaluation')
    parser.add_argument('--holdout', type=Path, help='New output file for the frozen inventory evaluation')
    parser.add_argument('--fixture-only', action='store_true', help='Validate the holdout database without asking questions')
    parser.add_argument('--workbook', type=Path, help='Also evaluate the pinned development questions')
    parser.add_argument('--combined-output', type=Path, help='New live combined report evidence')
    args = parser.parse_args(argv)
    if args.combined_output and not (args.live and args.combined):
        parser.error('--combined-output requires --combined --live')
    if args.contracts and args.live:
        parser.error('Offline contracts cannot run in live mode')
    if args.holdout or args.fixture_only:
        if not args.inventory or args.workbook or (args.live, bool(args.holdout)) != (not args.fixture_only, not args.fixture_only):
            parser.error('Use --inventory with either --fixture-only or --live --holdout NEWFILE')
        if args.holdout:
            args.holdout = args.holdout.resolve()
    if args.hr_output and not (args.live and args.hr):
        parser.error('--hr-output requires --hr --live')
    if args.accounting_output and not (args.live and args.accounting):
        parser.error('--accounting-output requires --accounting --live')
    if args.crm_output and not (args.live and args.crm):
        parser.error('--crm-output requires --crm --live')
    if args.workbook and not (args.live and (args.inventory or args.crm or args.accounting)):
        parser.error('--workbook requires --live with --inventory, --crm or --accounting')
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root), str(root/'operations_nerd')]
    for key in list(os.environ):
        if key.startswith(('PG', 'OPERATIONS_', 'DATABASE_', 'APP_ENV')):
            del os.environ[key]
    os.environ.update(PYTHON_DOTENV_DISABLED='1', LLM_PROVIDER='stub')
    with TemporaryDirectory(prefix='ops-ai-') as tmp, ExitStack() as stack:
        PostgresServer._lock = fasteners.InterProcessLock(str(Path(tmp)/'pg.lock'))
        server = pgserver.get_server(Path(tmp)/'data', cleanup_mode='stop')
        stack.callback(atexit.unregister, server._cleanup)
        stack.callback(server._cleanup)
        os.environ.update(OPERATIONS_TEST_DATABASE_URL=server.get_uri(), OPERATIONS_BACKUP_DIR=tmp)
        from tests_integration.test_local_ai import LocalAnalytics
        suite = LocalAnalytics
        if args.contracts:
            from tests_integration.test_local_ai_contracts import Contracts
            suite = Contracts
        if args.combined:
            from tests_integration.test_combined_ai import CombinedAI
            suite = combined_suite(CombinedAI) if combined_suite else CombinedAI
            suite.output = args.combined_output.resolve() if args.combined_output else None
        if args.hr:
            from tests_integration.test_hr_ai import HRAI
            suite = HRAI
            suite.output = args.hr_output.resolve() if args.hr_output else None
        if args.accounting:
            from tests_integration.test_accounting_ai import AccountingAI
            suite = AccountingAI
            suite.workbook = args.workbook.resolve() if args.workbook else None
            suite.output = args.accounting_output.resolve() if args.accounting_output else None
        if args.crm:
            from tests_integration.test_crm_ai import CRMTests
            suite = CRMTests
            suite.workbook = args.workbook.resolve() if args.workbook else None
            suite.output = args.crm_output.resolve() if args.crm_output else None
        if args.inventory:
            from tests_integration.test_inventory_ai import InventoryTests
            suite = InventoryTests
            if args.workbook:
                suite.workbook = args.workbook.resolve()
        if args.holdout or args.fixture_only:
            from scripts.inventory74.evaluate import run
            class FrozenInventory(InventoryTests):
                def live_smoke(self):
                    run(self.local, args.holdout)
            suite = FrozenInventory
        tests = (unittest.TestSuite([suite('live_smoke')]) if args.live or args.fixture_only
                 else unittest.defaultTestLoader.loadTestsFromTestCase(suite))
        return int(not unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful())


if __name__ == '__main__':
    sys.exit(main())
