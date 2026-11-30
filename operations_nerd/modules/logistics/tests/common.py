"""Destructive test fixtures only for explicitly named disposable local DBs."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, timedelta
from itertools import count
from threading import Barrier
from unittest import mock
import os
import time
import unittest

from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from ..core import bind_reference, register_demand
from ..db import connect
from ..errors import LogisticsError
from ..migrate import initialize_database

ROUNDS = 5     # each race runs this many times
SLOW = 0.1     # seconds a slowed step waits inside its command's transaction


@contextmanager
def slowed(target, name, seconds=SLOW):
    """Delay target.name after it returns, widening the gap between a read and its write."""
    original = getattr(target, name)
    def slow(*args, **kwargs):
        result = original(*args, **kwargs)
        time.sleep(seconds)
        return result
    with mock.patch.object(target, name, slow):
        yield


class PostgresCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dsn = os.environ.get('LOGISTICS_MODULE_TEST_DATABASE_URL', '')
        if not cls.dsn:
            raise unittest.SkipTest('Run the logistics.tests.run_postgres disposable runner')
        with connect(cls.dsn) as conn:
            info = conn.execute('SELECT current_database() AS name,inet_server_addr() AS address').fetchone()
            host = conninfo_to_dict(cls.dsn).get('host', '')
            local = info['address'] is None or host in ('127.0.0.1', '::1', 'localhost')
            if not info['name'].startswith(('logistics_module_test', 'operations_test_')) or not local:
                raise RuntimeError('Test resets require a disposable local logistics_module_test database')
            initialize_database(conn, 'test-business')

    def setUp(self):
        self.conn = connect(self.dsn, 'test-business')
        tables = self.conn.execute("""SELECT tablename FROM pg_tables WHERE schemaname='logistics'
            AND tablename NOT IN ('database_identity','schema_migrations')""").fetchall()
        self.conn.execute(sql.SQL('TRUNCATE {} RESTART IDENTITY CASCADE').format(
            sql.SQL(',').join(sql.Identifier('logistics', row['tablename']) for row in tables)))
        self._keys = count(1)

    def tearDown(self):
        self.conn.close()

    def key(self, prefix='test'):
        return f'{prefix}-{next(self._keys)}'

    def newconn(self):
        return connect(self.dsn, 'test-business')

    def race(self, attempt, racers=2):
        """Run attempt(conn, n) on one connection per racer, released together by a barrier.

        Returns each racer's result, or the LogisticsError it raised, in racer order.
        Fails unless every request started before any of them finished.
        """
        barrier = Barrier(racers)
        spans = [None] * racers
        def run(n):
            with self.newconn() as conn:
                barrier.wait(timeout=10)
                start = time.monotonic()
                try:
                    return attempt(conn, n)
                except LogisticsError as exc:
                    return exc
                finally:
                    spans[n] = (start, time.monotonic())
        with ThreadPoolExecutor(max_workers=racers) as pool:
            outcomes = list(pool.map(run, range(racers)))
        self.assertLess(max(s for s, _ in spans), min(e for _, e in spans), 'the racing requests did not overlap')
        return outcomes

    def raw(self, *statements):
        """Write SQL directly, bypassing the commands, in one transaction.

        Each statement is SQL or (SQL, params); %(key)s is a request key registered
        for this write. Whatever the database rejects raises psycopg's own error.
        Returns the last row a statement returned.
        """
        key = self.key('raw')
        row = None
        with self.conn.transaction():
            self.conn.execute("INSERT INTO logistics.command_requests(idempotency_key,operation,payload) VALUES(%s,'test.raw','{}')", (key,))
            for statement in statements:
                text, params = (statement, {}) if isinstance(statement, str) else statement
                cursor = self.conn.execute(text, {'key': key, **params})
                if cursor.description:
                    row = cursor.fetchone()
        return row

    def rows(self):
        """Every row of every logistics table, to show that something wrote nothing."""
        tables = [r['tablename'] for r in self.conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='logistics' ORDER BY tablename").fetchall()]
        return {t: [r['row'] for r in self.conn.execute(sql.SQL('SELECT t::text AS row FROM {} t ORDER BY 1').format(
            sql.Identifier('logistics', t))).fetchall()] for t in tables}

    def bind(self, kind, key, snapshot=None):
        return bind_reference(self.conn, kind, key, snapshot or {'name': key}, self.key('bind'))['id']

    def demand(self, item_id, quantity, order_ref='order-1', budget_minor=None, required_by=None):
        key = self.key('demand')
        return register_demand(self.conn, external_key=key, order_ref=order_ref, item_id=item_id,
            quantity=quantity, currency='USD', required_by=required_by or date.today()+timedelta(days=30),
            budget_minor=budget_minor, idempotency_key=key)['id']
