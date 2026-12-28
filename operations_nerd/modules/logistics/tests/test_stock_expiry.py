"""Earliest-expiry-first allocation, pinned with lots received out of expiry order.

Lots arrive in an order that differs from their expiry order, so neither the
receiving order nor lot ids can stand in for expiry. Lots without an expiry date
go after every dated lot, in the order they were received. Ported from the
original engine's test_lots.py (68554a1) and extended to ship and dispatch.
"""
import unittest

from .. import stock
from .common import PostgresCase

TODAY = "2026-10-23"


class ExpiryOrderTests(PostgresCase):
    def setUp(self):
        super().setUp()
        self.item = self.bind("item","food",{"name":"Food"})
        self.location = self.bind("location","warehouse",{"name":"Warehouse"})
        stock.track_lots(self.conn,self.item,"track")

    def receive(self, lot, quantity, expiry=None):
        return stock.receive(self.conn,self.item,quantity,"PO",self.key("receive"),lot_number=lot,expiry_date=expiry)["lot_id"]

    def picked(self, result):
        """(lot_number, quantity) per allocation of a reserve, or per lot of a ship, in order."""
        names = {lot["lot_id"]:lot["lot_number"] for lot in stock.lots(self.conn,self.item)}
        return [(names[a["lot_id"]],a["quantity"]) for a in result.get("allocations",result.get("lots"))]

    def shipped(self, **where):
        """(lot_number, quantity) of shipment movements in ledger order."""
        column, value = next(iter(where.items()))
        return [(r["lot_number"],r["quantity"]) for r in self.conn.execute(f"""SELECT l.lot_number,-m.quantity AS quantity
            FROM logistics.stock_movements m JOIN logistics.stock_lots l ON l.id=m.lot_id
            WHERE m.{column}=%s ORDER BY m.id""",(value,)).fetchall()]

    def test_reserve_takes_earliest_expiry_first_when_lots_arrive_out_of_order(self):
        self.receive("NONE-1",2)                     # no expiry, received first: still goes last
        self.receive("LATE",5,"2026-12-01")
        self.receive("SOON",2,"2026-10-30")
        self.receive("NONE-2",3)
        self.receive("TIE",1,"2026-10-30")           # same expiry as SOON, received later: goes after it
        self.receive("MID",4,"2026-11-10")
        first=stock.reserve(self.conn,self.item,9,"order-1","reserve-1",as_of=TODAY)
        self.assertEqual(self.picked(first),[("SOON",2),("TIE",1),("MID",4),("LATE",2)])
        second=stock.reserve(self.conn,self.item,6,"order-2","reserve-2",as_of=TODAY)
        self.assertEqual(self.picked(second),[("LATE",3),("NONE-1",2),("NONE-2",1)])
        third=stock.reserve(self.conn,self.item,5,"order-3","reserve-3",as_of=TODAY)
        self.assertEqual(self.picked(third),[("NONE-2",2)])
        self.assertEqual((third["reserved"],third["shortage"]),(2,3))
        stored=self.conn.execute("SELECT lot_id,quantity,as_of FROM logistics.lot_allocations WHERE reservation_id=%s ORDER BY id",(first["reservation_id"],)).fetchall()
        self.assertEqual([(r["lot_id"],r["quantity"],r["as_of"].isoformat()) for r in stored],
                         [(a["lot_id"],a["quantity"],TODAY) for a in first["allocations"]])

    def test_ship_takes_earliest_expiry_first_within_a_reservation(self):
        self.receive("NONE-A",2)
        self.receive("LATE",2,"2026-12-01")
        self.receive("SOON",2,"2026-11-01")
        self.receive("NONE-B",2)
        # Reserving everything gives the reservation every lot, whatever order reserve uses.
        r=stock.reserve(self.conn,self.item,8,"order","reserve",as_of=TODAY)
        self.assertEqual(r["shortage"],0)
        first=stock.ship(self.conn,r["reservation_id"],3,"ship-1",as_of=TODAY)
        self.assertEqual(self.picked(first),[("SOON",2),("LATE",1)])
        second=stock.ship(self.conn,r["reservation_id"],3,"ship-2",as_of=TODAY)
        self.assertEqual(self.picked(second),[("LATE",1),("NONE-A",2)])
        last=stock.ship(self.conn,r["reservation_id"],2,"ship-3",as_of=TODAY)
        self.assertEqual(self.picked(last),[("NONE-B",2)])
        self.assertEqual(last["status"],"fulfilled")
        self.assertEqual(self.shipped(reservation_id=r["reservation_id"]),
                         [("SOON",2),("LATE",1),("LATE",1),("NONE-A",2),("NONE-B",2)])

    def test_dispatch_takes_earliest_expiry_first_within_a_reservation(self):
        self.receive("NONE",3)
        self.receive("LATE",3,"2026-12-01")
        self.receive("SOON",3,"2026-11-01")
        r=stock.reserve(self.conn,self.item,9,"order","reserve",as_of=TODAY)
        one=stock.create_shipment(self.conn,"S1","s1")["shipment_id"]
        stock.add_shipment_line(self.conn,one,r["reservation_id"],4,"line-1")
        stock.dispatch(self.conn,one,"Carrier","dispatch-1",TODAY,tracking_ref="T1")
        self.assertEqual(self.shipped(shipment_id=one),[("SOON",3),("LATE",1)])
        two=stock.create_shipment(self.conn,"S2","s2")["shipment_id"]
        stock.add_shipment_line(self.conn,two,r["reservation_id"],5,"line-2")
        stock.dispatch(self.conn,two,"Carrier","dispatch-2",TODAY,tracking_ref="T2")
        self.assertEqual(self.shipped(shipment_id=two),[("LATE",2),("NONE",3)])
        line=stock.shipment(self.conn,two)["lines"][0]
        self.assertEqual([(m["lot_number"],m["quantity"]) for m in line["movements"]],[("LATE",2),("NONE",3)])

    def test_lots_without_expiry_go_last_in_the_order_received(self):
        self.receive("UNDATED-1",2)
        self.receive("UNDATED-2",2)
        self.receive("DATED",2,"2027-01-01")
        self.receive("UNDATED-3",2)
        r=stock.reserve(self.conn,self.item,7,"order","reserve",as_of=TODAY)
        self.assertEqual(self.picked(r),[("DATED",2),("UNDATED-1",2),("UNDATED-2",2),("UNDATED-3",1)])
        sent=stock.ship(self.conn,r["reservation_id"],5,"ship",as_of=TODAY)
        self.assertEqual(self.picked(sent),[("DATED",2),("UNDATED-1",2),("UNDATED-2",1)])


if __name__ == "__main__":
    unittest.main()
