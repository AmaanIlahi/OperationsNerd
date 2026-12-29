"""No model calls: authoritative CRM records through the Logistics host seam."""
from datetime import date, datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import unittest
from threading import Event
from unittest.mock import patch

from fastapi import HTTPException
from agentic import records, store
from db import db as d
from db.postgres import CORE_WRITE_LOCK
from db.runtime import database_scope
from modules.logistics import core, db, migrate
from modules.logistics.errors import AuthorizationError, Conflict, NotFound, ValidationError
from umbrella import lifecycle, logistics_adapter as adapter
from umbrella.bindings import validate_bindings


BINDINGS = {
    'supplier': {'entity': 'crm_supplier', 'fields': {'name': 'f_supplier_name'}},
    'customer': {'entity': 'crm_customer', 'fields': {'name': 'f_customer_name', 'address': 'f_customer_address'}},
    'item': {'entity': 'crm_item', 'fields': {'name': 'f_item_name', 'sku': 'f_item_sku', 'unit': 'f_item_unit'}},
    'location': {'entity': 'crm_location', 'fields': {'name': 'f_location_name', 'address': 'f_location_address'}},
    'order': {'entity': 'crm_order', 'fields': {'number': 'f_order_number', 'currency': 'f_order_currency'},
              'links': {'customer': 'l_order_customer'}},
    'order_line': {'entity': 'crm_order_line',
        'fields': {'quantity': 'f_line_quantity', 'unit_price_minor': 'f_line_price', 'required_by': 'f_line_required', 'budget_minor': 'f_line_budget'},
        'links': {'order': 'l_line_order', 'item': 'l_line_item'}},
}


class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.url = os.getenv('OPERATIONS_ADAPTER_TEST_DATABASE_URL')
        if not cls.url:
            raise unittest.SkipTest('Set OPERATIONS_ADAPTER_TEST_DATABASE_URL to a disposable local operations_test_* database')
        with d.raw_postgres_conn(cls.url) as conn:
            info = conn.execute('SELECT current_database(),inet_server_addr()').fetchone()
            if not info[0].startswith('operations_test_') or (info[1] is not None and str(info[1]) not in ('127.0.0.1', '::1')):
                raise RuntimeError('Adapter tests require an explicitly disposable local database')
        cls.environment = patch.dict(os.environ, {'OPERATIONS_DATABASE_URL': cls.url, 'OPERATIONS_UMBRELLA_ENABLED': '1'})
        cls.environment.start()
        d.init_db(cls.url)
        cls.spec = json.loads((Path(__file__).parents[2]/'agentic/templates/toy_store.json').read_text())

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'environment'):
            cls.environment.stop()

    def setUp(self):
        self.scope = database_scope(self.url)
        self.scope.__enter__()
        with d.raw_postgres_conn() as conn:
            conn.execute('DROP SCHEMA IF EXISTS logistics CASCADE')
            conn.execute('TRUNCATE core.businesses,core.accounts RESTART IDENTITY CASCADE')
        with d.get_conn() as conn:
            lifecycle.ensure_schema(conn)
            conn.execute('DELETE FROM nerd_frozen_records')
            conn.execute('DELETE FROM nerd_installations')
            self.aid = store.create_account(conn, 'owner@example.test', 'test-only')
            self.bid = store.create_business_with_version_1(conn, self.aid, 'Toyland', 'toy_store', self.spec)
        self.item = self.create('crm_item', {'f_item_name': 'Chair', 'f_item_sku': 'CHAIR-1', 'f_item_unit': 'each'})
        self.supplier = self.create('crm_supplier', {'f_supplier_name': 'Supplier A'})
        self.customer = self.create('crm_customer', {'f_customer_name': 'Customer A', 'f_customer_address': '123 Toy Street'})
        self.location = self.create('crm_location', {'f_location_name': 'Warehouse'})
        self.order = self.create('crm_order', {'f_order_number': 'TOY-1', 'f_order_currency': 'USD', 'l_order_customer': self.customer})
        self.line = self.create('crm_order_line', self.line_values())
        with d.get_conn() as conn:
            conn.execute("INSERT INTO nerd_installations(nerd_id,version,status,bindings_json,proposal_id) VALUES('logistics','0.1.0','enabling',?,'test')", (json.dumps(validate_bindings(self.spec, BINDINGS)),))
        with d.raw_postgres_conn() as conn:
            migrate.initialize_database(conn, f'business:{self.bid}')
        adapter.sync_records(self.aid, self.bid, BINDINGS, 'enable:test')
        with d.get_conn() as conn:
            conn.execute("UPDATE nerd_installations SET status='enabled' WHERE nerd_id='logistics'")

    def tearDown(self):
        self.scope.__exit__(None, None, None)

    def create(self, entity, values):
        return records.create_record(self.aid, self.bid, entity, values)['id']

    def line_values(self, **changes):
        values = {'f_line_quantity': 2, 'f_line_price': 1000,
            'f_line_required': (date.today()+timedelta(days=7)).isoformat(),
            'l_line_order': self.order, 'l_line_item': self.item}
        return values | changes

    def counts(self):
        with d.raw_postgres_conn() as conn:
            return conn.execute('''SELECT (SELECT count(*) FROM logistics.demand_lines),
                (SELECT count(*) FROM core.nerd_frozen_records),
                (SELECT count(*) FROM logistics.command_requests)''').fetchone()

    def test_read_workspace_uses_host_records_and_never_synchronizes(self):
        before = self.counts()
        result = adapter.workspace(self.aid, self.bid, BINDINGS)
        self.assertEqual(self.counts(), before)
        self.assertEqual(result['orders'][0]['order_number'], 'TOY-1')
        self.assertEqual(result['orders'][0]['customer_name'], 'Customer A')
        self.assertFalse(result['orders'][0]['submitted'])
        records.update_record(self.aid, self.bid, 'crm_item', self.item, {'f_item_name': 'Renamed chair'})
        changed = adapter.workspace(self.aid, self.bid, BINDINGS)
        item = next(row for row in changed['references'] if row['kind'] == 'item')
        self.assertEqual(item['snapshot']['name'], 'Renamed chair')
        with d.raw_postgres_conn() as conn:
            self.assertIsNone(conn.execute("SELECT to_regclass('logistics.record_items')").fetchone()[0])
            self.assertIsNone(conn.execute("SELECT to_regclass('logistics.record_customer_orders')").fetchone()[0])

    def test_order_submission_replays_and_freezes_header_lines_and_new_links(self):
        first = adapter.submit_order(self.aid, self.bid, BINDINGS, self.order, 'order-submit')
        self.assertEqual(first, adapter.submit_order(self.aid, self.bid, BINDINGS, self.order, 'order-submit'))
        self.assertEqual(first['demands'][0]['quantity'], 2)
        self.assertEqual(self.counts()[:2], (1, 2))
        with self.assertRaises(Conflict):
            adapter.submit_order(self.aid, self.bid, BINDINGS, self.order, 'second-submit')
        for entity, identifier, changes in (
            ('crm_order', self.order, {'f_order_number': 'changed'}),
            ('crm_order_line', self.line, {'f_line_quantity': 3}),
        ):
            with self.assertRaises(records.RecordError) as error:
                records.update_record(self.aid, self.bid, entity, identifier, changes)
            self.assertEqual(error.exception.status, 409)
        with self.assertRaises(records.RecordError) as error:
            self.create('crm_order_line', self.line_values())
        self.assertEqual(error.exception.status, 409)

    def test_invalid_later_line_rolls_back_demand_freezing_and_request(self):
        second = self.create('crm_order_line', self.line_values(f_line_quantity=3))
        with d.get_conn() as conn:
            d.set_entity_attributes(conn, 'crm_order_line', second, {'f_line_quantity': 1.5})
        before = self.counts()
        with self.assertRaises(ValidationError):
            adapter.submit_order(self.aid, self.bid, BINDINGS, self.order, 'fixable-order')
        self.assertEqual(self.counts(), before)
        records.update_record(self.aid, self.bid, 'crm_order_line', second, {'f_line_quantity': 3})
        result = adapter.submit_order(self.aid, self.bid, BINDINGS, self.order, 'fixable-order')
        self.assertEqual(len(result['demands']), 2)

    def test_raw_operational_numbers_are_exact_before_generic_coercion(self):
        for value in ('1,5', '1.5', '1e3', 1.5, True):
            with self.assertRaises(records.RecordError) as error:
                records.update_record(self.aid, self.bid, 'crm_order_line', self.line, {'f_line_quantity': value})
            self.assertEqual(error.exception.status, 422)
        result = records.update_record(self.aid, self.bid, 'crm_order_line', self.line,
            {'f_line_quantity': '9007199254740993'})
        self.assertEqual(result['values']['f_line_quantity'], 9007199254740993)
        self.assertIs(type(result['values']['f_line_quantity']), int)

    def test_item_sku_unique_and_unit_immutable_after_operational_use(self):
        with self.assertRaises(records.RecordError):
            self.create('crm_item', {'f_item_name': 'Other', 'f_item_sku': 'CHAIR-1', 'f_item_unit': 'each'})
        adapter.submit_order(self.aid, self.bid, BINDINGS, self.order, 'use-item')
        with self.assertRaises(records.RecordError):
            records.update_record(self.aid, self.bid, 'crm_item', self.item, {'f_item_unit': 'box'})
        records.update_record(self.aid, self.bid, 'crm_item', self.item, {'f_item_name': 'Display rename'})

    def test_projected_item_identity_is_immutable_before_use_and_after_disable(self):
        self.assertEqual(self.counts()[0], 0)
        for changes in ({'f_item_unit': 'box'}, {'f_item_sku': 'REINTERPRETED'}):
            with self.assertRaises(records.RecordError) as error:
                records.update_record(self.aid, self.bid, 'crm_item', self.item, changes)
            self.assertEqual(error.exception.status, 422)
        with d.get_conn() as conn:
            conn.execute("UPDATE nerd_installations SET status='disabled' WHERE nerd_id='logistics'")
        for changes in ({'f_item_unit': 'box'}, {'f_item_sku': 'REINTERPRETED'}):
            with self.assertRaises(records.RecordError) as error:
                records.update_record(self.aid, self.bid, 'crm_item', self.item, changes)
            self.assertEqual(error.exception.status, 422)
        updated = records.update_record(self.aid, self.bid, 'crm_item', self.item, {'f_item_name': 'Still editable display name'})
        self.assertEqual(updated['values']['f_item_name'], 'Still editable display name')

    def test_strict_command_allowlist_and_server_actor(self):
        for operation, payload in (
            ('bind_reference', {'kind': 'actor'}),
            ('approve_purchase_order', {'purchase_order_id': 1, 'actor_id': 999, 'idempotency_key': 'injected'}),
            ('create_purchase_order', {'supplier_id': True, 'currency': 'USD', 'idempotency_key': 'bool'}),
        ):
            with self.assertRaises(ValidationError):
                adapter.invoke(self.aid, self.bid, BINDINGS, operation, payload)
        with self.assertRaises(NotFound):
            adapter.workspace(self.aid+999, self.bid, BINDINGS)
        with self.assertRaises(AuthorizationError):
            adapter.workspace(self.aid, self.bid+999, BINDINGS)

    def test_supplier_revision_keeps_historical_snapshot(self):
        first = adapter.workspace(self.aid, self.bid, BINDINGS)
        old = next(row for row in first['references'] if row['kind'] == 'supplier')
        records.update_record(self.aid, self.bid, 'crm_supplier', self.supplier, {'f_supplier_name': 'Supplier renamed'})
        adapter.sync_records(self.aid, self.bid, BINDINGS, 'supplier-revision')
        result = adapter.workspace(self.aid, self.bid, BINDINGS)
        revisions = [row for row in result['references'] if row['kind'] == 'supplier']
        self.assertEqual(len(revisions), 2)
        self.assertEqual(next(row for row in revisions if row['id'] == old['id'])['snapshot']['name'], 'Supplier A')
        self.assertEqual(next(row for row in revisions if row['valid_to'] is None)['snapshot']['name'], 'Supplier renamed')

    def test_supplier_sync_retries_and_a_b_a_under_same_parent_request_key(self):
        records.update_record(self.aid, self.bid, 'crm_supplier', self.supplier, {'f_supplier_name': 'Supplier B'})
        adapter.sync_records(self.aid, self.bid, BINDINGS, 'one-parent-sync')
        before_replay = self.counts()
        adapter.sync_records(self.aid, self.bid, BINDINGS, 'one-parent-sync')
        self.assertEqual(self.counts(), before_replay)
        records.update_record(self.aid, self.bid, 'crm_supplier', self.supplier, {'f_supplier_name': 'Supplier A'})
        adapter.sync_records(self.aid, self.bid, BINDINGS, 'one-parent-sync')
        workspace = adapter.workspace(self.aid, self.bid, BINDINGS)
        suppliers = [row for row in workspace['references'] if row['kind'] == 'supplier']
        self.assertEqual([row['snapshot']['name'] for row in suppliers], ['Supplier A', 'Supplier B', 'Supplier A'])
        self.assertEqual([row['valid_to'] is None for row in suppliers], [False, False, True])

    def test_commands_require_authoritative_current_references_but_preserve_replay(self):
        result = adapter.workspace(self.aid, self.bid, BINDINGS)
        supplier = next(row['id'] for row in result['references'] if row['kind'] == 'supplier')
        location = next(row['id'] for row in result['references'] if row['kind'] == 'location')
        payload = {'supplier_id': supplier, 'currency': 'USD', 'idempotency_key': 'draft-once'}
        first = adapter.invoke(self.aid, self.bid, BINDINGS, 'create_purchase_order', payload)
        records.update_record(self.aid, self.bid, 'crm_supplier', self.supplier, {'f_supplier_name': 'New current supplier name'})
        self.assertEqual(adapter.invoke(self.aid, self.bid, BINDINGS, 'create_purchase_order', payload), first)
        with self.assertRaises(Conflict):
            adapter.invoke(self.aid, self.bid, BINDINGS, 'create_purchase_order', payload | {'idempotency_key': 'stale-draft'})
        with d.raw_postgres_conn() as conn:
            db.prepare_connection(conn, f'business:{self.bid}')
            fake = core.bind_reference(conn, 'item', 'local:items:999', {'name': 'Unmapped item'}, 'trusted-test-only')
        with self.assertRaises(ValidationError):
            adapter.invoke(self.aid, self.bid, BINDINGS, 'open_stock', {'item_id': fake['id'], 'location_id': location,
                'quantity': 2, 'source_ref': 'opening count', 'idempotency_key': 'unmapped-opening'})

    def _refs(self):
        result = adapter.workspace(self.aid, self.bid, BINDINGS)
        return (next(r['id'] for r in result['references'] if r['kind'] == 'item'),
                next(r['id'] for r in result['references'] if r['kind'] == 'location'))

    def _invoke(self, operation, payload):
        return adapter.invoke(self.aid, self.bid, BINDINGS, operation, payload)

    def _reservation(self, quantity=2, key='res'):
        item, location = self._refs()
        self._invoke('open_stock', {'item_id': item, 'location_id': location, 'quantity': 5,
                                    'source_ref': 'count', 'idempotency_key': key + '-open'})
        demand = adapter.submit_order(self.aid, self.bid, BINDINGS, self.order, key + '-order')['demands'][0]
        reserved = self._invoke('reserve', {'item_id': item, 'quantity': quantity, 'order_ref': demand['external_key'],
            'demand_line_id': demand['id'], 'location_id': location, 'idempotency_key': key})
        return item, location, reserved

    def test_track_lots_command_turns_on_lot_tracking_for_the_ui_lot_fields(self):
        item, location = self._refs()
        with self.assertRaises(ValidationError):
            self._invoke('open_stock', {'item_id': item, 'location_id': location, 'quantity': 3, 'source_ref': 'count',
                'lot_number': 'L1', 'expiry_date': '2027-01-31', 'idempotency_key': 'before-tracking'})
        self.assertEqual(self._invoke('track_lots', {'item_id': item, 'idempotency_key': 'track-1'}),
                         {"item_id": item, "lot_tracked": True})
        opened = self._invoke('open_stock', {'item_id': item, 'location_id': location, 'quantity': 3, 'source_ref': 'count',
            'lot_number': 'L1', 'expiry_date': '2027-01-31', 'idempotency_key': 'after-tracking'})
        self.assertEqual((opened['lot_number'], opened['expiry_date']), ('L1', '2027-01-31'))
        self.assertIsNotNone(opened['lot_id'])

    def test_track_lots_replay_with_the_same_key_adds_no_second_tracking_row(self):
        item, _ = self._refs()
        first = self._invoke('track_lots', {'item_id': item, 'idempotency_key': 'track-replay'})
        self.assertEqual(first, self._invoke('track_lots', {'item_id': item, 'idempotency_key': 'track-replay'}))
        with d.raw_postgres_conn() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM logistics.stock_lot_tracking').fetchone()[0], 1)

    def test_track_lots_a_second_time_with_a_new_key_does_not_duplicate_tracking(self):
        item, _ = self._refs()
        self._invoke('track_lots', {'item_id': item, 'idempotency_key': 'track-a'})
        self.assertTrue(self._invoke('track_lots', {'item_id': item, 'idempotency_key': 'track-b'})['lot_tracked'])
        with d.raw_postgres_conn() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM logistics.stock_lot_tracking').fetchone()[0], 1)

    def test_track_lots_is_refused_once_the_item_has_untracked_stock(self):
        item, location = self._refs()
        self._invoke('open_stock', {'item_id': item, 'location_id': location, 'quantity': 1, 'source_ref': 'count',
                                    'idempotency_key': 'plain-open'})
        with self.assertRaises(Exception) as error:
            self._invoke('track_lots', {'item_id': item, 'idempotency_key': 'too-late'})
        self.assertTrue(type(error.exception).__module__.startswith('modules.logistics'))

    def test_track_lots_requires_an_authoritative_mapped_item(self):
        with d.raw_postgres_conn() as conn:
            db.prepare_connection(conn, f'business:{self.bid}')
            fake = core.bind_reference(conn, 'item', 'local:items:777', {'name': 'Unmapped'}, 'trusted-test-only')
        with self.assertRaises(ValidationError):
            self._invoke('track_lots', {'item_id': fake['id'], 'idempotency_key': 'unmapped-track'})

    def test_release_reservation_command_frees_the_reserved_stock(self):
        item, location, reserved = self._reservation(2)
        before = adapter.workspace(self.aid, self.bid, BINDINGS)['stock'][0]
        self.assertEqual((before['reserved'], before['available']), (2, 3))
        result = self._invoke('release_reservation', {'reservation_id': reserved['reservation_id'], 'idempotency_key': 'rel'})
        self.assertEqual((result['status'], result['released']), ('released', 2))
        after = adapter.workspace(self.aid, self.bid, BINDINGS)['stock'][0]
        self.assertEqual((after['reserved'], after['available']), (0, 5))

    def test_release_reservation_replay_with_the_same_key_returns_the_saved_result(self):
        _, _, reserved = self._reservation(2, 'rr')
        payload = {'reservation_id': reserved['reservation_id'], 'idempotency_key': 'rel-replay'}
        self.assertEqual(self._invoke('release_reservation', payload), self._invoke('release_reservation', payload))

    def test_release_reservation_a_second_time_with_a_new_key_conflicts(self):
        _, _, reserved = self._reservation(2, 'rc')
        self._invoke('release_reservation', {'reservation_id': reserved['reservation_id'], 'idempotency_key': 'rel-1'})
        with self.assertRaises(Conflict):
            self._invoke('release_reservation', {'reservation_id': reserved['reservation_id'], 'idempotency_key': 'rel-2'})

    def test_release_reservation_unknown_id_is_not_found(self):
        with self.assertRaises(NotFound):
            self._invoke('release_reservation', {'reservation_id': 99999, 'idempotency_key': 'rel-missing'})

    def test_workspace_lists_a_released_reservation_with_released_status(self):
        _, _, reserved = self._reservation(2, 'rw')
        self._invoke('release_reservation', {'reservation_id': reserved['reservation_id'], 'idempotency_key': 'rel-ws'})
        rows = adapter.workspace(self.aid, self.bid, BINDINGS)['fulfillment']['reservations']
        self.assertEqual([r['status'] for r in rows if r['reservation_id'] == reserved['reservation_id']], ['released'])

    def test_release_reservation_only_releases_the_unshipped_remainder(self):
        item, location, reserved = self._reservation(2, 'rp')
        with d.raw_postgres_conn() as conn:
            db.prepare_connection(conn, f'business:{self.bid}')
            from modules.logistics import stock as domain_stock
            domain_stock.ship(conn, reserved['reservation_id'], 1, 'partial-ship')
        result = self._invoke('release_reservation', {'reservation_id': reserved['reservation_id'], 'idempotency_key': 'rel-part'})
        self.assertEqual(result['released'], 1)
        stock_row = adapter.workspace(self.aid, self.bid, BINDINGS)['stock'][0]
        self.assertEqual((stock_row['on_hand'], stock_row['reserved']), (4, 0))

    # Lots: balances, hold and release, recall.

    def _second_item(self, name, sku):
        self.create('crm_item', {'f_item_name': name, 'f_item_sku': sku, 'f_item_unit': 'each'})
        adapter.sync_records(self.aid, self.bid, BINDINGS, 'sync-' + sku)
        rows = adapter.workspace(self.aid, self.bid, BINDINGS)['references']
        return next(r['id'] for r in rows if r['kind'] == 'item' and r['snapshot']['sku'] == sku)

    def _open_lot(self, item, location, lot_number, quantity, days=None):
        payload = {'item_id': item, 'location_id': location, 'quantity': quantity, 'source_ref': 'count',
                   'lot_number': lot_number, 'idempotency_key': f'open-{item}-{location}-{lot_number}'}
        if days is not None:
            payload['expiry_date'] = (adapter.stock_date() + timedelta(days=days)).isoformat()
        return self._invoke('open_stock', payload)['lot_id']

    def _tracked_item(self):
        item, location = self._refs()
        self._invoke('track_lots', {'item_id': item, 'idempotency_key': 'track'})
        return item, location

    def _hold(self, lot, key='hold'):
        return self._invoke('hold_lot', {'lot_id': lot, 'reason': 'Damaged carton', 'idempotency_key': key})

    def _reserve(self, item, location, quantity, key='lot-res'):
        demand = adapter.submit_order(self.aid, self.bid, BINDINGS, self.order, key + '-order')['demands'][0]
        return self._invoke('reserve', {'item_id': item, 'quantity': quantity, 'order_ref': demand['external_key'],
            'demand_line_id': demand['id'], 'location_id': location, 'as_of': adapter.stock_date().isoformat(),
            'idempotency_key': key})

    def _assert_balance(self, item, location, **expected):
        """The workspace, the report and the engine agree, and the columns add up."""
        from modules.logistics import stock
        from umbrella import reports
        def pick(rows):
            return next(r for r in rows if (r['item_id'], r['location_id']) == (item, location))
        row = pick(adapter.workspace(self.aid, self.bid, BINDINGS)['stock'])
        names = ('on_hand', 'reserved', 'available', 'held', 'expired')
        self.assertEqual({name: row[name] for name in names}, expected)
        reported = pick(reports.build_reports(self.aid, self.bid, BINDINGS)['inventory'])
        self.assertEqual({name: reported[name] for name in names}, expected)
        with d.raw_postgres_conn() as conn:
            db.prepare_connection(conn, f'business:{self.bid}')
            for balance in adapter.stock_balances(conn, adapter.stock_date()):
                self.assertEqual(balance['available'], stock.usable_available(
                    conn, balance['item_id'], adapter.stock_date(), balance['location_id']))
        self.assertEqual(row['on_hand'], row['reserved'] + row['available'] + row['held'] + row['expired'])

    def test_balance_of_a_held_lot(self):
        item, location = self._tracked_item()
        self._open_lot(item, location, 'GOOD', 3, 30)
        self._hold(self._open_lot(item, location, 'HELD', 5, 30))
        self._assert_balance(item, location, on_hand=8, reserved=0, available=3, held=5, expired=0)

    def test_balance_of_an_expired_lot_and_one_expiring_today(self):
        item, location = self._tracked_item()
        self._open_lot(item, location, 'TODAY', 3, 0)
        self._open_lot(item, location, 'OLD', 4, -1)
        self._assert_balance(item, location, on_hand=7, reserved=0, available=3, held=0, expired=4)

    def test_balance_counts_a_held_and_expired_lot_once_as_held(self):
        item, location = self._tracked_item()
        self._hold(self._open_lot(item, location, 'BOTH', 6, -1))
        self._assert_balance(item, location, on_hand=6, reserved=0, available=0, held=6, expired=0)

    def test_balance_of_a_partly_reserved_held_lot_counts_only_the_unreserved_units(self):
        item, location = self._tracked_item()
        lot = self._open_lot(item, location, 'PART', 10, 30)
        self.assertEqual(self._reserve(item, location, 2)['reserved'], 2)
        self._hold(lot)
        self._assert_balance(item, location, on_hand=10, reserved=2, available=0, held=8, expired=0)

    def test_balance_after_part_of_a_reserved_lot_shipped(self):
        from modules.logistics import stock
        item, location = self._tracked_item()
        lot = self._open_lot(item, location, 'SHIPPED', 10, 30)
        reservation = self._reserve(item, location, 2)['reservation_id']
        with d.raw_postgres_conn() as conn:
            db.prepare_connection(conn, f'business:{self.bid}')
            stock.ship(conn, reservation, 1, 'part-ship', adapter.stock_date())
        self._hold(lot)
        self._assert_balance(item, location, on_hand=9, reserved=1, available=0, held=8, expired=0)

    def test_balance_of_an_item_without_lots(self):
        item, location, _ = self._reservation(2, 'plain')
        self._assert_balance(item, location, on_hand=5, reserved=2, available=3, held=0, expired=0)

    def test_balances_and_lots_are_split_by_location(self):
        self.create('crm_location', {'f_location_name': 'Shop'})
        adapter.sync_records(self.aid, self.bid, BINDINGS, 'sync-shop')
        rows = adapter.workspace(self.aid, self.bid, BINDINGS)['references']
        shop = next(r['id'] for r in rows if r['kind'] == 'location' and r['snapshot']['name'] == 'Shop')
        item, location = self._tracked_item()
        plain = self._second_item('Table', 'TABLE-1')
        self._invoke('open_stock', {'item_id': plain, 'location_id': shop, 'quantity': 9, 'source_ref': 'count',
                                    'idempotency_key': 'open-table'})
        warehouse = next(r['id'] for r in rows if r['kind'] == 'location' and r['snapshot']['name'] == 'Warehouse')
        lot = self._open_lot(item, warehouse, 'SPLIT', 4, 30)
        self.assertEqual(self._open_lot(item, shop, 'SPLIT', 7, 30), lot)
        self._hold(lot)
        self._assert_balance(item, warehouse, on_hand=4, reserved=0, available=0, held=4, expired=0)
        self._assert_balance(item, shop, on_hand=7, reserved=0, available=0, held=7, expired=0)
        self._assert_balance(plain, shop, on_hand=9, reserved=0, available=9, held=0, expired=0)
        lots = adapter.workspace(self.aid, self.bid, BINDINGS)['lots']
        self.assertEqual([(r['lot_number'], r['on_hand'], r['on_hold']) for r in lots], [('SPLIT', 11, True)])
        self.assertEqual({p['location_id']: p['on_hand'] for p in lots[0]['locations']}, {warehouse: 4, shop: 7})

    def test_report_expiry_uses_today_and_not_the_chosen_cutoff(self):
        from umbrella import reports
        item, location = self._tracked_item()
        self._open_lot(item, location, 'SOON', 4, 5)
        later = (adapter.stock_date() + timedelta(days=30)).isoformat()
        row = reports.build_reports(self.aid, self.bid, BINDINGS, later)['inventory'][0]
        self.assertEqual((row['available'], row['expired']), (4, 0))

    def test_hold_and_release_commands_replay_and_change_the_lot_and_balance(self):
        item, location = self._tracked_item()
        lot = self._open_lot(item, location, 'L1', 5, 30)
        first = self._hold(lot)
        self.assertEqual((first['lot_id'], first['on_hold']), (lot, True))
        self.assertEqual(first, self._hold(lot))
        self.assertTrue(adapter.workspace(self.aid, self.bid, BINDINGS)['lots'][0]['on_hold'])
        released = self._invoke('release_hold', {'lot_id': lot, 'reason': 'Inspected', 'idempotency_key': 'unhold'})
        self.assertFalse(released['on_hold'])
        self._assert_balance(item, location, on_hand=5, reserved=0, available=5, held=0, expired=0)
        with d.raw_postgres_conn() as conn:
            rows = conn.execute('SELECT event,reason FROM logistics.stock_lot_holds ORDER BY id').fetchall()
            self.assertEqual([tuple(row) for row in rows], [('hold', 'Damaged carton'), ('release', 'Inspected')])

    def test_hold_and_release_pass_on_the_engine_errors(self):
        item, location = self._tracked_item()
        lot = self._open_lot(item, location, 'L1', 5, 30)
        with self.assertRaisesRegex(Conflict, 'lot hold is already in the requested state'):
            self._invoke('release_hold', {'lot_id': lot, 'reason': 'Not held', 'idempotency_key': 'early'})
        self._hold(lot)
        with self.assertRaisesRegex(Conflict, 'lot hold is already in the requested state'):
            self._hold(lot, 'hold-again')
        with self.assertRaisesRegex(NotFound, 'lot not found'):
            self._hold(99999, 'hold-missing')

    def test_recall_lists_reservations_and_shipments_without_writing(self):
        item, location = self._tracked_item()
        lot = self._open_lot(item, location, 'L1', 5, 30)
        reservation = self._reserve(item, location, 2)['reservation_id']
        order_ref = adapter.workspace(self.aid, self.bid, BINDINGS)['fulfillment']['orders'][0]['order_ref']
        shipment = self._invoke('create_shipment', {'shipment_number': 'S1', 'order_ref': order_ref, 'idempotency_key': 's'})['shipment_id']
        self._invoke('add_shipment_line', {'shipment_id': shipment, 'reservation_id': reservation, 'quantity': 1, 'idempotency_key': 'sl'})
        self._invoke('dispatch', {'shipment_id': shipment, 'carrier': 'Fixture', 'tracking_ref': 'T1',
                                  'as_of': adapter.stock_date().isoformat(), 'idempotency_key': 'sd'})
        before = self.counts()
        self.assertNotIn('recall', adapter.workspace(self.aid, self.bid, BINDINGS)['lots'][0])
        recall = adapter.recall_lot(self.aid, self.bid, BINDINGS, lot)
        self.assertEqual(self.counts(), before)
        self.assertEqual((recall['lot_id'], recall['received'], recall['on_hand']), (lot, 5, 4))
        self.assertEqual([(r['reservation_id'], r['allocated'], r['shipped']) for r in recall['reservations']], [(reservation, 2, 1)])
        self.assertEqual([(r['shipment_id'], r['quantity']) for r in recall['shipments']], [(shipment, 1)])

    def test_recall_of_an_unknown_lot_passes_on_the_engine_error(self):
        with self.assertRaisesRegex(NotFound, 'lot not found'):
            adapter.recall_lot(self.aid, self.bid, BINDINGS, 99999)

    def test_lot_list_matches_the_engine(self):
        from modules.logistics import stock
        item, location = self._tracked_item()
        self._open_lot(item, location, 'NONE', 2)
        self._open_lot(item, location, 'LATER', 3, 30)
        self._hold(self._open_lot(item, location, 'OLD', 4, -1))
        listed = adapter.workspace(self.aid, self.bid, BINDINGS)['lots']
        with d.raw_postgres_conn() as conn:
            db.prepare_connection(conn, f'business:{self.bid}')
            engine = stock.lots(conn, item, adapter.stock_date())
        names = ('lot_id', 'item_id', 'lot_number', 'expiry_date', 'on_hand', 'on_hold', 'expired')
        self.assertEqual([{name: row[name] for name in names} for row in listed],
                         [{name: row[name] for name in names} for row in engine])
        self.assertEqual([row['lot_number'] for row in listed], ['OLD', 'LATER', 'NONE'])

    def test_stock_balances_use_two_queries_however_many_rows(self):
        class Counting:
            def __init__(self, conn):
                self.conn, self.queries = conn, 0
            def execute(self, *args):
                self.queries += 1
                return self.conn.execute(*args)
        def measure():
            with d.raw_postgres_conn() as conn:
                db.prepare_connection(conn, f'business:{self.bid}')
                counting = Counting(conn)
                return len(adapter.stock_balances(counting, adapter.stock_date())), counting.queries
        item, location = self._tracked_item()
        self._open_lot(item, location, 'L1', 5, 30)
        self.assertEqual(measure(), (1, 2))
        for number in range(4):
            other = self._second_item(f'Extra {number}', f'EXTRA-{number}')
            if number % 2:
                self._invoke('track_lots', {'item_id': other, 'idempotency_key': f'track-{number}'})
                self._open_lot(other, location, 'L1', 5, 30)
            else:
                self._invoke('open_stock', {'item_id': other, 'location_id': location, 'quantity': 5,
                                            'source_ref': 'count', 'idempotency_key': f'plain-{number}'})
        self.assertEqual(measure(), (5, 2))

    def test_failed_commands_release_host_session_lock(self):
        with self.assertRaises(ValidationError):
            adapter.invoke(self.aid, self.bid, BINDINGS, 'create_shipment',
                {'shipment_number': 'bad', 'order_ref': 'missing', 'idempotency_key': 'bad-shipment'})
        with d.raw_postgres_conn() as conn:
            self.assertTrue(conn.execute('SELECT pg_try_advisory_lock(%s)', (CORE_WRITE_LOCK,)).fetchone()[0])
            conn.execute('SELECT pg_advisory_unlock(%s)', (CORE_WRITE_LOCK,))

    def test_disable_retains_history_and_reenable_rejects_role_reinterpretation(self):
        workspace = adapter.workspace(self.aid, self.bid, BINDINGS)
        item = next(row['id'] for row in workspace['references'] if row['kind'] == 'item')
        location = next(row['id'] for row in workspace['references'] if row['kind'] == 'location')
        adapter.invoke(self.aid, self.bid, BINDINGS, 'open_stock', {'item_id': item, 'location_id': location,
            'quantity': 4, 'source_ref': 'physical count', 'idempotency_key': 'opening'})
        adapter.submit_order(self.aid, self.bid, BINDINGS, self.order, 'frozen-order')
        before = self.counts()[:2]
        disabled = lifecycle.disable(self.aid, self.bid)
        self.assertTrue(disabled['data_retained'])
        with self.assertRaises(Conflict):
            adapter.workspace(self.aid, self.bid, BINDINGS)
        changed = json.loads(json.dumps(BINDINGS))
        changed['item']['fields']['name'], changed['item']['fields']['unit'] = 'f_item_unit', 'f_item_name'
        with self.assertRaises(HTTPException) as error:
            lifecycle.propose(self.aid, self.bid, 1, changed)
        self.assertEqual(error.exception.status_code, 409)
        proposal = lifecycle.propose(self.aid, self.bid, 1, BINDINGS)
        enabled = lifecycle.approve(self.aid, self.bid, proposal['id'])
        self.assertEqual(enabled['status'], 'enabled')
        self.assertEqual(self.counts()[:2], before)
        restored = adapter.workspace(self.aid, self.bid, BINDINGS)
        self.assertEqual(restored['stock'][0]['on_hand'], 4)
        self.assertEqual(len(restored['submitted_orders']), 1)
        with d.raw_postgres_conn() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM logistics.schema_migrations').fetchone()[0], len(list(migrate.MIGRATIONS.glob('*.sql'))))
        lifecycle.disable(self.aid, self.bid)
        with self.assertRaises(HTTPException) as error:
            lifecycle.approve(self.aid, self.bid, proposal['id'])
        self.assertEqual(error.exception.status_code, 409)

    def test_failed_and_interrupted_enablement_retry_without_resetting_history(self):
        lifecycle.disable(self.aid, self.bid)
        proposal = lifecycle.propose(self.aid, self.bid, 1, BINDINGS)
        with patch.object(migrate, 'initialize_database', side_effect=RuntimeError('injected test failure')):
            with self.assertRaises(HTTPException) as error:
                lifecycle.approve(self.aid, self.bid, proposal['id'])
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(next(row for row in lifecycle.describe(self.aid, self.bid)['nerds'] if row['id'] == 'logistics')['status'], 'failed')
        before = self.counts()[:2]
        retried = lifecycle.approve(self.aid, self.bid, proposal['id'])
        self.assertEqual(retried['status'], 'enabled')
        self.assertEqual(self.counts()[:2], before)
        lifecycle.disable(self.aid, self.bid)
        interrupted = lifecycle.propose(self.aid, self.bid, 1, BINDINGS)
        with patch.object(adapter, 'sync_records', side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                lifecycle.approve(self.aid, self.bid, interrupted['id'])
        self.assertEqual(next(row for row in lifecycle.describe(self.aid, self.bid)['nerds'] if row['id'] == 'logistics')['status'], 'enabling')
        self.assertEqual(lifecycle.approve(self.aid, self.bid, interrupted['id'])['status'], 'enabled')
        self.assertEqual(self.counts()[:2], before)

    def test_failed_enable_retries_after_committed_supplier_projection_and_source_change(self):
        lifecycle.disable(self.aid, self.bid)
        records.update_record(self.aid, self.bid, 'crm_supplier', self.supplier, {'f_supplier_name': 'Supplier B'})
        proposal = lifecycle.propose(self.aid, self.bid, 1, BINDINGS)
        original = core.bind_reference

        def fail_after_commit(*args, **kwargs):
            result = original(*args, **kwargs)
            if args[1] == 'supplier':
                raise RuntimeError('Injected interruption after the child commit')
            return result

        with patch.object(core, 'bind_reference', side_effect=fail_after_commit):
            with self.assertRaises(HTTPException) as error:
                lifecycle.approve(self.aid, self.bid, proposal['id'])
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(next(row for row in lifecycle.describe(self.aid, self.bid)['nerds'] if row['id'] == 'logistics')['status'], 'failed')
        records.update_record(self.aid, self.bid, 'crm_supplier', self.supplier, {'f_supplier_name': 'Supplier C'})
        self.assertEqual(lifecycle.approve(self.aid, self.bid, proposal['id'])['status'], 'enabled')
        suppliers = [row for row in adapter.workspace(self.aid, self.bid, BINDINGS)['references'] if row['kind'] == 'supplier']
        self.assertEqual([row['snapshot']['name'] for row in suppliers], ['Supplier A', 'Supplier B', 'Supplier C'])
        self.assertEqual([row['valid_to'] is None for row in suppliers], [False, False, True])

    def test_schema_revert_locks_compatibility_read_against_concurrent_enablement(self):
        from agentic import chat
        from umbrella import bindings as role_bindings
        lifecycle.disable(self.aid, self.bid)
        historical = json.loads(json.dumps(self.spec))
        for entity in historical['entities']:
            if entity['key'] == 'crm_item':
                entity['fields'] = [field for field in entity['fields'] if field['key'] != 'f_item_unit']
        # Build a real append-only history: a disabled module permits removing
        # the field, then restoring it. Revert will target that older version.
        with d.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            store.append_version(conn, self.bid, 1, historical, [], 'test', self.aid)
            store.append_version(conn, self.bid, 2, self.spec, [], 'test', self.aid)
        proposal = lifecycle.propose(self.aid, self.bid, 3, BINDINGS)
        checked, release, enable_started, enable_finished = Event(), Event(), Event(), Event()
        original = role_bindings.compatibility_errors

        def pause_after_read(conn, business_id, spec):
            result = original(conn, business_id, spec)
            checked.set()
            if not release.wait(5):
                raise RuntimeError('Timed out releasing the controlled compatibility read')
            return result

        def revert():
            with database_scope(self.url):
                return chat.revert(self.aid, self.bid, 2)

        def enable():
            enable_started.set()
            try:
                with database_scope(self.url):
                    return lifecycle.approve(self.aid, self.bid, proposal['id'])
            except HTTPException as error:
                return {'http_status': error.status_code}
            finally:
                enable_finished.set()

        early_lock = None
        with patch.object(role_bindings, 'compatibility_errors', side_effect=pause_after_read):
            with ThreadPoolExecutor(max_workers=2) as pool:
                revert_future = pool.submit(revert)
                try:
                    self.assertTrue(checked.wait(3))
                    with d.raw_postgres_conn() as observer:
                        early_lock = observer.execute('SELECT pg_try_advisory_lock(%s)', (CORE_WRITE_LOCK,)).fetchone()[0]
                        if early_lock:
                            observer.execute('SELECT pg_advisory_unlock(%s)', (CORE_WRITE_LOCK,))
                    enable_future = pool.submit(enable)
                    self.assertTrue(enable_started.wait(3))
                    completed_before_release = enable_finished.wait(0.2)
                finally:
                    # Always unblock the writer, including failed assertions.
                    release.set()
                reverted = revert_future.result(timeout=5)
                enabled = enable_future.result(timeout=5)
        self.assertFalse(early_lock, 'Schema compatibility must be checked while holding the core write lock')
        self.assertFalse(completed_before_release, 'Enablement must wait for the already checked schema write')
        self.assertEqual(reverted['version'], 4)
        self.assertEqual(enabled, {'http_status': 409})
        self.assertEqual(next(row for row in lifecycle.describe(self.aid, self.bid)['nerds'] if row['id'] == 'logistics')['status'], 'disabled')

    def test_failed_reenable_cannot_retarget_existing_history_or_a_stale_proposal(self):
        lifecycle.disable(self.aid, self.bid)
        proposal = lifecycle.propose(self.aid, self.bid, 1, BINDINGS)
        changed = json.loads(json.dumps(BINDINGS))
        changed['item']['fields']['name'], changed['item']['fields']['unit'] = 'f_item_unit', 'f_item_name'
        stale_id = 'previously-reviewed-different-mapping'
        # Model a previously reviewed pending setup, created before installation
        # history existed. Applying it must still recheck the current invariant.
        with d.get_conn() as conn:
            conn.execute('''INSERT INTO nerd_proposals(id,business_id,base_version,bindings_json,status,nerd_id)
                VALUES(?,?,1,?,'pending','logistics')''',
                (stale_id, self.bid, json.dumps(validate_bindings(self.spec, changed))))
        with patch.object(migrate, 'initialize_database', side_effect=RuntimeError('failed re-enable migration')):
            with self.assertRaises(HTTPException) as error:
                lifecycle.approve(self.aid, self.bid, proposal['id'])
        self.assertEqual(error.exception.status_code, 503)
        with self.assertRaises(HTTPException) as error:
            lifecycle.propose(self.aid, self.bid, 1, changed)
        self.assertEqual(error.exception.status_code, 409)
        with self.assertRaises(HTTPException) as error:
            lifecycle.approve(self.aid, self.bid, stale_id)
        self.assertEqual(error.exception.status_code, 409)
        with d.get_conn() as conn:
            stored = conn.execute("SELECT bindings_json FROM nerd_installations WHERE nerd_id='logistics'").fetchone()
            self.assertEqual(json.loads(stored['bindings_json']), validate_bindings(self.spec, BINDINGS))
        self.assertEqual(lifecycle.approve(self.aid, self.bid, proposal['id'])['status'], 'enabled')


class LotsAndReleaseCommandTests(unittest.TestCase):
    """No database: the adapter exposes the two stock commands the UI needs."""
    ui = (Path(__file__).parents[2] / 'frontend_app' / 'logistics.js').read_text()

    def test_commands_are_registered_to_the_stock_functions(self):
        from modules.logistics import stock
        self.assertIs(adapter.OPERATIONS['track_lots'][1], stock.track_lots)
        self.assertIs(adapter.OPERATIONS['release_reservation'][1], stock.release)

    def test_track_lots_input_needs_a_positive_item_and_a_request_key(self):
        from pydantic import ValidationError as ModelError
        adapter.TrackLotsInput.model_validate({'item_id': 1, 'idempotency_key': 'k'})
        for bad in ({'item_id': 0, 'idempotency_key': 'k'}, {'item_id': -3, 'idempotency_key': 'k'}, {'item_id': 1}):
            with self.assertRaises(ModelError):
                adapter.TrackLotsInput.model_validate(bad)

    def test_release_input_needs_a_positive_reservation_and_a_request_key(self):
        from pydantic import ValidationError as ModelError
        adapter.ReleaseInput.model_validate({'reservation_id': 4, 'idempotency_key': 'k'})
        for bad in ({'reservation_id': 0, 'idempotency_key': 'k'}, {'reservation_id': 'x', 'idempotency_key': 'k'}, {'reservation_id': 4}):
            with self.assertRaises(ModelError):
                adapter.ReleaseInput.model_validate(bad)

    def test_the_domain_function_name_release_is_not_exposed_directly(self):
        self.assertNotIn('release', adapter.OPERATIONS)
        with self.assertRaises(ValidationError):
            adapter.invoke(1, 1, BINDINGS, 'release', {'reservation_id': 1, 'idempotency_key': 'k'})

    def test_invoke_rejects_a_non_object_payload_for_the_new_commands(self):
        for operation in ('track_lots', 'release_reservation'):
            with self.assertRaises(ValidationError):
                adapter.invoke(1, 1, BINDINGS, operation, ['not', 'an', 'object'])

    def test_stock_screen_offers_the_track_lots_command(self):
        self.assertIn("commandForm('Track lots for an item'", self.ui)
        self.assertIn("'track_lots')", self.ui)

    def test_shipping_screen_offers_release_for_active_reservations_only(self):
        self.assertIn("commandForm('Release reservation'", self.ui)
        self.assertIn("reservations.filter(r => r.status === 'active'), r => '#' + identifier(r)", self.ui)
        self.assertIn("'release_reservation')", self.ui)


class LotScreenTests(unittest.TestCase):
    """No database: hold and release are commands, recall is only a read."""
    ui = (Path(__file__).parents[2] / 'frontend_app' / 'logistics.js').read_text()

    def test_commands_are_registered_to_the_stock_functions(self):
        from modules.logistics import stock
        self.assertIs(adapter.OPERATIONS['hold_lot'][1], stock.hold_lot)
        self.assertIs(adapter.OPERATIONS['release_hold'][1], stock.release_hold)

    def test_hold_and_release_need_a_lot_a_reason_and_a_request_key(self):
        from pydantic import ValidationError as ModelError
        good = {'lot_id': 1, 'reason': 'Damaged', 'idempotency_key': 'k'}
        for model in (adapter.HoldLotInput, adapter.ReleaseHoldInput):
            model.model_validate(good)
            for change in ({'lot_id': 0}, {'lot_id': 'x'}, {'reason': ''}, {'reason': '   '}, {'reason': None}):
                with self.assertRaises(ModelError):
                    model.model_validate(good | change)
            for missing in good:
                with self.assertRaises(ModelError):
                    model.model_validate({key: value for key, value in good.items() if key != missing})

    def test_recall_is_not_a_command(self):
        self.assertNotIn('recall', adapter.OPERATIONS)
        with self.assertRaises(ValidationError):
            adapter.invoke(1, 1, BINDINGS, 'recall', {'lot_id': 1, 'idempotency_key': 'k'})

    def test_stock_date_is_the_utc_date(self):
        with patch.object(adapter, 'datetime') as clock:
            clock.now.side_effect = lambda zone: datetime(2026, 12, 31, 20, tzinfo=timezone(timedelta(hours=-5))).astimezone(zone)
            self.assertEqual(adapter.stock_date(), date(2027, 1, 1))

    def test_stock_screen_offers_the_lot_list_hold_release_and_recall(self):
        for text in ("table('Lots', lots", "commandForm('Hold lot'", "'hold_lot')", "commandForm('Release hold'",
                     "'release_hold')", "'Recall a lot'"):
            self.assertIn(text, self.ui)

    def test_recall_is_fetched_for_the_picked_lot_only(self):
        self.assertIn("api('GET', path + '/lots/' + lotId + '/recall')", self.ui)
        self.assertNotIn('lot.recall', self.ui)

    def test_both_balance_tables_show_held_and_expired(self):
        self.assertIn("['Held', r => r.held], ['Expired', r => r.expired]", self.ui)
        self.assertIn("['Held', row => row.held], ['Expired', row => row.expired]", self.ui)
