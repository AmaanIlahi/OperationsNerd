"""Command replay, input validation and lot rules at dispatch, ported from the
original engine's tests (68554a1) to the PostgreSQL API."""
from datetime import datetime
import unittest

from psycopg.pq import TransactionStatus

from .. import stock
from ..errors import InsufficientStock, ValidationError
from .common import PostgresCase

TODAY = "2026-10-23"


class StockCommandTests(PostgresCase):
    def setUp(self):
        super().setUp()
        self.item = self.bind("item","chair",{"name":"Chair"})
        self.food = self.bind("item","food",{"name":"Food"})
        self.location = self.bind("location","warehouse",{"name":"Warehouse"})

    def assertRejectedWithoutWriting(self, calls):
        """Each call raises ValidationError; together they write nothing and leave the connection idle."""
        before=self.rows()
        for label,call in calls:
            with self.subTest(label):
                with self.assertRaises(ValidationError):
                    call()
                self.assertEqual(self.conn.info.transaction_status,TransactionStatus.IDLE)
        self.assertEqual(self.rows(),before)

    def test_replays_of_every_command_return_the_original_result_without_writing(self):
        # test_stock:85, extended to every stock command but receive_delivery
        # (whose replay test_stock.test_delivery_multiple_customers_explicit_allocation_links_and_retry pins).
        log=[]
        def run(command,*args,**kwargs):
            result=command(self.conn,*args,**kwargs)
            log.append((command,args,kwargs,result))
            return result
        run(stock.track_lots,self.food,"track")
        run(stock.open_stock,self.item,4,"count","open")
        lot=run(stock.open_stock,self.food,2,"count","open-food",lot_number="A",expiry_date="2026-12-01")["lot_id"]
        run(stock.receive,self.item,5,"PO","receive")
        res=run(stock.reserve,self.item,12,"order-1","reserve")
        self.assertEqual((res["reserved"],res["shortage"]),(9,3))
        run(stock.receive,self.item,20,"PO","receive-2")                      # stock changes after the reserve
        rr=run(stock.receive_and_reserve,self.item,3,"PO-2","order-2","receive-reserve")
        run(stock.ship,res["reservation_id"],2,"ship")
        run(stock.release,res["reservation_id"],"release")
        run(stock.hold_lot,lot,"qa","hold")
        run(stock.release_hold,lot,"cleared","unhold")
        food=run(stock.reserve,self.food,2,"order-3","reserve-food",as_of=TODAY)
        run(stock.ship,food["reservation_id"],1,"ship-food",as_of=TODAY)
        sid=run(stock.create_shipment,"S1","shipment",order_ref="order-2")["shipment_id"]
        run(stock.add_shipment_line,sid,rr["reservation_id"],3,"line")
        run(stock.dispatch,sid,"Carrier","dispatch",TODAY,tracking_ref="T1")
        run(stock.record_tracking_event,sid,"in_transit","2026-10-23T12:00:00Z","event")
        stock.record_tracking_event(self.conn,sid,"delivered","2026-10-24T12:00:00Z","event-2")   # the shipment moves on
        operations={r["operation"] for r in self.conn.execute("SELECT operation FROM logistics.command_requests").fetchall()}
        self.assertEqual(operations-{"bind_reference"},{"stock."+name for name in (
            "track_lots","open_stock","receive","reserve","receive_and_reserve","ship","release","hold_lot",
            "release_hold","create_shipment","add_shipment_line","dispatch","record_tracking_event")})
        before=self.rows()
        for command,args,kwargs,result in log:
            with self.subTest(command.__name__,args=args):
                self.assertEqual(command(self.conn,*args,**kwargs),result)
        self.assertEqual(self.rows(),before)
        self.assertEqual(stock.reserve(self.conn,self.item,12,"order-1","reserve")["shortage"],3)   # the original shortage, not a fresh reserve
        self.assertEqual(stock.record_tracking_event(self.conn,sid,"in_transit","2026-10-23T12:00:00Z","event")["status"],"in_transit")
        self.assertEqual(stock.stock_summary(self.conn,self.item),{"item_id":self.item,"location_id":None,"on_hand":27,"reserved":0,"available":27})

    def test_bad_input_is_rejected_before_anything_is_written(self):
        # test_stock:378
        stock.receive(self.conn,self.item,5,"PO","receive")
        rid=stock.reserve(self.conn,self.item,2,"order","reserve")["reservation_id"]
        calls=[]
        for q in (0,-1,1.5,True,"3",None):
            calls+=[(f"receive quantity {q!r}",lambda q=q:stock.receive(self.conn,self.item,q,"PO","k")),
                    (f"reserve quantity {q!r}",lambda q=q:stock.reserve(self.conn,self.item,q,"order","k")),
                    (f"ship quantity {q!r}",lambda q=q:stock.ship(self.conn,rid,q,"k"))]
        for key in ("","  ",None,7,"x"*257):
            calls.append((f"key {key!r}",lambda key=key:stock.receive(self.conn,self.item,1,"PO",key)))
        calls+=[("blank source_ref",lambda:stock.receive(self.conn,self.item,1,"","k")),
                ("blank order_ref",lambda:stock.reserve(self.conn,self.item,1,"","k")),
                ("item_id 0",lambda:stock.receive(self.conn,0,1,"PO","k")),
                ("reservation_id 0",lambda:stock.ship(self.conn,0,1,"k")),
                ("release reservation_id '1'",lambda:stock.release(self.conn,"1","k"))]
        self.assertRejectedWithoutWriting(calls)
        stock.receive(self.conn,self.item,1,"PO","k")                        # the connection is still usable
        self.assertEqual(stock.on_hand(self.conn,self.item),6)

    def test_bad_lot_input_is_rejected_before_anything_is_written(self):
        # test_lots:577. A date object is valid input in the port; a datetime is not.
        stock.track_lots(self.conn,self.food,"track")
        lot=stock.receive(self.conn,self.food,5,"PO","receive",lot_number="A",expiry_date="2026-11-01")["lot_id"]
        rid=stock.reserve(self.conn,self.food,2,"order","reserve",as_of=TODAY)["reservation_id"]
        calls=[]
        for d in ("2026-02-30","2026/10/23","20261023","2026-10-23T00:00","",20261023,datetime(2026,10,23)):
            calls+=[(f"expiry_date {d!r}",lambda d=d:stock.receive(self.conn,self.food,1,"PO","k",lot_number="A",expiry_date=d)),
                    (f"reserve as_of {d!r}",lambda d=d:stock.reserve(self.conn,self.food,1,"order-2","k",as_of=d)),
                    (f"ship as_of {d!r}",lambda d=d:stock.ship(self.conn,rid,1,"k",as_of=d)),
                    (f"lots as_of {d!r}",lambda d=d:stock.lots(self.conn,self.food,as_of=d))]
        for number in ("","  ",5):
            calls.append((f"lot_number {number!r}",lambda number=number:stock.receive(self.conn,self.food,1,"PO","k",lot_number=number)))
        calls+=[("expiry without a lot",lambda:stock.receive(self.conn,self.item,1,"PO","k",expiry_date="2026-11-01")),
                ("lot on an untracked item",lambda:stock.receive(self.conn,self.item,1,"PO","k",lot_number="A")),
                ("tracked receive without a lot",lambda:stock.receive(self.conn,self.food,1,"PO","k")),
                ("reserve without as_of",lambda:stock.reserve(self.conn,self.food,1,"order-2","k")),
                ("ship without as_of",lambda:stock.ship(self.conn,rid,1,"k"))]
        for reason in (""," ",None):
            calls.append((f"hold reason {reason!r}",lambda reason=reason:stock.hold_lot(self.conn,lot,reason,"k")))
        calls+=[("hold lot_id 0",lambda:stock.hold_lot(self.conn,0,"qa","k")),
                ("track item_id -1",lambda:stock.track_lots(self.conn,-1,"k"))]
        self.assertRejectedWithoutWriting(calls)
        stock.receive(self.conn,self.food,1,"PO","k",lot_number="A",expiry_date="2026-11-01")   # still usable

    def test_bad_shipment_input_is_rejected_before_anything_is_written(self):
        # test_shipments:512
        stock.receive(self.conn,self.item,20,"PO","receive")
        rid=stock.reserve(self.conn,self.item,5,"order","reserve")["reservation_id"]
        sid=stock.create_shipment(self.conn,"S1","shipment")["shipment_id"]
        stock.add_shipment_line(self.conn,sid,rid,2,"line")
        sent=self.dispatched(rid)
        calls=[]
        for number in ("","  ",None,7):
            calls.append((f"shipment_number {number!r}",lambda number=number:stock.create_shipment(self.conn,number,"k")))
        for q in (0,-1,1.5,"2",True):
            calls+=[(f"line quantity {q!r}",lambda q=q:stock.add_shipment_line(self.conn,sid,rid,q,"k")),
                    (f"open_stock quantity {q!r}",lambda q=q:stock.open_stock(self.conn,self.item,q,"count","k")),
                    (f"reserve_quantity {q!r}",lambda q=q:stock.receive_and_reserve(self.conn,self.item,5,"PO","order","k",reserve_quantity=q))]
        calls+=[("shipment_id 0",lambda:stock.add_shipment_line(self.conn,0,rid,1,"k")),
                ("reserve_quantity above receipt",lambda:stock.receive_and_reserve(self.conn,self.item,2,"PO","order","k",reserve_quantity=3)),
                ("blank order_ref",lambda:stock.receive_and_reserve(self.conn,self.item,5,"PO","","k")),
                ("blank source_ref",lambda:stock.open_stock(self.conn,self.item,1,"","k")),
                ("carrier None",lambda:stock.dispatch(self.conn,sid,None,"k",TODAY,label_ref="L")),
                ("no label or tracking",lambda:stock.dispatch(self.conn,sid,"Carrier","k",TODAY)),
                ("blank label_ref",lambda:stock.dispatch(self.conn,sid,"Carrier","k",TODAY,label_ref="")),
                ("blank tracking_ref",lambda:stock.dispatch(self.conn,sid,"Carrier","k",TODAY,label_ref="L",tracking_ref=" ")),
                ("dispatch as_of",lambda:stock.dispatch(self.conn,sid,"Carrier","k","23/10/2026",label_ref="L")),
                ("event name",lambda:stock.record_tracking_event(self.conn,sent,"lost","2026-10-23T12:00:00Z","k")),
                ("event shipment_id 0",lambda:stock.record_tracking_event(self.conn,0,"in_transit","2026-10-23T12:00:00Z","k"))]
        for at in ("2026-10-23T12:00:00","2026-10-23 25:00:00Z","",None,20261023):
            calls.append((f"event time {at!r}",lambda at=at:stock.record_tracking_event(self.conn,sent,"in_transit",at,"k")))
        self.assertRejectedWithoutWriting(calls)
        stock.create_shipment(self.conn,"S2","k")                            # the connection is still usable

    def dispatched(self, rid, quantity=1):
        """A dispatched shipment carrying quantity of the reservation."""
        sid=stock.create_shipment(self.conn,"SENT",self.key("shipment"))["shipment_id"]
        stock.add_shipment_line(self.conn,sid,rid,quantity,self.key("line"))
        stock.dispatch(self.conn,sid,"Carrier",self.key("dispatch"),TODAY,tracking_ref="T-SENT")
        return sid

    @unittest.expectedFailure
    def test_recall_rejects_a_lot_id_that_is_not_a_positive_integer(self):
        """FINDING (test_lots:599): recall() does not check lot_id. "1" is cast by PostgreSQL and returns
        lot 1, True raises psycopg's UndefinedFunction, 0 raises NotFound. The original rejected all three."""
        stock.track_lots(self.conn,self.food,"track")
        stock.receive(self.conn,self.food,1,"PO","receive",lot_number="A")
        for lot_id in ("1",True,0):
            with self.assertRaises(ValidationError,msg=repr(lot_id)):
                stock.recall(self.conn,lot_id)

    @unittest.expectedFailure
    def test_tracking_event_detail_cannot_be_blank(self):
        """FINDING (test_shipments:528): record_tracking_event() stores a blank detail. The original
        rejected it (detail is optional, but when given it must be nonempty text)."""
        stock.receive(self.conn,self.item,1,"PO","receive")
        sid=self.dispatched(stock.reserve(self.conn,self.item,1,"order","reserve")["reservation_id"])
        for detail in (""," "):
            with self.assertRaises(ValidationError,msg=repr(detail)):
                stock.record_tracking_event(self.conn,sid,"in_transit","2026-10-23T12:00:00Z",self.key("event"),detail=detail)
        self.assertEqual(stock.shipment(self.conn,sid)["events"],[])

    def test_dispatch_follows_the_lot_rules(self):
        # test_shipments:339. Lots arrive out of expiry order.
        stock.track_lots(self.conn,self.food,"track")
        b=stock.receive(self.conn,self.food,6,"PO","receive-b",lot_number="B",expiry_date="2026-11-10")["lot_id"]
        a=stock.receive(self.conn,self.food,3,"PO","receive-a",lot_number="A",expiry_date="2026-10-25")["lot_id"]
        rid=stock.reserve(self.conn,self.food,9,"order","reserve",as_of=TODAY)["reservation_id"]
        names={a:"A",b:"B"}
        shipped=lambda sid:[(names[m["lot_id"]],m["quantity"]) for m in stock.shipment(self.conn,sid)["lines"][0]["movements"]]
        stock.hold_lot(self.conn,a,"damaged pallet","hold")
        first=stock.create_shipment(self.conn,"S1","s1")["shipment_id"]
        stock.add_shipment_line(self.conn,first,rid,4,"line-1")
        stock.dispatch(self.conn,first,"Carrier","d1",TODAY,tracking_ref="T1")
        self.assertEqual(shipped(first),[("B",4)])                           # around the held lot
        second=stock.create_shipment(self.conn,"S2","s2")["shipment_id"]
        stock.add_shipment_line(self.conn,second,rid,5,"line-2")
        before=self.rows()
        with self.assertRaises(InsufficientStock):
            stock.dispatch(self.conn,second,"Carrier","d2",TODAY,tracking_ref="T2")   # 3 of the 5 are on the held lot
        self.assertEqual(self.rows(),before)
        self.assertEqual(stock.shipment(self.conn,second)["status"],"draft")
        stock.release_hold(self.conn,a,"cleared","unhold")
        with self.assertRaises(InsufficientStock):
            stock.dispatch(self.conn,second,"Carrier","d2",TODAY.replace("23","26"),tracking_ref="T2")   # A expired on the 25th
        out=stock.dispatch(self.conn,second,"Carrier","d2","2026-10-25",tracking_ref="T2")    # on its expiry date is fine
        self.assertEqual(out["status"],"dispatched")
        self.assertEqual(shipped(second),[("A",3),("B",2)])
        self.assertEqual([(r["order_ref"],r["shipped"]) for r in stock.recall(self.conn,a)["reservations"]],[("order",3)])
        self.assertEqual(self.conn.execute("SELECT status FROM logistics.stock_reservations WHERE id=%s",(rid,)).fetchone()["status"],"fulfilled")


if __name__ == "__main__":
    unittest.main()
