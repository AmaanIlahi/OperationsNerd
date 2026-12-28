"""Concurrent stock commands, ported from the original engine's races (68554a1).

Every race releases its requests together with a barrier, slows a step inside
the command's transaction so they really overlap, and runs for several rounds.
"""
import unittest

from .. import stock
from ..errors import Conflict
from .common import ROUNDS, PostgresCase, slowed

TODAY = "2026-10-23"


class StockRaceTests(PostgresCase):
    def setUp(self):
        super().setUp()
        self.location = self.bind("location","warehouse",{"name":"Warehouse"})

    def lot_levels(self, item):
        return {lot["lot_number"]:(lot["on_hand"],lot["allocated"],lot["free"]) for lot in stock.lots(self.conn,item)}

    def test_two_concurrent_reserves_cannot_over_allocate_one_lot(self):
        # test_lots:281. The expired lot gives the item stock to spare, so only the lot can run short.
        with slowed(stock,"_usable_lots"):
            for n in range(ROUNDS):
                item=self.bind("item",f"food-{n}")
                stock.track_lots(self.conn,item,f"track-{n}")
                stock.receive(self.conn,item,5,"PO",f"receive-{n}",lot_number="L",expiry_date="2026-12-01")
                stock.receive(self.conn,item,10,"PO",f"receive-old-{n}",lot_number="OLD",expiry_date="2026-10-01")
                outcomes=self.race(lambda conn,racer:stock.reserve(conn,item,3,f"order-{n}-{racer}",f"reserve-{n}-{racer}",as_of=TODAY))
                self.assertEqual([o for o in outcomes if isinstance(o,Exception)],[],n)   # a shortage, never an error
                self.assertEqual(sorted((r["reserved"],r["shortage"]) for r in outcomes),[(2,1),(3,0)],(n,outcomes))
                self.assertEqual(self.lot_levels(item),{"L":(5,5,0),"OLD":(10,0,10)},n)
        mismatched=self.conn.execute("""SELECT r.id FROM logistics.stock_reservations r
            WHERE r.quantity<>(SELECT COALESCE(sum(a.quantity),0) FROM logistics.lot_allocations a WHERE a.reservation_id=r.id)""").fetchall()
        self.assertEqual(mismatched,[])

    def test_two_concurrent_dispatches_of_one_shipment_move_stock_once(self):
        # test_shipments:243. Each reservation has room for a second 3, so only the dispatch rule can stop it.
        item=self.bind("item","chair")
        stock.receive(self.conn,item,100,"PO","receive")
        with slowed(stock,"_ship"):
            for n in range(1,ROUNDS+1):
                r=stock.reserve(self.conn,item,6,f"order-{n}",f"reserve-{n}")
                sid=stock.create_shipment(self.conn,f"S-{n}",f"shipment-{n}")["shipment_id"]
                stock.add_shipment_line(self.conn,sid,r["reservation_id"],3,f"line-{n}")
                outcomes=self.race(lambda conn,racer:stock.dispatch(conn,sid,"Carrier",f"dispatch-{n}-{racer}",TODAY,tracking_ref=f"T-{n}"))
                won=[o for o in outcomes if isinstance(o,dict)]
                lost=[o for o in outcomes if not isinstance(o,dict)]
                self.assertEqual((len(won),len(lost)),(1,1),(n,outcomes))
                self.assertIsInstance(lost[0],Conflict)
                self.assertIn("already dispatched",str(lost[0]))
                self.assertEqual(stock.stock_summary(self.conn,item),
                                 {"item_id":item,"location_id":None,"on_hand":100-3*n,"reserved":3*n,"available":100-6*n})
                self.assertEqual(self.conn.execute("SELECT count(*) n FROM logistics.stock_movements WHERE shipment_id=%s",(sid,)).fetchone()["n"],1)

    def test_two_connections_racing_for_the_last_3_chairs_leave_exactly_one_winner(self):
        # walkthrough:132. 10 chairs, 7 reserved: two orders race for the last 3.
        with slowed(stock,"available"):
            for n in range(ROUNDS):
                chair=self.bind("item",f"chair-{n}")
                stock.receive(self.conn,chair,10,"PO",f"receive-{n}")
                stock.reserve(self.conn,chair,7,f"order-{n}-0",f"reserve-{n}-0")
                outcomes=self.race(lambda conn,racer:stock.reserve(conn,chair,3,f"order-{n}-{racer+1}",f"reserve-{n}-{racer+1}"))
                self.assertEqual([o for o in outcomes if isinstance(o,Exception)],[],n)   # a shortage, never an error
                self.assertEqual(sorted((r["reserved"],r["shortage"],r["reservation_id"] is None) for r in outcomes),
                                 [(0,3,True),(3,0,False)],(n,outcomes))   # one gets all 3, the other none
                self.assertEqual((stock.on_hand(self.conn,chair),stock.reserved(self.conn,chair),stock.available(self.conn,chair)),(10,10,0))
                self.assertEqual(self.conn.execute("SELECT count(*) n FROM logistics.stock_movements WHERE item_id=%s AND movement_type='shipment'",(chair,)).fetchone()["n"],0)


if __name__ == "__main__":
    unittest.main()
