"""Stock transfers and customer returns against real PostgreSQL.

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
from ..errors import (Conflict, IdempotencyConflict, InsufficientStock, LogisticsError, NotFound,
                      ValidationError)
from .common import PostgresCase

ROUNDS = 5     # each race runs this many times
SLOW = 0.1     # seconds a slowed read waits inside its command's transaction

TRANSFER = """INSERT INTO logistics.stock_transfers(item_id,from_location_id,to_location_id,lot_id,quantity,request_key)
    VALUES(%(item)s,%(src)s,%(dst)s,%(lot)s,%(quantity)s,%(key)s)"""
OUT_LEG = """INSERT INTO logistics.stock_movements
    (item_id,location_id,quantity,movement_type,source_ref,request_key,lot_id,transfer_id)
    VALUES(%(item)s,%(out_loc)s,%(out_qty)s,'transfer_out','raw',%(key)s,%(out_lot)s,
    (SELECT id FROM logistics.stock_transfers WHERE request_key=%(key)s))"""
IN_LEG = """INSERT INTO logistics.stock_movements
    (item_id,location_id,quantity,movement_type,source_ref,request_key,lot_id,transfer_id)
    VALUES(%(item)s,%(in_loc)s,%(in_qty)s,'transfer_in','raw',%(key)s,%(in_lot)s,
    (SELECT id FROM logistics.stock_transfers WHERE request_key=%(key)s))"""
RAW_RESERVATION = """INSERT INTO logistics.stock_reservations(item_id,location_id,order_ref,quantity,request_key)
    VALUES(%(item)s,%(src)s,'raw-order',1,%(key)s)"""

RETURN = """INSERT INTO logistics.customer_returns
    (shipment_line_id,item_id,location_id,lot_id,quantity,condition,request_key)
    VALUES(%(line)s,%(item)s,%(loc)s,%(lot)s,%(quantity)s,%(condition)s,%(key)s)"""
RETURN_MOVEMENT = """INSERT INTO logistics.stock_movements
    (item_id,location_id,quantity,movement_type,source_ref,request_key,lot_id,return_id)
    VALUES(%(item)s,%(move_loc)s,%(moved)s,'return','raw',%(key)s,%(lot)s,
    (SELECT id FROM logistics.customer_returns WHERE request_key=%(key)s))"""
RETURN_WRITE_OFF = """INSERT INTO logistics.stock_adjustments
    (kind,item_id,location_id,lot_id,recorded,quantity,reason,request_key,return_id)
    VALUES(%(kind)s,%(item)s,%(loc)s,%(lot)s,%(recorded)s,%(written)s,%(reason)s,%(key)s,
    (SELECT id FROM logistics.customer_returns WHERE request_key=%(key)s))"""
WRITE_OFF_MOVEMENT = """INSERT INTO logistics.stock_movements
    (item_id,location_id,quantity,movement_type,source_ref,request_key,lot_id,adjustment_id)
    VALUES(%(item)s,%(loc)s,%(written)s,'write_off','raw',%(key)s,%(lot)s,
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


class MovingCase(PostgresCase):
    def setUp(self):
        super().setUp()
        self.item = self.bind("item", "chair")
        self.loc = self.bind("location", "warehouse")
        self.dock = self.bind("location", "dock")
        self.store = self.bind("location", "store")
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

    def shipped_line(self, item, quantity, as_of=None, location=None, dispatch=True, conn=None):
        """Reserve, put on a new shipment and (by default) dispatch; returns the shipment line id."""
        conn = conn or self.conn
        r = stock.reserve(conn, item, quantity, "order-1", self.key("reserve"), as_of, location_id=location or self.loc)
        s = stock.create_shipment(conn, self.key("S"), self.key("shipment"))["shipment_id"]
        line = stock.add_shipment_line(conn, s, r["reservation_id"], quantity, self.key("line"))["shipment_line_id"]
        if dispatch:
            stock.dispatch(conn, s, "Carrier", self.key("dispatch"), as_of or "2026-12-15", tracking_ref="T1")
        return line

    def transfer(self, item, quantity, src, dst, key=None, conn=None, **kw):
        return stock.transfer_stock(conn or self.conn, item, quantity, src, dst, key or self.key("transfer"), **kw)

    def give_back(self, line, quantity, condition, key=None, conn=None, **kw):
        return stock.customer_return(conn or self.conn, line, quantity, condition, key or self.key("return"), **kw)

    def summary(self, item, location=None):
        return stock.stock_summary(self.conn, item, location or self.loc)

    def total(self, item):
        return stock.stock_summary(self.conn, item)["on_hand"]

    def lot_hand(self, lot_id, location=None):
        return self.conn.execute("SELECT COALESCE(sum(quantity),0)::bigint n FROM logistics.stock_movements WHERE lot_id=%s AND location_id=%s",
                                 (lot_id, location or self.loc)).fetchone()["n"]

    def movements(self, kinds=("transfer_out", "transfer_in", "return", "write_off")):
        return [dict(r) for r in self.conn.execute("""SELECT movement_type,location_id,quantity,lot_id,transfer_id,return_id,
            adjustment_id,request_key FROM logistics.stock_movements WHERE movement_type=ANY(%s) ORDER BY id""", (list(kinds),)).fetchall()]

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
        self.assertIs(type(caught.exception), error, f"expected exactly {error.__name__}")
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

    def rejected(self, error, statement, message=None):
        """The database refuses the write, with this guard's own message, and keeps nothing."""
        before = self.snapshot()
        with self.assertRaises(error) as caught:
            statement()
        if message is not None:
            self.assertIn(message, str(caught.exception))
        self.assertEqual(self.snapshot(), before, "a rejected raw write left rows")

    def raw_transfer(self, legs=("out", "in"), extra=(), **overrides):
        params = dict(item=self.item, src=self.loc, dst=self.dock, lot=None, quantity=3)
        params.update(overrides)
        params.setdefault("out_loc", params["src"]); params.setdefault("in_loc", params["dst"])
        params.setdefault("out_qty", -params["quantity"]); params.setdefault("in_qty", params["quantity"])
        params.setdefault("out_lot", params["lot"]); params.setdefault("in_lot", params["lot"])
        statements = [TRANSFER] + list(extra) + [{"out": OUT_LEG, "in": IN_LEG}[leg] for leg in legs]
        self.raw(statements, **params)

    def raw_return(self, statements=None, **overrides):
        params = dict(item=self.item, loc=self.loc, lot=None, quantity=2, condition="resellable",
                      kind="write_off", reason="damaged", recorded=None)
        params.update(overrides)
        params.setdefault("move_loc", params["loc"]); params.setdefault("moved", params["quantity"])
        params.setdefault("written", -params["quantity"])
        if statements is None:
            statements = [RETURN, RETURN_MOVEMENT]
            if params["condition"] == "damaged":
                statements += [RETURN_WRITE_OFF, WRITE_OFF_MOVEMENT]
        self.raw(statements, **params)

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


class TransferTests(MovingCase):
    def test_transfer_books_two_linked_movements_and_keeps_the_total(self):
        self.open(self.item, 10)
        result = self.transfer(self.item, 4, self.loc, self.dock, key="move-1", note="restock front")
        self.assertEqual((result["source_on_hand"], result["note"], result["lot_id"]), (6, "restock front", None))
        self.assertEqual((self.summary(self.item)["on_hand"], self.summary(self.item, self.dock)["on_hand"]), (6, 4))
        self.assertEqual(self.total(self.item), 10)
        self.assertEqual([(m["movement_type"], m["location_id"], m["quantity"], m["transfer_id"], m["request_key"]) for m in self.movements()],
                         [("transfer_out", self.loc, -4, result["transfer_id"], "move-1"),
                          ("transfer_in", self.dock, 4, result["transfer_id"], "move-1")])
        row = self.conn.execute("SELECT item_id,from_location_id,to_location_id,lot_id,quantity,note FROM logistics.stock_transfers").fetchone()
        self.assertEqual(dict(row), dict(item_id=self.item, from_location_id=self.loc, to_location_id=self.dock,
                                         lot_id=None, quantity=4, note="restock front"))

    def test_transfer_of_a_lot_keeps_its_number_and_expiry(self):
        a = self.receive_lot(self.serum, 6, "A", "2027-01-31")
        result = self.transfer(self.serum, 4, self.loc, self.dock, lot_id=a)
        self.assertEqual((result["lot_id"], result["lot_number"], result["expiry_date"]), (a, "A", "2027-01-31"))
        self.assertEqual((self.lot_hand(a), self.lot_hand(a, self.dock)), (2, 4))
        self.assertEqual([m["lot_id"] for m in self.movements()], [a, a])
        lots = stock.lots(self.conn, self.serum)
        self.assertEqual([(l["lot_id"], l["lot_number"], l["on_hand"]) for l in lots], [(a, "A", 6)])
        self.assertEqual(lots[0]["expiry_date"], "2027-01-31")
        # The moved units are the same lot at the dock: unusable after its expiry, usable up to it.
        self.assertEqual(self.reserve(self.serum, 1, as_of="2027-02-01", location=self.dock)["reserved"], 0)
        self.assertEqual(self.reserve(self.serum, 9, as_of="2027-01-31", location=self.dock)["reserved"], 4)

    def test_transferred_stock_can_be_reserved_and_shipped_at_the_destination(self):
        self.open(self.item, 5)
        self.transfer(self.item, 5, self.loc, self.dock)
        self.shipped_line(self.item, 5, location=self.dock)
        self.assertEqual(self.summary(self.item, self.dock), dict(item_id=self.item, location_id=self.dock, on_hand=0, reserved=0, available=0))
        self.assertEqual(self.total(self.item), 0)

    def test_transfer_may_take_exactly_the_unreserved_stock(self):
        self.open(self.item, 10)
        self.reserve(self.item, 7)
        self.refused(InsufficientStock, lambda: self.transfer(self.item, 4, self.loc, self.dock, key="move-1"))
        self.transfer(self.item, 3, self.loc, self.dock, key="move-1")   # the refused key was not consumed
        self.assertEqual(self.summary(self.item), dict(item_id=self.item, location_id=self.loc, on_hand=7, reserved=7, available=0))

    def test_lot_transfer_cannot_take_that_lots_allocation(self):
        a = self.receive_lot(self.serum, 5, "A", "2027-01-31")
        b = self.receive_lot(self.serum, 5, "B", "2027-06-30")
        self.reserve(self.serum, 5, as_of="2026-12-15")   # earliest expiry first: all of A
        self.refused(InsufficientStock, lambda: self.transfer(self.serum, 1, self.loc, self.dock, lot_id=a))
        self.transfer(self.serum, 5, self.loc, self.dock, lot_id=b)
        self.assertEqual((self.lot_hand(a), self.lot_hand(b), self.lot_hand(b, self.dock)), (5, 0, 5))

    def test_held_and_expired_lots_can_be_moved_but_stay_unusable(self):
        held = self.receive_lot(self.serum, 3, "H", "2027-06-30")
        old = self.receive_lot(self.serum, 2, "OLD", "2026-11-30")
        stock.hold_lot(self.conn, held, "contamination", self.key("hold"))
        self.transfer(self.serum, 3, self.loc, self.store, lot_id=held, note="quarantine")
        self.transfer(self.serum, 2, self.loc, self.store, lot_id=old)
        self.assertEqual((self.lot_hand(held, self.store), self.lot_hand(old, self.store)), (3, 2))
        self.assertEqual(self.reserve(self.serum, 1, as_of="2026-12-15", location=self.store)["reserved"], 0)

    def test_same_source_and_destination_is_refused_before_any_work(self):
        self.open(self.item, 10)
        error = self.refused(ValidationError, lambda: self.transfer(self.item, 1, self.loc, self.loc))
        self.assertIn("two different locations", str(error))

    def test_transfer_refusals_write_nothing(self):
        self.open(self.item, 10)
        a = self.receive_lot(self.serum, 6, "A", "2027-01-31")
        other = self.bind("item", "vaccine")
        stock.track_lots(self.conn, other, self.key("track"))
        other_lot = self.receive_lot(other, 2, "V", "2027-03-31")
        move = lambda item, quantity, src=self.loc, dst=self.dock, **kw: (lambda: self.transfer(item, quantity, src, dst, **kw))
        for error, call in [
            (ValidationError, move(self.item, 1, self.loc, self.loc)),       # same source and destination
            (InsufficientStock, move(self.item, 11)),                        # more than on hand
            (InsufficientStock, move(self.item, 1, self.dock, self.loc)),    # nothing at the source
            (ValidationError, move(self.item, 0)),
            (ValidationError, move(self.item, -2)),
            (ValidationError, move(self.item, True)),
            (ValidationError, move(self.item, "1")),
            (ValidationError, move(self.item, 1, None, self.dock)),          # both locations are required
            (ValidationError, move(self.item, 1, self.loc, None)),
            (ValidationError, move(self.item, 1, self.loc, self.item)),      # not a location binding
            (ValidationError, move(self.item, 1, self.item, self.loc)),
            (ValidationError, move(self.loc, 1)),                            # not an item binding
            (ValidationError, move(self.item, 1, note="  ")),
            (ValidationError, move(self.item, 1, note=5)),
            (ValidationError, move(self.serum, 1)),                          # tracked item needs a lot
            (ValidationError, move(self.item, 1, lot_id=a)),                 # untracked item takes none
            (ValidationError, move(self.serum, 1, lot_id=other_lot)),        # another item's lot
            (NotFound, move(self.serum, 1, lot_id=999999)),
            (ValidationError, move(self.serum, 1, lot_id=0)),
        ]:
            with self.subTest(error=error.__name__):
                self.refused(error, call)


class ReturnTests(MovingCase):
    def test_resellable_return_goes_back_into_available_stock_at_the_named_location(self):
        self.open(self.item, 10)
        line = self.shipped_line(self.item, 4)
        result = self.give_back(line, 3, "resellable", key="ret-1", location_id=self.dock, note="unopened")
        self.assertEqual((result["shipped"], result["returned"], result["still_returnable"]), (4, 3, 1))
        self.assertEqual((result["location_id"], result["adjustment_id"], result["write_off_movement_id"]), (self.dock, None, None))
        self.assertEqual(self.summary(self.item, self.dock)["available"], 3)
        self.assertEqual(self.summary(self.item)["on_hand"], 6)
        self.assertEqual([(m["movement_type"], m["location_id"], m["quantity"], m["return_id"]) for m in self.movements()],
                         [("return", self.dock, 3, result["return_id"])])
        row = self.conn.execute("SELECT shipment_line_id,item_id,location_id,quantity,condition,note FROM logistics.customer_returns").fetchone()
        self.assertEqual(dict(row), dict(shipment_line_id=line, item_id=self.item, location_id=self.dock,
                                         quantity=3, condition="resellable", note="unopened"))
        # Back on sale: a new order can take it.
        self.assertEqual(self.reserve(self.item, 3, location=self.dock)["reserved"], 3)

    def test_damaged_return_is_recorded_and_written_off_together(self):
        self.open(self.item, 10)
        line = self.shipped_line(self.item, 4)
        result = self.give_back(line, 2, "damaged", key="ret-1", note="crushed in transit")
        self.assertEqual(result["location_id"], self.loc)      # defaults to where the line shipped from
        self.assertEqual(self.summary(self.item)["on_hand"], 6)
        self.assertEqual([(m["movement_type"], m["quantity"], m["return_id"], m["adjustment_id"]) for m in self.movements()],
                         [("return", 2, result["return_id"], None), ("write_off", -2, None, result["adjustment_id"])])
        row = self.conn.execute("SELECT kind,recorded,quantity,reason,note,return_id,request_key FROM logistics.stock_adjustments").fetchone()
        self.assertEqual(dict(row), dict(kind="write_off", recorded=8, quantity=-2, reason="damaged",
                                         note="crushed in transit", return_id=result["return_id"], request_key="ret-1"))

    def test_damaged_return_at_a_named_location_never_touches_reserved_stock(self):
        self.open(self.item, 10)
        line = self.shipped_line(self.item, 4)
        self.reserve(self.item, 6)                       # everything left at the warehouse is reserved
        self.give_back(line, 2, "damaged", location_id=self.loc)
        self.give_back(line, 1, "damaged", location_id=self.store)
        self.assertEqual(self.summary(self.item), dict(item_id=self.item, location_id=self.loc, on_hand=6, reserved=6, available=0))
        self.assertEqual(self.summary(self.item, self.store)["on_hand"], 0)

    def test_returns_stop_at_shipped_less_earlier_returns(self):
        self.open(self.item, 10)
        line = self.shipped_line(self.item, 5)
        self.give_back(line, 2, "resellable", location_id=self.loc)
        self.refused(InsufficientStock, lambda: self.give_back(line, 4, "damaged"))
        self.assertEqual(self.give_back(line, 3, "damaged")["still_returnable"], 0)
        self.refused(InsufficientStock, lambda: self.give_back(line, 1, "resellable", location_id=self.dock))
        self.assertEqual(self.summary(self.item)["on_hand"], 7)

    def test_lot_return_goes_back_to_its_own_lot_and_limit(self):
        a = self.receive_lot(self.serum, 4, "A", "2027-01-31")
        b = self.receive_lot(self.serum, 4, "B", "2027-06-30")
        c = self.receive_lot(self.serum, 4, "C", "2027-09-30")
        line = self.shipped_line(self.serum, 6, as_of="2026-12-15")    # 4 from A, then 2 from B
        result = self.give_back(line, 2, "resellable", location_id=self.dock, lot_id=b)
        self.assertEqual((result["lot_number"], result["expiry_date"], result["still_returnable"]), ("B", "2027-06-30", 0))
        self.refused(InsufficientStock, lambda: self.give_back(line, 1, "resellable", location_id=self.dock, lot_id=b))
        self.refused(ValidationError, lambda: self.give_back(line, 1, "resellable", location_id=self.dock, lot_id=c))
        self.give_back(line, 4, "damaged", lot_id=a)
        self.assertEqual((self.lot_hand(a), self.lot_hand(b), self.lot_hand(b, self.dock)), (0, 2, 2))
        self.assertEqual([(m["movement_type"], m["lot_id"], m["quantity"]) for m in self.movements()],
                         [("return", b, 2), ("return", a, 4), ("write_off", a, -4)])

    def test_return_is_allowed_in_every_state_after_dispatch(self):
        # Most returns come after delivery; any carrier state after dispatch qualifies.
        self.open(self.item, 20)
        for events, status in [
            ([], "dispatched"),
            (["in_transit"], "in_transit"),
            (["in_transit", "delivery_failed"], "exception"),
            (["in_transit", "delivered"], "delivered"),
            (["in_transit", "delivered", "exception"], "delivered"),   # delivered is terminal
        ]:
            with self.subTest(status=status, events=events):
                line = self.shipped_line(self.item, 2)
                sid = self.conn.execute("SELECT shipment_id FROM logistics.shipment_lines WHERE id=%s", (line,)).fetchone()["shipment_id"]
                for hour, event in enumerate(events, 10):
                    stock.record_tracking_event(self.conn, sid, event, f"2026-12-16T{hour}:00:00Z", self.key("event"))
                self.assertEqual(stock.shipment(self.conn, sid)["status"], status)
                self.assertEqual(self.give_back(line, 1, "resellable", location_id=self.dock)["still_returnable"], 1)
                self.assertEqual(self.give_back(line, 1, "damaged")["still_returnable"], 0)
        self.assertEqual(self.summary(self.item, self.dock)["on_hand"], 5)

    def test_return_needs_a_dispatched_line(self):
        self.open(self.item, 10)
        draft = self.shipped_line(self.item, 4, dispatch=False)
        self.refused(Conflict, lambda: self.give_back(draft, 1, "resellable", location_id=self.loc))

    def test_return_refusals_write_nothing(self):
        self.open(self.item, 10)
        line = self.shipped_line(self.item, 4)
        a = self.receive_lot(self.serum, 6, "A", "2027-01-31")
        lot_line = self.shipped_line(self.serum, 2, as_of="2026-12-15")
        other = self.bind("item", "vaccine")
        stock.track_lots(self.conn, other, self.key("track"))
        other_lot = self.receive_lot(other, 2, "V", "2027-03-31")
        back = lambda line, quantity, condition="resellable", **kw: (
            lambda: self.give_back(line, quantity, condition, **{"location_id": self.dock, **kw}))
        for error, call in [
            (InsufficientStock, back(line, 5)),                              # more than shipped
            (NotFound, back(999999, 1)),
            (ValidationError, back(0, 1)),
            (ValidationError, back(line, 0)),
            (ValidationError, back(line, -1)),
            (ValidationError, back(line, True)),
            (ValidationError, back(line, 1, "Damaged")),
            (ValidationError, back(line, 1, "lost")),
            (ValidationError, back(line, 1, None)),
            (ValidationError, back(line, 1, location_id=None)),              # resellable needs a named location
            (ValidationError, back(line, 1, location_id=self.item)),         # not a location binding
            (ValidationError, back(line, 1, "damaged", location_id=self.item)),
            (ValidationError, back(line, 1, note="")),
            (ValidationError, back(line, 1, lot_id=a)),                      # untracked item takes no lot
            (ValidationError, back(lot_line, 1)),                            # tracked item names the lot
            (ValidationError, back(lot_line, 1, lot_id=other_lot)),          # another item's lot
            (NotFound, back(lot_line, 1, lot_id=999999)),
        ]:
            with self.subTest(error=error.__name__):
                self.refused(error, call)


class ReplayTests(MovingCase):
    def test_transfer_replay_returns_the_saved_result_and_writes_nothing(self):
        self.open(self.item, 10)
        first = self.transfer(self.item, 4, self.loc, self.dock, key="move-1")
        stock.receive(self.conn, self.item, 3, "po-1", self.key("receive"), location_id=self.loc)
        before = self.snapshot()
        with self.newconn() as other:
            self.assertEqual(self.transfer(self.item, 4, self.loc, self.dock, key="move-1", conn=other), first)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((self.summary(self.item)["on_hand"], self.summary(self.item, self.dock)["on_hand"]), (9, 4))

    def test_return_replay_returns_the_saved_result_and_writes_nothing(self):
        self.open(self.item, 10)
        line = self.shipped_line(self.item, 4)
        first = self.give_back(line, 2, "damaged", key="ret-1", note="torn")
        second = self.give_back(line, 1, "resellable", key="ret-2", location_id=self.dock)
        before = self.snapshot()
        with self.newconn() as other:
            self.assertEqual(self.give_back(line, 2, "damaged", key="ret-1", note="torn", conn=other), first)
            self.assertEqual(self.give_back(line, 1, "resellable", key="ret-2", location_id=self.dock, conn=other), second)
        self.assertEqual(self.snapshot(), before)

    def test_changed_content_and_shared_keys_conflict(self):
        self.open(self.item, 10)
        a = self.receive_lot(self.serum, 6, "A", "2027-01-31")
        self.transfer(self.item, 2, self.loc, self.dock, key="move-1")
        self.transfer(self.serum, 1, self.loc, self.dock, key="move-lot", lot_id=a)
        line = self.shipped_line(self.item, 4)
        self.give_back(line, 1, "resellable", key="ret-1", location_id=self.dock)
        self.give_back(line, 1, "damaged", key="ret-2")
        stock.write_off(self.conn, self.item, 1, "damaged", "wo-1", location_id=self.loc)
        stock.count_stock(self.conn, self.item, 2, "cycle count", "count-1", location_id=self.dock)
        stock.reserve(self.conn, self.item, 1, "order-2", "reserve-1", location_id=self.loc)
        for call in [
            lambda: self.transfer(self.item, 3, self.loc, self.dock, key="move-1"),
            lambda: self.transfer(self.item, 2, self.loc, self.store, key="move-1"),
            lambda: self.transfer(self.item, 2, self.dock, self.loc, key="move-1"),
            lambda: self.transfer(self.item, 2, self.loc, self.dock, key="move-1", note="x"),
            lambda: self.transfer(self.serum, 1, self.loc, self.store, key="move-lot", lot_id=a),
            lambda: self.give_back(line, 2, "resellable", key="ret-1", location_id=self.dock),
            lambda: self.give_back(line, 1, "damaged", key="ret-1", location_id=self.dock),
            lambda: self.give_back(line, 1, "resellable", key="ret-1", location_id=self.store),
            lambda: self.give_back(line, 1, "resellable", key="ret-1", location_id=self.dock, note="x"),
            lambda: self.give_back(line, 1, "damaged", key="ret-2", location_id=self.loc),   # was defaulted
            # One key space across every command.
            lambda: self.transfer(self.item, 1, self.loc, self.dock, key="ret-1"),
            lambda: self.transfer(self.item, 1, self.loc, self.dock, key="wo-1"),
            lambda: self.transfer(self.item, 1, self.loc, self.dock, key="count-1"),
            lambda: self.give_back(line, 1, "resellable", key="move-1", location_id=self.dock),
            lambda: self.give_back(line, 1, "damaged", key="wo-1"),
            lambda: self.give_back(line, 1, "resellable", key="reserve-1", location_id=self.dock),
            lambda: stock.write_off(self.conn, self.item, 1, "damaged", "ret-2", location_id=self.loc),
            lambda: stock.count_stock(self.conn, self.item, 2, "cycle count", "move-1", location_id=self.dock),
        ]:
            with self.subTest():
                self.refused(IdempotencyConflict, call)


class TransferRawSqlTests(MovingCase):
    """The database itself enforces the transfer rules; the command is not the only gate."""

    def setUp(self):
        super().setUp()
        self.open(self.item, 10)
        self.reserve(self.item, 4)     # free: 6

    def test_a_well_formed_raw_transfer_is_accepted(self):
        # Control: the rejections below are the guards, not a broken raw helper.
        self.raw_transfer(quantity=6)
        self.assertEqual((self.summary(self.item)["on_hand"], self.summary(self.item, self.dock)["on_hand"]), (4, 6))

    def test_source_and_destination_must_differ(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(dst=self.loc),
                      "stock_transfer_two_locations")

    def test_transfer_row_cannot_take_reserved_stock(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(quantity=7, legs=()),
                      "transfer would take reserved stock")

    def test_transfer_row_cannot_exceed_stock_at_the_source(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(src=self.dock, dst=self.loc, quantity=1),
                      "transfer exceeds stock at the source")

    def test_outgoing_leg_rechecks_reserved_stock(self):
        # The transfer row fitted, but stock was reserved before its outgoing leg.
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(quantity=6, extra=[RAW_RESERVATION]),
                      "transfer would take reserved stock")

    def test_transfer_without_its_incoming_leg_is_rejected(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(legs=("out",)),
                      "transfer must have exactly its two ledger movements")

    def test_transfer_without_its_outgoing_leg_is_rejected(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(legs=("in",)),
                      "transfer must have exactly its two ledger movements")

    def test_legs_must_move_the_same_quantity(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(in_qty=4),
                      "transfer movement mismatch")

    def test_incoming_leg_must_land_at_the_destination(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(in_loc=self.store),
                      "transfer movement mismatch")

    def test_lot_cannot_change_on_the_way(self):
        a = self.receive_lot(self.serum, 5, "A", "2027-01-31")
        b = self.receive_lot(self.serum, 5, "B", "2027-06-30")
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(item=self.serum, lot=a, in_lot=b),
                      "transfer movement mismatch")

    def test_tracked_transfer_needs_a_lot(self):
        self.receive_lot(self.serum, 5, "A", "2027-01-31")
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(item=self.serum, legs=()),
                      "transfer lot tracking mismatch")

    def test_lot_transfer_cannot_take_that_lots_allocation(self):
        a = self.receive_lot(self.serum, 5, "A", "2027-01-31")
        self.receive_lot(self.serum, 5, "B", "2027-06-30")
        self.reserve(self.serum, 5, as_of="2026-12-15")   # all of A; the item still has 5 free in B
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_transfer(item=self.serum, lot=a, quantity=1),
                      "transfer would take reserved stock")

    def test_a_leg_cannot_be_booked_twice(self):
        self.rejected(psycopg.errors.UniqueViolation, lambda: self.raw_transfer(legs=("out", "in", "in")))

    def test_transfer_leg_without_a_transfer_is_rejected(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw(
            ["INSERT INTO logistics.stock_movements(item_id,location_id,quantity,movement_type,source_ref,request_key) VALUES(%(item)s,%(loc)s,5,'transfer_in','raw',%(key)s)"],
            item=self.item, loc=self.dock))

    def test_transfers_are_immutable(self):
        self.transfer(self.item, 1, self.loc, self.dock)
        for statement in ["UPDATE logistics.stock_transfers SET quantity=2",
                          "DELETE FROM logistics.stock_transfers",
                          "UPDATE logistics.stock_movements SET quantity=-2 WHERE movement_type='transfer_out'",
                          "DELETE FROM logistics.stock_movements WHERE movement_type='transfer_in'"]:
            with self.subTest(statement=statement):
                self.rejected(psycopg.errors.CheckViolation, lambda: self.raw([statement]), "rows are immutable")


class ReturnRawSqlTests(MovingCase):
    """The database itself enforces the return rules; the command is not the only gate."""

    def setUp(self):
        super().setUp()
        self.open(self.item, 10)
        self.line = self.shipped_line(self.item, 4)      # warehouse now holds 6

    def test_well_formed_raw_returns_are_accepted(self):
        # Controls: the rejections below are the guards, not a broken raw helper.
        self.raw_return(line=self.line, quantity=2, loc=self.dock)
        self.raw_return(line=self.line, quantity=2, condition="damaged", recorded=8)
        self.assertEqual((self.summary(self.item)["on_hand"], self.summary(self.item, self.dock)["on_hand"]), (6, 2))

    def test_return_cannot_exceed_what_the_line_shipped(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(line=self.line, quantity=5),
                      "return exceeds what the line shipped less earlier returns")

    def test_return_counts_earlier_returns(self):
        self.give_back(self.line, 3, "resellable", location_id=self.dock)
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(line=self.line, quantity=2),
                      "return exceeds what the line shipped less earlier returns")

    def test_undispatched_line_cannot_be_returned(self):
        draft = self.shipped_line(self.item, 2, dispatch=False)
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(line=draft, quantity=1),
                      "only a dispatched shipment line can be returned")

    def test_return_item_must_match_its_line(self):
        other = self.bind("item", "table")
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(line=self.line, item=other, quantity=1, statements=[RETURN]),
                      "return item does not match its shipment line")

    def test_tracked_return_needs_a_lot(self):
        self.receive_lot(self.serum, 5, "A", "2027-01-31")
        line = self.shipped_line(self.serum, 2, as_of="2026-12-15")
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(line=line, item=self.serum, quantity=1, statements=[RETURN]),
                      "return lot tracking mismatch")

    def test_lot_return_is_limited_to_that_lot(self):
        a = self.receive_lot(self.serum, 2, "A", "2027-01-31")
        b = self.receive_lot(self.serum, 5, "B", "2027-06-30")
        line = self.shipped_line(self.serum, 3, as_of="2026-12-15")     # 2 from A, 1 from B
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(line=line, item=self.serum, lot=b, quantity=2),
                      "return exceeds what the line shipped less earlier returns")
        self.raw_return(line=line, item=self.serum, lot=a, quantity=2)

    def test_return_needs_its_movement(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(line=self.line, statements=[RETURN]),
                      "return must have exactly its one ledger movement")

    def test_movement_must_match_its_return(self):
        for overrides in [dict(moved=1), dict(move_loc=self.store)]:
            with self.subTest(**overrides):
                self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(line=self.line, loc=self.dock, **overrides),
                              "return movement mismatch")

    def test_return_has_only_one_movement(self):
        self.rejected(psycopg.errors.UniqueViolation, lambda: self.raw_return(
            line=self.line, statements=[RETURN, RETURN_MOVEMENT, RETURN_MOVEMENT]))

    def test_damaged_return_is_written_off_only_once(self):
        again = RETURN_WRITE_OFF.replace("%(recorded)s", "6")    # the ledger after the first write-off
        self.rejected(psycopg.errors.UniqueViolation, lambda: self.raw_return(
            line=self.line, condition="damaged", recorded=8,
            statements=[RETURN, RETURN_MOVEMENT, RETURN_WRITE_OFF, WRITE_OFF_MOVEMENT, again]))

    def test_damaged_return_must_be_written_off(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(
            line=self.line, condition="damaged", statements=[RETURN, RETURN_MOVEMENT]),
            "a damaged return, and only a damaged return, is written off")

    def test_resellable_return_cannot_be_written_off(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(
            line=self.line, recorded=8, statements=[RETURN, RETURN_MOVEMENT, RETURN_WRITE_OFF, WRITE_OFF_MOVEMENT]),
            "return write-off mismatch")

    def test_damaged_return_is_written_off_in_full(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(
            line=self.line, condition="damaged", recorded=8, written=-1),
            "return write-off mismatch")

    def test_damaged_return_is_booked_in_before_it_is_written_off(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(
            line=self.line, condition="damaged", recorded=6,
            statements=[RETURN, RETURN_WRITE_OFF, WRITE_OFF_MOVEMENT, RETURN_MOVEMENT]),
            "a damaged return is booked in before it is written off")

    def test_return_write_off_is_a_damaged_write_off(self):
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(
            line=self.line, condition="damaged", recorded=8, reason="lost"),
            "stock_adjustment_return_damaged")

    def test_return_write_off_follows_write_off_rules(self):
        # recorded must be the ledger quantity after the units came back (8), as for any write-off.
        self.rejected(psycopg.errors.CheckViolation, lambda: self.raw_return(
            line=self.line, condition="damaged", recorded=6),
            "adjustment must start from the ledger quantity")

    def test_returns_are_immutable(self):
        self.give_back(self.line, 1, "damaged")
        for statement in ["UPDATE logistics.customer_returns SET quantity=2",
                          "DELETE FROM logistics.customer_returns",
                          "UPDATE logistics.stock_adjustments SET return_id=NULL",
                          "DELETE FROM logistics.stock_movements WHERE movement_type='return'"]:
            with self.subTest(statement=statement):
                self.rejected(psycopg.errors.CheckViolation, lambda: self.raw([statement]), "rows are immutable")


class RaceTests(MovingCase):
    def test_two_transfers_race_to_drain_one_location(self):
        winners = []
        for round_number in range(ROUNDS):
            item = self.bind("item", f"race-{round_number}")
            self.open(item, 5)
            keys = (self.key("race-dock"), self.key("race-store"))
            destinations = (self.dock, self.store)
            def attempt(conn, n):
                return stock.transfer_stock(conn, item, 5, self.loc, destinations[n], keys[n])
            with slowed(stock, "_position"):
                outcomes = self.race(attempt)
            with self.subTest(round=round_number):
                won = [n for n, o in enumerate(outcomes) if not isinstance(o, LogisticsError)]
                self.assertEqual(len(won), 1, outcomes)
                # The loser is refused cleanly, not by a raw database error.
                self.assertIsInstance(outcomes[1 - won[0]], InsufficientStock)
                winners.append(won[0])
                self.assertEqual(self.summary(item)["on_hand"], 0)
                self.assertEqual(self.summary(item, destinations[won[0]])["on_hand"], 5)
                self.assertEqual(self.summary(item, destinations[1 - won[0]])["on_hand"], 0)
                self.assertEqual(self.total(item), 5)
        self.assertEqual(len(winners), ROUNDS)

    def test_two_returns_race_for_the_same_shipped_line(self):
        winners = []
        for round_number in range(ROUNDS):
            item = self.bind("item", f"race-{round_number}")
            self.open(item, 5)
            line = self.shipped_line(item, 5)
            keys = (self.key("race-resell"), self.key("race-damaged"))
            def attempt(conn, n):
                # Different locations: only the item lock can serialize them.
                if n == 0:
                    return stock.customer_return(conn, line, 3, "resellable", keys[0], location_id=self.dock)
                return stock.customer_return(conn, line, 3, "damaged", keys[1])
            with slowed(stock, "_returnable"):
                outcomes = self.race(attempt)
            with self.subTest(round=round_number):
                won = [n for n, o in enumerate(outcomes) if not isinstance(o, LogisticsError)]
                self.assertEqual(len(won), 1, outcomes)
                self.assertIsInstance(outcomes[1 - won[0]], InsufficientStock)
                winners.append(won[0])
                returned = self.conn.execute("SELECT COALESCE(sum(quantity),0)::bigint n FROM logistics.customer_returns WHERE shipment_line_id=%s",
                                             (line,)).fetchone()["n"]
                self.assertEqual(returned, 3)
                self.assertEqual(self.summary(item, self.dock)["on_hand"], 3 if won[0] == 0 else 0)
                self.assertEqual(self.summary(item)["on_hand"], 0)
        self.assertEqual(len(winners), ROUNDS)

    def test_raw_returns_of_one_line_are_serialized_by_the_database(self):
        """Without the commands' own lock, the database guard still lets only one through."""
        for round_number in range(ROUNDS):
            item = self.bind("item", f"race-{round_number}")
            self.open(item, 5)
            line = self.shipped_line(item, 5)
            locations = (self.dock, self.store)
            def attempt(conn, n):
                key = self.key(f"raw-race-{n}")
                params = dict(key=key, line=line, item=item, loc=locations[n], move_loc=locations[n], lot=None,
                              quantity=3, moved=3, condition="resellable")
                try:
                    with conn.transaction():
                        conn.execute("INSERT INTO logistics.command_requests(idempotency_key,operation,payload) VALUES(%s,'test.raw','{}')", (key,))
                        conn.execute(RETURN, params)
                        conn.execute("SELECT pg_sleep(%s)", (SLOW,))   # hold the gap between the check and commit open
                        conn.execute(RETURN_MOVEMENT, params)
                    return "returned"
                except psycopg.errors.CheckViolation as exc:
                    return exc
            outcomes = self.race(attempt)
            with self.subTest(round=round_number):
                self.assertEqual(sorted(o == "returned" for o in outcomes), [False, True], outcomes)
                loser = next(o for o in outcomes if o != "returned")
                self.assertIn("return exceeds what the line shipped less earlier returns", str(loser))
                returned = self.conn.execute("SELECT COALESCE(sum(quantity),0)::bigint n FROM logistics.customer_returns WHERE shipment_line_id=%s",
                                             (line,)).fetchone()["n"]
                self.assertEqual(returned, 3)
