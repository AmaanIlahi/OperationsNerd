"""Run the actual OperationsNerd local panel against fresh disposable data.

From the fork root, point --playwright to a test-only Playwright installation
with Chromium already installed. Add --inventory for the separate inventory
topic. Add --live only with the verified MLX service.

.venv/bin/python -B -m scripts.pre7_parity.native_browser \
    --playwright ../logisticsnerd/node_modules/playwright
"""
import argparse
import atexit
from contextlib import ExitStack, contextmanager
from datetime import timedelta
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep
from unittest.mock import patch

import fasteners
import pgserver
from pgserver.postgres_server import PostgresServer
import uvicorn


@contextmanager
def web_server(app):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, proxy_headers=False, log_level='warning'))
        thread = Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    yield f'http://127.0.0.1:{sock.getsockname()[1]}'
                    return
                sleep(.05)
            raise RuntimeError('Fixture web server did not start')
        finally:
            server.should_exit = True
            thread.join(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--playwright', type=Path, required=True, help='Directory containing Playwright index.mjs')
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--inventory', action='store_true', help='Test the inventory topic and scope switch too')
    parser.add_argument('--accounting', action='store_true', help='Exercise Accounting local help')
    parser.add_argument('--crm', action='store_true', help='Check the separate local CRM composer first')
    args = parser.parse_args()
    playwright = (args.playwright.resolve() / 'index.mjs').as_uri()
    driver = Path(__file__).resolve().with_suffix('.mjs')
    # Never inherit an app database, remote provider, proxy or custom service.
    env = {k:os.environ[k] for k in ('PATH', 'HOME', 'TMPDIR') if k in os.environ}
    with patch.dict(os.environ, env, clear=True), TemporaryDirectory(prefix='native-ui-') as tmp, ExitStack() as stack:
        PostgresServer._lock = fasteners.InterProcessLock(str(Path(tmp)/'pg.lock'))
        pg = pgserver.get_server(Path(tmp)/'data', cleanup_mode='stop')
        stack.callback(atexit.unregister, pg._cleanup)
        stack.callback(pg._cleanup)
        os.environ.update(OPERATIONS_TEST_DATABASE_URL=pg.get_uri(), OPERATIONS_BACKUP_DIR=tmp,
                          PYTHON_DOTENV_DISABLED='1', LLM_PROVIDER='stub')
        if args.inventory:
            os.environ['OPERATIONS_INVENTORY_AI'] = '1'
        if args.crm:
            os.environ['OPERATIONS_CRM_AI'] = '1'
        from tests_integration.test_local_ai import Decisions, LocalAnalytics
        LocalAnalytics.setUpClass()
        stack.callback(LocalAnalytics.tearDownClass)
        # Use the integration fixture's setup with its explicit inference mode.
        test = LocalAnalytics('live_smoke' if args.live else 'test_counts_by_document_and_cutoff')
        stack.callback(test.doCleanups)
        test.setUp()
        stack.callback(test.tearDown)
        test.seed()
        if args.accounting:
            from scripts.accounting76 import fixture
            os.environ['OPERATIONS_ACCOUNTING_AI'] = '1'
            fixture.enable(test)
            fixture.seed(test)
            books = fixture.snapshot(test)
        if not args.live:
            class Example(Decisions):
                async def select(self, raw):
                    answer = await super().select(raw)
                    # The example ends in a period. Verbatim evidence must
                    # include it, while the typed calendar still uses yesterday.
                    for key, field in json.loads(raw)['format'].get('properties', {}).items():
                        if answer[key] == 'yesterday' and 'yesterday.' in field['enum']:
                            answer[key] = 'yesterday.'
                    return answer

            first, follow = Example(), Decisions()
            first.evidence, first.calls = 'deliveries', []
            follow.measure, follow.calendar, follow.calls = 'refine', 'last week', []
            decisions = [first, follow, first]
            if args.inventory:
                from tests_integration.test_inventory_ai import Decisions as InventoryDecisions
                balance, guide = InventoryDecisions(), InventoryDecisions()
                balance.intent = 'balance'
                guide.intent, guide.workflow = 'guide', 'opening_stock'
                decisions.extend([balance, guide])
            if args.crm:
                from tests_integration.test_crm_ai import Worker
                decisions[:0] = [Worker(), Worker()]
            if args.accounting:
                from tests_integration.test_accounting_ai import Worker as AccountingWorker
                decisions.extend([AccountingWorker(), AccountingWorker()])
            stack.enter_context(patch('umbrella.local_ai.Inference', side_effect=decisions))
        before = test.fixture.core_snapshot(test.bid)
        commands = 'SELECT count(*) FROM logistics.command_requests'
        count = test.fixture.scalar(test.bid, commands)
        with web_server(test.app) as origin:
            config = dict(origin=origin, credentials=test.credentials, bid=test.bid, yesterday=test.yesterday,
                          inventory=args.inventory, crm=args.crm, accounting=args.accounting,
                          start=(test.today-timedelta(days=7)).isoformat())
            result = subprocess.run(['node', driver, playwright], input=json.dumps(config), text=True,
                                    stdout=subprocess.PIPE, env=env, check=True, timeout=300 if args.inventory else 180)
        if args.accounting:
            test.assertEqual(books, fixture.snapshot(test))
        test.assertEqual(before, test.fixture.core_snapshot(test.bid))
        test.assertEqual(count, test.fixture.scalar(test.bid, commands))
        print(json.dumps(dict(inference='live' if args.live else 'fixture', unchanged=True,
                              **json.loads(result.stdout)), indent=2))


if __name__ == '__main__':
    main()
