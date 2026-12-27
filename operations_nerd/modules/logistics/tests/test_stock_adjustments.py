"""Count corrections and write-offs against real PostgreSQL.

Race, raw-SQL and snapshot helpers live here rather than in common.py so this
branch merges cleanly with the stock-tests branch, which edits common.py.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier
from unittest import mock
import time

import psycopg
from psycopg import sql

from .. import stock
from ..errors import (IdempotencyConflict, InsufficientStock, LogisticsError, NotFound,
                      ValidationError)
from .common import PostgresCase

ROUNDS = 5     # each race runs this many times
SLOW = 0.1     # seconds a slowed read waits inside its command's transaction

ADJUSTMENT = """INSERT INTO logistics.stock_adjustments
    (kind,item_id,location_id,lot_id,recorded,counted,quantity,reason,note,request_key)
    VALUES(%(kind)s,%(item)s,%(loc)s,%(lot)s,%(recorded)s,%(counted)s,%(quantity)s,%(reason)s,%(note)s,%(key)s)"""
MOVEMENT = """INSERT INTO logistics.stock_movements
    (item_id,location_id,quantity,movement_type,source_ref,request_key,lot_id,adjustment_id)
    VALUES(%(item)s,%(loc)s,%(moved)s,%(type)s,'raw',%(key)s,%(lot)s,
    (SELECT id FROM logistics.stock_adjustments WHERE request_key=%(key)s))"""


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


class AdjustmentCase(PostgresCase):
    def setUp(self):
        super().setUp()
        self.item = self.bind("item", "chair")
        self.loc = self.bind("location", "warehouse")
        self.dock = self.bind("location", "dock")
        self.serum = self.bind("item", "serum")
        stock.track_lots(self.conn, self.serum, self.key("track"))

    # -- helpers ---------------------------------------------------------------

    def open(self, item, quantity, location=None):
        return stock.open_stock(self.conn, item, quantity, "opening count", self.key("open"),
                                location_id=location or self.loc)

    def receive_lot(self, item, quantity, lot_number, expiry, location=None):
        return stock.receive(self.conn, item, quantity, "po-1", self.key("receive"), lot_number, expiry,
                             location_id=location or self.loc)["lot_id"]

    def reserve(self, item, quantity, as_of=None, location=None):
        return stock.reserve(self.conn, item, quantity, "order-1", self.key("reserve"), as_of,
                             location_id=location or self.loc)

    def summary(self, item, location=None):
        return stock.stock_summary(self.conn, item, location or self.loc)

    def lot_hand(self, lot_id, location=None):
        return self.conn.execute("SELECT COALESCE(sum(quantity),0)::bigint n FROM logistics.stock_movements WHERE lot_id=%s AND location_id=%s",
                                 (lot_id, location or self.loc)).fetchone()["n"]

    def movements(self, kinds=("adjustment", "write_off")):
        return self.conn.execute("""SELECT movement_type,quantity,lot_id,adjustment_id,location_id
            FROM logistics.stock_movements WHERE movement_type=ANY(%s) ORDER BY id""", (list(kinds),)).fetchall()

    def snapshot(self):
        """Every row of every logistics table, to show that a refusal wrote nothing."""
        tables = [r["tablename"] for r in self.conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='logistics' ORDER BY tablename").fetchall()]
        return {t: [r["row"] for r in self.conn.execute(sql.SQL("SELECT t::text AS row FROM {} t ORDER BY 1").format(
            sql.Identifier("logistics", t))).fetchall()] for t in tables}

    def refused(self, error, call):
        before = self.snapshot()
        with self.assertRaises(error) as caught:
            call()
        self.assertEqual(self.snapshot(), before, "a refused command wrote rows")
        return caught.exception

    def raw(self, statements, **params):
        """Write SQL directly in one transaction, bypassing the commands.

        %(key)s is a request key registered for this write. Errors are psycopg's own.
        """
        key = self.key("raw")
        with self.conn.transaction():
            self.conn.execute("INSERT INTO logistics.command_requests(idempotency_key,operation,payload) VALUES(%s,'test.raw','{}')", (key,))
            for statement in statements:
                self.conn.execute(statement, {"key": key, **params})

    def raw_adjustment(self, *, movement=True, **overrides):
        params = dict(kind="count", item=self.item, loc=self.loc, lot=None, recorded=None, counted=None,
                      quantity=None, reason="cycle count", note=None, moved=None, type=None)
        params.update(overrides)
        if params["moved"] is None:
            params["moved"] = params["quantity"]
        if params["type"] is None:
            params["type"] = "adjustment" if params["kind"] == "count" else "write_off"
        self.raw([ADJUSTMENT, MOVEMENT] if movement else [ADJUSTMENT], **params)

    def rejected(self, error, statement):
        before = self.snapshot()
        with self.assertRaises(error):
            statement()
        self.assertEqual(self.snapshot(), before, "a rejected raw write left rows")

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
        self.assertLess(max(s for s, _ in spans), min(e for _, e in spans), "the racing requests did not overlap")
        return outcomes


class CountTests(AdjustmentCase):
    def test_count_books_the_difference_as_one_adjustment_movement(self):
        self.open(self.item, 10)
        down = stock.count_stock(self.conn, self.item, 7, "cycle count", "count-1", location_id=self.loc)
        self.assertEqual((down["recorded"], down["counted"], down["difference"]), (10, 7, -3))
        up = stock.count_stock(self.conn, self.item, 12, "found behind shelf", "count-2", location_id=self.loc)
        self.assertEqual(up["difference"], 5)
        self.assertEqual(self.summary(self.item)["on_hand"], 12)
        self.assertEqual([(m["movement_type"], m["quantity"], m["adjustment_id"]) for m in self.movements()],
                         [("adjustment", -3, down["adjustment_id"]), ("adjustment", 5, up["adjustment_id"])])
        row = self.conn.execute("SELECT kind,recorded,counted,quantity,reason FROM logistics.stock_adjustments WHERE id=%s",
                                (down["adjustment_id"],)).fetchone()
        self.assertEqual(dict(row), dict(kind="count", recorded=10, counted=7, quantity=-3, reason="cycle count"))

    def test_count_may_carry_a_note(self):
        self.open(self.item, 10)
        noted = stock.count_stock(self.conn, self.item, 7, "cycle count", "count-1", location_id=self.loc, note="top shelf blocked")
        same = stock.count_stock(self.conn, self.item, 7, "cycle count", "count-2", location_id=self.loc, note="second pass")
        plain = stock.count_stock(self.conn, self.item, 7, "cycle count", "count-3", location_id=self.loc)
        self.assertEqual([r["note"] for r in (noted, same, plain)], ["top shelf blocked", "second pass", None])
        rows = self.conn.execute("SELECT quantity,note FROM logistics.stock_adjustments ORDER BY id").fetchall()
        self.assertEqual([(r["quantity"], r["note"]) for r in rows], [(-3, "top shelf blocked"), (0, "second pass"), (0, None)])

    def test_count_matching_the_ledger_is_recorded_without_a_movement(self):
        self.open(self.item, 4)
        result = stock.count_stock(self.conn, self.item, 4, "cycle count", "count-1", location_id=self.loc)
        self.assertEqual((result["difference"], result["movement_id"]), (0, None))
        self.assertEqual(self.movements(), [])
        self.assertEqual(self.conn.execute("SELECT count(*) n FROM logistics.stock_adjustments").fetchone()["n"], 1)

    def test_count_at_a_new_location_books_found_stock(self):
        result = stock.count_stock(self.conn, self.item, 3, "found on dock", "count-1", location_id=self.dock)
        self.assertEqual((result["recorded"], result["difference"]), (0, 3))
        self.assertEqual(self.summary(self.item, self.dock)["on_hand"], 3)

    def test_count_may_reach_but_not_go_below_reserved(self):
        self.open(self.item, 10)
        self.reserve(self.item, 4)
        self.assertEqual(stock.count_stock(self.conn, self.item, 4, "cycle count", "count-1", location_id=self.loc)["difference"], -6)
        self.assertEqual(self.summary(self.item)["available"], 0)

    def test_count_below_reserved_is_refused(self):
        self.open(self.item, 10)
        self.reserve(self.item, 4)
        self.refused(InsufficientStock, lambda: stock.count_stock(
            self.conn, self.item, 3, "cycle count", "count-1", location_id=self.loc))
        # The failed key was not consumed.
        stock.count_stock(self.conn, self.item, 5, "cycle count", "count-1", location_id=self.loc)

    def test_count_of_a_lot_changes_only_that_lot(self):
        a = self.receive_lot(self.serum, 6, "A", "2027-01-31")
        b = self.receive_lot(self.serum, 4, "B", "2027-06-30")
        result = stock.count_stock(self.conn, self.serum, 5, "cycle count", "count-1", location_id=self.loc, lot_id=a)
        self.assertEqual((result["recorded"], result["difference"], result["lot_id"]), (6, -1, a))
        self.assertEqual((self.lot_hand(a), self.lot_hand(b)), (5, 4))
        self.assertEqual([(m["movement_type"], m["quantity"], m["lot_id"]) for m in self.movements()], [("adjustment", -1, a)])

    def test_count_of_a_lot_below_its_allocation_is_refused(self):
        a = self.receive_lot(self.serum, 6, "A", "2027-01-31")
        b = self.receive_lot(self.serum, 4, "B", "2027-06-30")
        self.reserve(self.serum, 4, as_of="2026-12-15")   # earliest expiry first: all from A
        self.refused(InsufficientStock, lambda: stock.count_stock(
            self.conn, self.serum, 3, "cycle count", self.key("count"), location_id=self.loc, lot_id=a))
        stock.count_stock(self.conn, self.serum, 4, "cycle count", self.key("count"), location_id=self.loc, lot_id=a)
        stock.count_stock(self.conn, self.serum, 0, "lot B missing", self.key("count"), location_id=self.loc, lot_id=b)
        self.assertEqual((self.lot_hand(a), self.lot_hand(b)), (4, 0))

    def test_count_input_and_reference_refusals_write_nothing(self):
        self.open(self.item, 10)
        a = self.receive_lot(self.serum, 6, "A", "2027-01-31")
        other = self.bind("item", "vaccine")
        stock.track_lots(self.conn, other, self.key("track"))
        other_lot = self.receive_lot(other, 2, "V", "2027-03-31")
        count = lambda item, counted, reason="cycle count", **kw: (
            lambda: stock.count_stock(self.conn, item, counted, reason, self.key("count"), **{"location_id": self.loc, **kw}))
        for error, call in [
            (ValidationError, count(self.item, -1)),
            (ValidationError, count(self.item, True)),
            (ValidationError, count(self.item, "7")),
            (ValidationError, count(self.item, 7, "  ")),
            (ValidationError, count(self.item, 7, None)),
            (ValidationError, count(self.item, 7, note="")),
            (ValidationError, count(self.item, 7, note="  ")),
            (ValidationError, count(self.item, 7, note=5)),
            (ValidationError, count(self.serum, 5)),                      # tracked item needs a lot
            (ValidationError, count(self.item, 7, lot_id=a)),             # untracked item takes none
            (ValidationError, count(self.serum, 5, lot_id=other_lot)),    # another item's lot
            (NotFound, count(self.serum, 5, lot_id=999999)),
            (ValidationError, count(self.serum, 5, lot_id=0)),
            (ValidationError, count(self.loc, 5)),                        # not an item binding
            (ValidationError, count(self.item, 5, location_id=self.item)),  # not a location binding
            (ValidationError, count(self.item, 5, location_id=None)),     # two locations are bound
        ]:
            with self.subTest(error=error.__name__):
                self.refused(error, call)


class HeldQuantityTests(AdjustmentCase):
    """adjustment_position reads held stock two ways: from reservations for a whole
    item, and from lot allocations plus shipments for a lot. They must agree."""

    def held(self, item, lot_id=None):
        return self.conn.execute("SELECT held FROM logistics.adjustment_position(%s,%s,%s)",
                                 (item, self.loc, lot_id)).fetchone()["held"]

    def compare(self, lots):
        """Reserve 9 and ship 6, untracked and across the given lots; compare held at each step."""
        self.open(self.item, sum(lots))
        ids = [self.receive_lot(self.serum, q, f"L{n}", f"2027-0{n}-28") for n, q in enumerate(lots, 1)]
        def check(expected):
            self.assertEqual(self.held(self.item), expected, "untracked item")
            self.assertEqual(sum(self.held(self.serum, lot) for lot in ids), expected, "tracked item, by lot")
            self.assertEqual(self.held(self.serum), expected, "tracked item, as a whole")
        check(0)
        reservations = [self.reserve(item, 9, as_of="2026-12-15")["reservation_id"] for item in (self.item, self.serum)]
        check(9)
        for rid in reservations:
            stock.ship(self.conn, rid, 6, self.key("ship"), "2026-12-15")
        check(3)
        for rid in reservations:
            stock.release(self.conn, rid, self.key("release"))
        check(0)

    def test_held_is_the_same_tracked_or_untracked_after_a_partial_shipment(self):
        self.compare([13])

    def test_held_is_the_same_when_the_reservation_spans_two_lots(self):
        self.compare([5, 8])   # reserves 5 + 4, ships 5 + 1


class WriteOffTests(AdjustmentCase):
    def test_write_off_removes_unreserved_stock_with_reason_and_note(self):
        self.open(self.item, 10)
        result = stock.write_off(self.conn, self.item, 3, "damaged", "wo-1", location_id=self.loc, note="forklift")
        self.assertEqual((result["written_off"], result["on_hand"], result["reason"], result["note"]), (3, 7, "damaged", "forklift"))
        self.assertEqual(self.summary(self.item)["on_hand"], 7)
        self.assertEqual([(m["movement_type"], m["quantity"]) for m in self.movements()], [("write_off", -3)])
        row = self.conn.execute("SELECT kind,recorded,counted,quantity,reason,note FROM logistics.stock_adjustments").fetchone()
        self.assertEqual(dict(row), dict(kind="write_off", recorded=10, counted=None, quantity=-3, reason="damaged", note="forklift"))

    def test_every_listed_reason_is_accepted(self):
        self.open(self.item, 10)
        for reason in stock.WRITE_OFF_REASONS:
            stock.write_off(self.conn, self.item, 1, reason, self.key("wo"), location_id=self.loc)
        self.assertEqual(self.summary(self.item)["on_hand"], 6)

    def test_write_off_may_take_exactly_the_unreserved_stock(self):
        self.open(self.item, 10)
        self.reserve(self.item, 8)
        self.refused(InsufficientStock, lambda: stock.write_off(self.conn, self.item, 3, "lost", "wo-1", location_id=self.loc))
        stock.write_off(self.conn, self.item, 2, "lost", "wo-1", location_id=self.loc)
        self.assertEqual(self.summary(self.item), dict(item_id=self.item, location_id=self.loc, on_hand=8, reserved=8, available=0))

    def test_held_lot_can_be_written_off(self):
        a = self.receive_lot(self.serum, 6, "A", "2027-01-31")
        stock.hold_lot(self.conn, a, "contamination", self.key("hold"))
        stock.write_off(self.conn, self.serum, 6, "damaged", "wo-1", location_id=self.loc, lot_id=a)
        self.assertEqual(self.lot_hand(a), 0)

    def test_expired_lot_can_be_written_off_except_its_reserved_units(self):
        old = self.receive_lot(self.serum, 5, "OLD", "2026-11-30")
        self.reserve(self.serum, 2, as_of="2026-11-20")   # allocated from OLD before it expired
        self.assertTrue(stock.lots(self.conn, self.serum, as_of="2026-12-15")[0]["expired"])
        self.refused(InsufficientStock, lambda: stock.write_off(
            self.conn, self.serum, 5, "expired", self.key("wo"), location_id=self.loc, lot_id=old))
        stock.write_off(self.conn, self.serum, 3, "expired", self.key("wo"), location_id=self.loc, lot_id=old)
        self.assertEqual(self.lot_hand(old), 2)

    def test_lot_write_off_cannot_take_that_lots_allocation(self):
        a = self.receive_lot(self.serum, 5, "A", "2027-01-31")
        b = self.receive_lot(self.serum, 5, "B", "2027-06-30")
        self.reserve(self.serum, 5, as_of="2026-12-15")   # all of A
        self.refused(InsufficientStock, lambda: stock.write_off(
            self.conn, self.serum, 1, "damaged", self.key("wo"), location_id=self.loc, lot_id=a))
        stock.write_off(self.conn, self.serum, 5, "damaged", self.key("wo"), location_id=self.loc, lot_id=b)

    def test_write_off_refusals_write_nothing(self):
        self.open(self.item, 10)
        a = self.receive_lot(self.serum, 6, "A", "2027-01-31")
        wo = lambda item, quantity, reason="damaged", **kw: (
            lambda: stock.write_off(self.conn, item, quantity, reason, self.key("wo"), **{"location_id": self.loc, **kw}))
        for error, call in [
            (InsufficientStock, wo(self.item, 11)),                     # more than on hand
            (InsufficientStock, wo(self.item, 1, location_id=self.dock)),  # nothing there
            (ValidationError, wo(self.item, 0)),
            (ValidationError, wo(self.item, -2)),
            (ValidationError, wo(self.item, True)),
            (ValidationError, wo(self.item, 1, "stolen")),
            (ValidationError, wo(self.item, 1, "Damaged")),
            (ValidationError, wo(self.item, 1, None)),
            (ValidationError, wo(self.item, 1, note="")),
            (ValidationError, wo(self.item, 1, note="  ")),
            (ValidationError, wo(self.item, 1, note=5)),
            (ValidationError, wo(self.serum, 1)),                       # tracked item needs a lot
            (ValidationError, wo(self.item, 1, lot_id=a)),
            (NotFound, wo(self.serum, 1, lot_id=999999)),
            (ValidationError, wo(self.loc, 1)),
        ]:
            with self.subTest(error=error.__name__):
                self.refused(error, call)


class ReplayTests(AdjustmentCase):
    def test_count_replay_returns_the_saved_result_and_writes_nothing(self):
        self.open(self.item, 10)
        first = stock.count_stock(self.conn, self.item, 7, "cycle count", "count-1", location_id=self.loc, note="aisle 3")
        stock.receive(self.conn, self.item, 3, "po-1", self.key("receive"), location_id=self.loc)
        before = self.snapshot()
        with self.newconn() as other:
            self.assertEqual(stock.count_stock(other, self.item, 7, "cycle count", "count-1",
                                               location_id=self.loc, note="aisle 3"), first)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.summary(self.item)["on_hand"], 10)   # 7 counted + 3 received; not recounted

    def test_write_off_replay_returns_the_saved_result_and_writes_nothing(self):
        self.open(self.item, 10)
        first = stock.write_off(self.conn, self.item, 3, "damaged", "wo-1", location_id=self.loc, note="dropped")
        before = self.snapshot()
        self.assertEqual(stock.write_off(self.conn, self.item, 3, "damaged", "wo-1", location_id=self.loc, note="dropped"), first)
        self.assertEqual(self.snapshot(), before)

    def test_changed_content_and_shared_keys_conflict(self):
        self.open(self.item, 10)
        stock.count_stock(self.conn, self.item, 7, "cycle count", "count-1", location_id=self.loc)
        stock.write_off(self.conn, self.item, 1, "damaged", "wo-1", location_id=self.loc)
        stock.reserve(self.conn, self.item, 1, "order-1", "reserve-1", location_id=self.loc)
        for call in [
            lambda: stock.count_stock(self.conn, self.item, 8, "cycle count", "count-1", location_id=self.loc),
            lambda: stock.count_stock(self.conn, self.item, 7, "recount", "count-1", location_id=self.loc),
            lambda: stock.count_stock(self.conn, self.item, 7, "cycle count", "count-1", location_id=self.dock),
            lambda: stock.count_stock(self.conn, self.item, 7, "cycle count", "count-1", location_id=self.loc, note="x"),
            lambda: stock.write_off(self.conn, self.item, 2, "damaged", "wo-1", location_id=self.loc),
            lambda: stock.write_off(self.conn, self.item, 1, "lost", "wo-1", location_id=self.loc),
            lambda: stock.write_off(self.conn, self.item, 1, "damaged", "wo-1", location_id=self.loc, note="x"),
            # One key space across every command.
            lambda: stock.write_off(self.conn, self.item, 1, "damaged", "count-1", location_id=self.loc),
            lambda: stock.count_stock(self.conn, self.item, 7, "cycle count", "wo-1", location_id=self.loc),
            lambda: stock.count_stock(self.conn, self.item, 7, "cycle count", "reserve-1", location_id=self.loc),
        ]:
            with self.subTest():
                self.refused(IdempotencyConflict, call)


class RawSqlTests(AdjustmentCase):
    """The database itself enforces the rules; the commands are not the only gate."""

    def setUp(self):
        super().setUp()
        self.open(self.item, 10)
        self.reserve(self.item, 4)     # free: 6

    def test_a_well_formed_raw_adjustment_is_accepted(self):
        # Control: the rejections below are the guards, not a broken raw helper.
        self.raw_adjustment(recorded=10, counted=8, quantity=-2)
        self.raw_adjustment(kind="write_off", recorded=8, quantity=-1, reason="lost")
        self.assertEqual(self.summary(self.item)["on_hand"], 7)

    def test_a_count_note_is_accepted_but_not_blank(self):
        self.raw_adjustment(recorded=10, counted=8, quantity=-2, note="recounted twice")
        for note in ("", "  "):
            with self.subTest(note=note):
                self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(
                    recorded=8, counted=7, quantity=-1, note=note))

    def test_unknown_movement_type_is_rejected(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw(
            ["INSERT INTO logistics.stock_movements(item_id,location_id,quantity,movement_type,source_ref,request_key) VALUES(%(item)s,%(loc)s,5,'gift','raw',%(key)s)"],
            item=self.item, loc=self.loc))

    def test_adjustment_movement_without_its_adjustment_row_is_rejected(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw(
            ["INSERT INTO logistics.stock_movements(item_id,location_id,quantity,movement_type,source_ref,request_key) VALUES(%(item)s,%(loc)s,5,'adjustment','raw',%(key)s)"],
            item=self.item, loc=self.loc))

    def test_write_off_cannot_add_stock(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(kind="write_off", recorded=10, quantity=3))

    def test_write_off_reason_must_come_from_the_list(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(
            kind="write_off", recorded=10, quantity=-1, reason="stolen"))

    def test_count_must_equal_recorded_plus_change(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(recorded=10, counted=9, quantity=-2))

    def test_adjustment_must_start_from_the_ledger_quantity(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(recorded=9, counted=7, quantity=-2))

    def test_movement_rechecks_the_ledger_after_other_stock_moved(self):
        # The adjustment row matched the ledger, but stock moved before its movement.
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw(
            [ADJUSTMENT,
             "INSERT INTO logistics.stock_movements(item_id,location_id,quantity,movement_type,source_ref,request_key) VALUES(%(item)s,%(loc)s,5,'opening','raw',%(key)s)",
             MOVEMENT],
            kind="count", item=self.item, loc=self.loc, lot=None, recorded=10, counted=8, quantity=-2,
            reason="cycle count", note=None, moved=-2, type="adjustment"))

    def test_count_cannot_go_below_reserved(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(recorded=10, counted=3, quantity=-7))

    def test_write_off_cannot_take_reserved_stock(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(
            kind="write_off", recorded=10, quantity=-7, reason="lost"))

    def test_lot_write_off_cannot_take_that_lots_allocation(self):
        a = self.receive_lot(self.serum, 5, "A", "2027-01-31")
        self.receive_lot(self.serum, 5, "B", "2027-06-30")
        self.reserve(self.serum, 5, as_of="2026-12-15")   # all of A; the item still has 5 free in B
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(
            kind="write_off", item=self.serum, lot=a, recorded=5, quantity=-2, reason="damaged"))

    def test_tracked_item_count_needs_a_lot_even_without_a_movement(self):
        self.receive_lot(self.serum, 5, "A", "2027-01-31")
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(
            movement=False, item=self.serum, recorded=5, counted=5, quantity=0))

    def test_nonzero_adjustment_needs_its_movement(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(
            movement=False, recorded=10, counted=8, quantity=-2))

    def test_a_count_cannot_be_booked_as_a_write_off(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(
            recorded=10, counted=8, quantity=-2, type="write_off"))

    def test_movement_quantity_must_match_its_adjustment(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_adjustment(
            recorded=10, counted=8, quantity=-2, moved=-1))

    def test_an_adjustment_has_only_one_movement(self):
        self.rejected(psycopg.errors.Error, lambda: self.raw(
            [ADJUSTMENT, MOVEMENT, MOVEMENT], kind="count", item=self.item, loc=self.loc, lot=None,
            recorded=10, counted=8, quantity=-2, reason="cycle count", note=None, moved=-2, type="adjustment"))

    def test_adjustments_and_their_movements_are_immutable(self):
        stock.write_off(self.conn, self.item, 1, "damaged", "wo-1", location_id=self.loc)
        for statement in ["UPDATE logistics.stock_adjustments SET reason='lost'",
                          "DELETE FROM logistics.stock_adjustments",
                          "UPDATE logistics.stock_movements SET quantity=-2 WHERE movement_type='write_off'",
                          "DELETE FROM logistics.stock_movements WHERE movement_type='write_off'"]:
            with self.subTest(statement=statement):
                self.rejected(psycopg.errors.CheckViolation, lambda: self.raw([statement]))


class RaceTests(AdjustmentCase):
    def test_write_off_and_reservation_race_for_the_last_units(self):
        winners = []
        for round_number in range(ROUNDS):
            item = self.bind("item", f"race-{round_number}")
            self.open(item, 5)
            keys = (self.key("race-wo"), self.key("race-reserve"))
            def attempt(conn, n):
                if n == 0:
                    return stock.write_off(conn, item, 5, "damaged", keys[0], location_id=self.loc)
                return stock.reserve(conn, item, 5, "order-race", keys[1], location_id=self.loc)
            with slowed(stock, "_position"), slowed(stock, "available"):
                written, reserved = self.race(attempt)
            with self.subTest(round=round_number):
                self.assertNotIsInstance(reserved, LogisticsError)
                if isinstance(written, LogisticsError):
                    # The reservation won: the write-off is refused cleanly, not by a raw database error.
                    self.assertIsInstance(written, InsufficientStock)
                    self.assertEqual(reserved["reserved"], 5)
                    winners.append("reserve")
                else:
                    self.assertEqual((written["written_off"], reserved["reserved"]), (5, 0))
                    winners.append("write_off")
                level = self.summary(item)
                self.assertGreaterEqual(level["on_hand"], level["reserved"])
                self.assertEqual(level["available"], 0)
                self.assertEqual(level["on_hand"], 5 if winners[-1] == "reserve" else 0)
        self.assertEqual(len(winners), ROUNDS)
