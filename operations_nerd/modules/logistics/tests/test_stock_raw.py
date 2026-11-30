"""Stock rules the database itself enforces, ported from the original engine (68554a1).

Every write here is plain SQL that bypasses stock.py, so whatever is rejected is
rejected by PostgreSQL (CHECKs, foreign keys, triggers). Each rejection names the
rule that should fire. Commands are used only to set up state.
"""
import unittest

import psycopg
from psycopg.errors import CheckViolation, DataError, ForeignKeyViolation, NotNullViolation, UniqueViolation

from .. import stock
from .common import PostgresCase

TODAY = "2026-10-23"
MOVE = """INSERT INTO logistics.stock_movements(item_id,location_id,quantity,movement_type,reservation_id,lot_id,as_of,
    shipment_id,shipment_line_id,source_ref,request_key)
    VALUES(%(item)s,%(location)s,%(quantity)s,%(type)s,%(reservation)s,%(lot)s,%(as_of)s,%(shipment)s,%(line)s,%(source)s,%(key)s) RETURNING id"""
THIS_RESERVATION = "(SELECT max(id) FROM logistics.stock_reservations WHERE request_key=%(key)s)"


class RawStockRuleTests(PostgresCase):
    def setUp(self):
        super().setUp()
        self.item = self.bind("item","chair",{"name":"Chair"})
        self.food = self.bind("item","food",{"name":"Food"})
        self.location = self.bind("location","warehouse",{"name":"Warehouse"})
        stock.track_lots(self.conn,self.food,"track-food")

    # Statements for self.raw(); each is (SQL, params) and uses the write's request key.

    def lot(self, number, expiry=None, item=None):
        return ("INSERT INTO logistics.stock_lots(item_id,lot_number,expiry_date) VALUES(%(item)s,%(number)s,%(expiry)s) RETURNING id",
                dict(item=item or self.food,number=number,expiry=expiry))

    def move(self, quantity, type, item=None, location=None, reservation=None, lot=None, as_of=None,
             shipment=None, line=None, source="raw", **extra):
        return (MOVE,dict(item=item or self.item,location=location or self.location,quantity=quantity,type=type,
                          reservation=reservation,lot=lot,as_of=as_of,shipment=shipment,line=line,source=source,**extra))

    def ship(self, reservation, quantity, lot=None, as_of=TODAY, item=None, **extra):
        return self.move(-quantity,"shipment",item=item or (self.food if lot else self.item),reservation=reservation,
                         lot=lot,as_of=as_of,**extra)

    def reservation(self, quantity, item=None, status="active", shipped=0, order="raw", location=None, **extra):
        return ("""INSERT INTO logistics.stock_reservations(item_id,location_id,order_ref,quantity,quantity_shipped,status,request_key)
                   VALUES(%(item)s,%(location)s,%(order)s,%(quantity)s,%(shipped)s,%(status)s,%(key)s) RETURNING id""",
                dict(item=item or self.item,location=location or self.location,order=order,quantity=quantity,
                     shipped=shipped,status=status,**extra))

    def allocation(self, lot, quantity, as_of=TODAY):
        """An allocation of the reservation this same write inserted."""
        return (f"""INSERT INTO logistics.lot_allocations(reservation_id,item_id,lot_id,quantity,as_of)
                    VALUES({THIS_RESERVATION},%(item)s,%(alloc_lot)s,%(alloc_quantity)s,%(alloc_as_of)s) RETURNING reservation_id AS id""",
                dict(item=self.food,alloc_lot=lot,alloc_quantity=quantity,alloc_as_of=as_of))

    def reserve_lots(self, allocations, as_of=TODAY):
        """A food reservation and its allocations [(lot_id, quantity)], in one write the way stock.py does."""
        total=sum(q for _,q in allocations)
        return self.raw(self.reservation(total,item=self.food),*[self.allocation(lot,q,as_of) for lot,q in allocations])["id"]

    def hold(self, lot, event, reason="qa", **extra):
        return ("INSERT INTO logistics.stock_lot_holds(lot_id,event,reason,request_key) VALUES(%(lot)s,%(event)s,%(reason)s,%(key)s) RETURNING id",
                dict(lot=lot,event=event,reason=reason,**extra))

    def shipment(self, number, **extra):
        return ("INSERT INTO logistics.shipments(shipment_number,request_key) VALUES(%(number)s,%(key)s) RETURNING id",dict(number=number,**extra))

    def line(self, shipment, reservation, quantity):
        return ("INSERT INTO logistics.shipment_lines(shipment_id,reservation_id,quantity) VALUES(%(s)s,%(r)s,%(q)s) RETURNING id",
                dict(s=shipment,r=reservation,q=quantity))

    def dispatch(self, shipment, carrier="Carrier", label="LBL", tracking=None, as_of=TODAY, **extra):
        return ("""INSERT INTO logistics.shipment_dispatches(shipment_id,carrier,label_ref,tracking_ref,as_of,request_key)
                   VALUES(%(dispatch_shipment)s,%(carrier)s,%(label)s,%(tracking)s,%(dispatch_as_of)s,%(key)s)""",
                dict(dispatch_shipment=shipment,carrier=carrier,label=label,tracking=tracking,dispatch_as_of=as_of,**extra))

    def event(self, shipment, event, occurred_at="2026-10-23T12:00:00Z", **extra):
        return ("INSERT INTO logistics.shipment_events(shipment_id,event,occurred_at,request_key) VALUES(%(s)s,%(e)s,%(at)s,%(key)s) RETURNING id",
                dict(s=shipment,e=event,at=occurred_at,**extra))

    # Checks

    def check(self, table, definition):
        """The quoted name of the one CHECK constraint on table whose definition contains this text."""
        rows=self.conn.execute("SELECT conname,pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conrelid=%s::regclass AND contype='c'",
                               ("logistics."+table,)).fetchall()
        names=[r["conname"] for r in rows if definition in r["d"]]
        self.assertEqual(len(names),1,(table,definition,[r["d"] for r in rows]))
        return f'"{names[0]}"'

    def rejected(self, error, message, *statements):
        with self.assertRaisesRegex(error,message):
            self.raw(*statements)

    def opening(self, quantity, item=None, lot=None, location=None):
        return self.raw(self.move(quantity,"opening",item=item or (self.food if lot else self.item),lot=lot,location=location))["id"]

    def shipped_and_status(self, reservation_id):
        row=self.conn.execute("SELECT quantity_shipped,status FROM logistics.stock_reservations WHERE id=%s",(reservation_id,)).fetchone()
        return row["quantity_shipped"],row["status"]

    def lot_levels(self):
        return {lot["lot_number"]:(lot["on_hand"],lot["allocated"],lot["free"]) for lot in stock.lots(self.conn,self.food)}

    def stock_rows(self):
        return {t:rows for t,rows in self.rows().items() if t in ("stock_movements","stock_reservations","lot_allocations","stock_lots")}

    # ------------------------------------------------------------ lots (test_lots.py)

    def test_raw_lots_and_lot_movements_are_checked(self):
        # test_lots:202
        other=self.bind("item","other-food")
        stock.track_lots(self.conn,other,"track-other")
        lot=self.raw(self.lot("A1","2026-11-01"))["id"]
        other_lot=self.raw(self.lot("A1",item=other))["id"]                 # the same number for another item is another lot
        self.rejected(CheckViolation,self.check("stock_lots","length(lot_number) > 0"),self.lot(""))
        self.rejected(UniqueViolation,"stock_lots_item_id_lot_number_key",self.lot("A1","2026-11-01"))
        self.rejected(ForeignKeyViolation,"stock_lots_item_id_fkey",self.lot("A1",item=self.item))   # lots only for tracked items
        for bad in ("2026-02-30","2026-13-01","next week"):
            self.rejected(DataError,"",self.lot("bad",bad))
        self.rejected(CheckViolation,"movement lot tracking mismatch",self.move(5,"opening",item=self.food))
        self.rejected(CheckViolation,"movement lot tracking mismatch",self.move(5,"opening",item=self.item,lot=lot))
        self.rejected(ForeignKeyViolation,"stock_movements_item_id_lot_id_fkey",self.move(5,"opening",item=self.food,lot=other_lot))
        self.rejected(ForeignKeyViolation,"stock_movements_item_id_lot_id_fkey",self.move(5,"opening",item=self.food,lot=999999))
        self.rejected(DataError,"",self.move(5,"opening",item=self.food,lot=lot,as_of="2026-13-01"))
        self.opening(5,lot=lot)
        for statement in ("UPDATE logistics.stock_lots SET expiry_date='2027-01-01'","UPDATE logistics.stock_lots SET lot_number='Z'",
                          f"DELETE FROM logistics.stock_lots WHERE id={other_lot}",    # nothing refers to it, so no foreign key holds it
                          "DELETE FROM logistics.stock_lots"):
            with self.assertRaisesRegex(CheckViolation,"stock_lots rows are immutable"):
                self.conn.execute(statement)
        self.opening(1)                                                      # the untracked item now has stock
        self.rejected(CheckViolation,"item already has stock without lots",
                      ("INSERT INTO logistics.stock_lot_tracking(item_id) VALUES(%(i)s)",dict(i=self.item)))
        for statement in ("UPDATE logistics.stock_lot_tracking SET item_id=item_id","DELETE FROM logistics.stock_lot_tracking"):
            with self.assertRaisesRegex(CheckViolation,"stock_lot_tracking rows are immutable"):
                self.conn.execute(statement)
        self.assertEqual(self.lot_levels(),{"A1":(5,0,5)})

    def test_raw_allocations_never_come_from_held_or_expired_lots(self):
        # test_lots:269
        lot=self.raw(self.lot("A","2026-10-25"))["id"]
        self.opening(10,lot=lot)
        expired="cannot allocate held or expired lot"
        with self.assertRaisesRegex(CheckViolation,expired):
            self.reserve_lots([(lot,1)],as_of="2026-10-26")
        self.reserve_lots([(lot,1)],as_of="2026-10-25")                      # on its expiry date is fine
        self.raw(self.hold(lot,"hold"))
        with self.assertRaisesRegex(CheckViolation,expired):
            self.reserve_lots([(lot,1)])
        self.raw(self.hold(lot,"release"))
        self.reserve_lots([(lot,1)])
        self.assertEqual(self.lot_levels(),{"A":(10,2,8)})

    def test_raw_lot_shipments_come_out_of_their_allocation_from_a_usable_lot(self):
        # test_lots:438
        other=self.bind("item","other-food")
        stock.track_lots(self.conn,other,"track-other")
        a=self.raw(self.lot("A","2026-10-25"))["id"]
        b=self.raw(self.lot("B","2026-12-01"))["id"]
        o=self.raw(self.lot("O","2026-12-01",item=other))["id"]
        for lot,item in ((a,self.food),(b,self.food),(o,other)):
            self.opening(10,item=item,lot=lot)
        rid=self.reserve_lots([(a,3),(b,2)])
        self.rejected(CheckViolation,"movement lot tracking mismatch",self.ship(rid,1,item=self.food))
        self.rejected(CheckViolation,"shipment exceeds lot allocation",self.ship(rid,3,lot=b))
        self.rejected(ForeignKeyViolation,"",self.ship(rid,1,lot=o))                     # another item's lot
        c=self.raw(self.lot("C","2026-12-01"))["id"]
        self.opening(10,lot=c)
        self.rejected(ForeignKeyViolation,"stock_movements_reservation_id_lot_id_fkey",self.ship(rid,1,lot=c))   # not allocated to it
        self.rejected(CheckViolation,self.check("stock_movements","as_of IS NOT NULL"),self.ship(rid,1,lot=a,as_of=None))
        self.rejected(CheckViolation,"cannot ship held or expired lot",self.ship(rid,1,lot=a,as_of="2026-10-26"))
        self.raw(self.hold(a,"hold"))
        self.rejected(CheckViolation,"cannot ship held or expired lot",self.ship(rid,1,lot=a,as_of="2026-10-25"))
        self.raw(self.hold(a,"release"))
        self.raw(self.ship(rid,2,lot=a,as_of="2026-10-25"))
        self.raw(self.ship(rid,1,lot=a,as_of="2026-10-25"))
        self.rejected(CheckViolation,"shipment exceeds lot allocation",self.ship(rid,1,lot=a,as_of="2026-10-25"))
        self.raw(self.ship(rid,2,lot=b))
        self.assertEqual(self.shipped_and_status(rid),(5,"fulfilled"))

    def test_raw_lot_on_hand_never_goes_negative(self):
        # test_lots:466. Plenty of other stock and room left in the reservation, so only the lot rule can reject.
        lot=self.raw(self.lot("A","2026-12-01"))["id"]
        plenty=self.raw(self.lot("P","2026-12-01"))["id"]
        self.opening(3,lot=lot)
        self.opening(100,lot=plenty)
        rid=self.reserve_lots([(lot,3),(plenty,2)])
        self.raw(self.ship(rid,2,lot=lot))
        self.rejected(CheckViolation,"lot on hand would go negative",self.ship(rid,2,lot=lot))
        self.raw(self.ship(rid,1,lot=lot))
        self.assertEqual(self.lot_levels()["A"],(0,0,0))
        self.assertEqual(self.shipped_and_status(rid),(3,"active"))

    def test_raw_holds_alternate_and_are_immutable(self):
        # test_lots:506
        lot=self.raw(self.lot("A"))["id"]
        alternate="lot holds must alternate"
        self.rejected(CheckViolation,alternate,self.hold(lot,"release"))
        self.raw(self.hold(lot,"hold"))
        self.rejected(CheckViolation,alternate,self.hold(lot,"hold"))
        self.rejected(CheckViolation,self.check("stock_lot_holds","length(reason) > 0"),self.hold(lot,"release",reason=""))
        self.rejected(CheckViolation,self.check("stock_lot_holds","'hold'::text, 'release'::text"),self.hold(lot,"freeze"))
        self.rejected(ForeignKeyViolation,"stock_lot_holds_request_key_fkey",self.hold(lot,"release",key=""))
        self.rejected(ForeignKeyViolation,"stock_lot_holds_lot_id_fkey",self.hold(999999,"hold"))
        self.raw(self.hold(lot,"release"))
        for statement in ("UPDATE logistics.stock_lot_holds SET reason='changed'","DELETE FROM logistics.stock_lot_holds"):
            with self.assertRaisesRegex(CheckViolation,"stock_lot_holds rows are immutable"):
                self.conn.execute(statement)
        self.assertIs(stock.lots(self.conn,self.food)[0]["on_hold"],False)
        self.assertEqual([r["event"] for r in self.conn.execute("SELECT event FROM logistics.stock_lot_holds ORDER BY id").fetchall()],["hold","release"])

    # ------------------------------------------------------------ reservations and movements (test_stock.py)

    def test_raw_reservation_status_only_moves_forward(self):
        # test_stock:321
        self.opening(100)
        starts="reservation starts active with nothing shipped"
        self.rejected(CheckViolation,starts,self.reservation(2,status="fulfilled",shipped=2))
        self.rejected(CheckViolation,starts,self.reservation(2,status="released"))
        update=lambda assignment,rid:self.conn.execute(f"UPDATE logistics.stock_reservations SET {assignment} WHERE id=%s",(rid,))
        b=self.raw(self.reservation(5))["id"]
        update("status='released'",b)
        with self.assertRaisesRegex(CheckViolation,"reservation is no longer active"):
            update("status='active'",b)
        self.rejected(CheckViolation,"shipment reservation mismatch or inactive",self.ship(b,1))
        a=self.raw(self.reservation(5))["id"]
        with self.assertRaisesRegex(CheckViolation,self.check("stock_reservations","'active'::text, 'fulfilled'::text, 'released'::text")):
            update("status='lost'",a)
        with self.assertRaisesRegex(CheckViolation,self.check("stock_reservations","(status = 'fulfilled'::text) = (quantity_shipped = quantity)")):
            update("status='fulfilled'",a)                                    # fulfilled means fully shipped
        for assignment in ("quantity=50",f"item_id={self.food}","order_ref='x'","request_key='z'","created_at=now()-interval '1 day'"):
            with self.assertRaisesRegex(CheckViolation,"reservation identity and quantity are frozen"):
                update(assignment,a)
        self.raw(self.ship(a,3))
        self.assertEqual(self.shipped_and_status(a),(3,"active"))
        self.raw(self.ship(a,2))
        self.assertEqual(self.shipped_and_status(a),(5,"fulfilled"))           # the last shipment fulfils it
        with self.assertRaisesRegex(CheckViolation,"reservation is no longer active"):
            update("status='active'",a)

    def test_raw_shipments_belong_to_a_reservation_of_the_same_item_and_location(self):
        # test_stock:343. Stock everywhere, so on hand is not what rejects.
        other_item=self.bind("item","table")
        other_location=self.bind("location","dock")
        self.opening(10)
        self.opening(10,item=other_item)
        self.opening(10,location=other_location)
        rid=self.raw(self.reservation(5))["id"]
        link=self.check("stock_movements","(movement_type = 'shipment'::text) = (reservation_id IS NOT NULL)")
        self.rejected(CheckViolation,link,self.move(-1,"shipment"))                         # a shipment needs one
        self.rejected(CheckViolation,link,self.move(5,"opening",reservation=rid))            # an opening has none
        self.rejected(ForeignKeyViolation,"stock_movements_reservation_id_fkey",self.ship(999999,1))
        mismatch="shipment reservation mismatch or inactive"
        self.rejected(CheckViolation,mismatch,self.ship(rid,1,item=other_item))
        self.rejected(CheckViolation,mismatch,self.move(-1,"shipment",reservation=rid,location=other_location))
        self.assertEqual(self.shipped_and_status(rid),(0,"active"))
        self.raw(self.ship(rid,2))
        self.assertEqual(self.shipped_and_status(rid),(2,"active"))

    def test_raw_movement_sign_matches_its_type(self):
        # test_stock:312
        self.opening(100)                                                    # so the on-hand trigger is not what rejects
        rid=self.raw(self.reservation(50))["id"]
        sign=self.check("stock_movements","(quantity < 0)")
        for quantity,kind,reservation in ((0,"opening",None),(-5,"opening",None),(5,"shipment",rid),(0,"shipment",rid),(5,"adjustment",None)):
            self.rejected(CheckViolation,sign,self.move(quantity,kind,reservation=reservation))
        self.opening(5)
        self.assertEqual(stock.on_hand(self.conn,self.item),105)

    def test_raw_keys_refs_and_command_names_cannot_be_blank(self):
        # test_stock:145
        self.opening(5)
        command="INSERT INTO logistics.command_requests(idempotency_key,operation,payload) VALUES(%(k)s,%(op)s,'{}')"
        self.rejected(CheckViolation,self.check("command_requests","length(idempotency_key) > 0"),(command,dict(k="",op="raw")))
        self.rejected(CheckViolation,self.check("command_requests","length(operation) > 0"),(command,dict(k="c",op="")))
        self.rejected(CheckViolation,self.check("stock_movements","length(source_ref) > 0"),self.move(5,"opening",source=""))
        self.rejected(CheckViolation,self.check("stock_reservations","length(order_ref) > 0"),self.reservation(1,order=""))
        for key in ("","never-registered"):
            self.rejected(ForeignKeyViolation,"stock_movements_request_key_fkey",self.move(5,"opening",key=key))
            self.rejected(ForeignKeyViolation,"stock_reservations_request_key_fkey",self.reservation(1,key=key))
        self.assertEqual(stock.on_hand(self.conn,self.item),5)

    # ------------------------------------------------------------ shipments (test_shipments.py)

    def test_raw_shipments_and_lines_are_checked_and_immutable(self):
        # test_shipments:394
        stock.receive(self.conn,self.item,20,"PO","receive")
        rid=stock.reserve(self.conn,self.item,5,"order","reserve")["reservation_id"]
        sid=self.raw(self.shipment("S1"))["id"]
        self.rejected(CheckViolation,self.check("shipments","length(shipment_number) > 0"),self.shipment(""))
        self.rejected(UniqueViolation,"shipments_shipment_number_key",self.shipment("S1"))
        self.rejected(ForeignKeyViolation,"shipments_request_key_fkey",self.shipment("S2",key=""))
        self.rejected(CheckViolation,self.check("shipment_lines","quantity > 0"),self.line(sid,rid,0))
        self.rejected(psycopg.IntegrityError,"",self.line(sid,999999,1))                  # no such reservation
        self.rejected(ForeignKeyViolation,"shipment_lines_shipment_id_fkey",self.line(999999,rid,1))   # no such shipment
        line=self.raw(self.line(sid,rid,2))["id"]
        self.rejected(UniqueViolation,"shipment_lines_shipment_id_reservation_id_key",self.line(sid,rid,1))
        other=self.raw(self.shipment("S5"))["id"]
        for statement,table in ((f"DELETE FROM logistics.shipments WHERE id={other}","shipments"),     # no lines hold it
                                (f"UPDATE logistics.shipments SET shipment_number='S9' WHERE id={sid}","shipments"),
                                ("DELETE FROM logistics.shipments","shipments"),
                                (f"DELETE FROM logistics.shipment_lines WHERE id={line}","shipment_lines"),
                                ("UPDATE logistics.shipment_lines SET quantity=5","shipment_lines")):
            with self.assertRaisesRegex(CheckViolation,f"{table} rows are immutable"):
                self.conn.execute(statement)

    def test_raw_a_dispatch_ships_every_line_in_full_once_and_is_immutable(self):
        # test_shipments:418
        stock.receive(self.conn,self.item,40,"PO","receive")
        # One customer order: the port also requires a shipment to belong to one order.
        r1,r2,r3=(stock.reserve(self.conn,self.item,q,"order",f"reserve-{n}")["reservation_id"] for n,q in enumerate((10,6,10)))
        sid=self.raw(self.shipment("S1"))["id"]
        l1=self.raw(self.line(sid,r1,3))["id"]
        l2=self.raw(self.line(sid,r2,2))["id"]
        empty=self.raw(self.shipment("S0"))["id"]
        def moves(*parts):
            return [self.ship(rid,quantity,shipment=sid,line=line) for line,rid,quantity in parts]
        full=moves((l1,r1,3),(l2,r2,2))
        every_line="dispatch must ship all lines in full"
        self.rejected(CheckViolation,every_line,self.dispatch(empty))                          # no lines
        self.rejected(CheckViolation,every_line,self.dispatch(sid))                            # nothing moved
        self.rejected(CheckViolation,every_line,*moves((l1,r1,3)),self.dispatch(sid))          # one line left out
        self.rejected(CheckViolation,every_line,*moves((l1,r1,2),(l2,r2,2)),self.dispatch(sid))   # one line short
        self.rejected(ForeignKeyViolation,"stock_movements_shipment_id_fkey",*moves((l1,r1,3)))   # the dispatch never comes
        for columns,error,message in ((dict(carrier=""),CheckViolation,self.check("shipment_dispatches","length(carrier) > 0")),
                                      (dict(label=None),CheckViolation,self.check("shipment_dispatches","label_ref IS NOT NULL) OR")),
                                      (dict(label=""),CheckViolation,self.check("shipment_dispatches","length(label_ref) > 0")),
                                      (dict(tracking=""),CheckViolation,self.check("shipment_dispatches","length(tracking_ref) > 0")),
                                      (dict(as_of=None),NotNullViolation,"as_of"),
                                      (dict(as_of="2026-10-32"),DataError,""),
                                      (dict(key=""),ForeignKeyViolation,"shipment_dispatches_request_key_fkey")):
            self.rejected(error,message,*full,self.dispatch(sid,**columns))
        pair=self.check("stock_movements","(shipment_id IS NULL) = (shipment_line_id IS NULL)")
        self.rejected(CheckViolation,pair,*full,self.ship(r3,1,shipment=sid),self.dispatch(sid))      # tied to the shipment, not a line
        phantom=self.bind("item","phantom")
        self.rejected(CheckViolation,self.check("stock_movements","(shipment_line_id IS NULL) OR"),
                      self.move(3,"opening",item=phantom,shipment=sid,line=l1))                        # stock coming in on a line
        self.rejected(ForeignKeyViolation,"stock_movements_shipment_id_shipment_line_id_reservation_i_fkey",
                      *moves((l1,r2,3),(l2,r2,2)),self.dispatch(sid))                                  # l1 is r1's line
        self.raw(*full,self.dispatch(sid,tracking="TRK"))
        self.assertEqual([self.shipped_and_status(r)[0] for r in (r1,r2,r3)],[3,2,0])
        self.assertEqual(stock.shipment(self.conn,sid)["status"],"dispatched")
        self.rejected(UniqueViolation,"shipment_dispatches_pkey",self.dispatch(sid))
        self.rejected(CheckViolation,"shipment already dispatched",*moves((l1,r1,1)))
        self.rejected(CheckViolation,pair,self.ship(r1,1,line=l1))                                     # a line without its shipment
        self.rejected(CheckViolation,"cannot add lines after dispatch",self.line(sid,r3,1))
        for statement in ("UPDATE logistics.shipment_dispatches SET carrier='Other'","DELETE FROM logistics.shipment_dispatches"):
            with self.assertRaisesRegex(CheckViolation,"shipment_dispatches rows are immutable"):
                self.conn.execute(statement)

    def test_raw_tracking_events_are_checked_and_immutable(self):
        # test_shipments:465
        stock.receive(self.conn,self.item,10,"PO","receive")
        rid=stock.reserve(self.conn,self.item,5,"order","reserve")["reservation_id"]
        draft=stock.create_shipment(self.conn,"S0","s0")["shipment_id"]
        sid=stock.create_shipment(self.conn,"S1","s1")["shipment_id"]
        stock.add_shipment_line(self.conn,sid,rid,5,"line")
        stock.dispatch(self.conn,sid,"Carrier","dispatch",TODAY,tracking_ref="T1")
        before=self.stock_rows()
        self.raw(self.event(sid,"delivered"))
        self.rejected(CheckViolation,self.check("shipment_events","'in_transit'::text"),self.event(sid,"lost"))
        for at in ("2026-10-23T25:00:00Z","2026-02-30T12:00:00Z","noonish"):
            self.rejected(DataError,"",self.event(sid,"in_transit",occurred_at=at))
        self.rejected(ForeignKeyViolation,"shipment_events_request_key_fkey",self.event(sid,"in_transit",key=""))
        self.rejected(ForeignKeyViolation,"shipment_events_shipment_id_fkey",self.event(999999,"in_transit"))
        self.rejected(ForeignKeyViolation,"shipment_events_shipment_id_fkey",self.event(draft,"in_transit"))   # not dispatched
        for statement in ("UPDATE logistics.shipment_events SET event='in_transit'","DELETE FROM logistics.shipment_events"):
            with self.assertRaisesRegex(CheckViolation,"shipment_events rows are immutable"):
                self.conn.execute(statement)
        self.assertEqual(self.stock_rows(),before)
        self.assertEqual(stock.shipment(self.conn,sid)["status"],"delivered")

    @unittest.expectedFailure
    def test_raw_tracking_event_time_needs_a_timezone(self):
        """FINDING (test_shipments:474): the original's CHECK accepted only explicit UTC event times. Here only
        record_tracking_event() requires an offset; a raw insert without one is accepted and read in the
        session's TimeZone, so the stored instant depends on the writer's session."""
        stock.receive(self.conn,self.item,1,"PO","receive")
        rid=stock.reserve(self.conn,self.item,1,"order","reserve")["reservation_id"]
        sid=stock.create_shipment(self.conn,"S1","s1")["shipment_id"]
        stock.add_shipment_line(self.conn,sid,rid,1,"line")
        stock.dispatch(self.conn,sid,"Carrier","dispatch",TODAY,tracking_ref="T1")
        for at in ("2026-10-23 12:00:00","2026-10-23T12:00:00"):
            self.rejected(psycopg.IntegrityError,"",self.event(sid,"in_transit",occurred_at=at))


if __name__ == "__main__":
    unittest.main()
