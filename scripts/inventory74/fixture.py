"""Synthetic inventory for a fresh LocalAnalytics test business. No Olist input."""
from datetime import datetime, timedelta, timezone


def seed(test):
    """Call once after LocalAnalytics.setUp. Return IDs for independent test reads."""
    from modules.logistics import db, stock

    # Resolves only a database created by this test registry.
    url = test.fixture.business_url(test.bid)
    test.record('Location', {'Name': 'South Depot', 'Address': '11 Second Street'})
    test.enable()
    submitted = test.response(test.owner.post(
        f"{test.base}/logistics/orders/{test.order['id']}/submit",
        json={'idempotency_key': 'inventory-submit'}))
    demand, = submitted['demands']
    workspace = test.workspace()
    item = test.reference(workspace, 'item', 'Toy Robot')['id']
    supplier = test.reference(workspace, 'supplier', 'Toy Supplier')['id']
    central = test.reference(workspace, 'location', 'Toy Warehouse')['id']
    south = test.reference(workspace, 'location', 'South Depot')['id']
    today = test.today.isoformat()
    future = (test.today + timedelta(days=30)).isoformat()
    test.command('track_lots', {'item_id': item})

    # Approve the shortage before opening any other usable stock.
    quote = test.command('create_quote', dict(
        supplier_id=supplier, item_id=item, quantity_priced=10, capacity_quantity=10,
        price_minor=1000, pricing_kind='unit', currency='USD', quote_ref='TOY-QUOTE',
        expires_at=(datetime.now(timezone.utc) + timedelta(days=7)).isoformat(), expected_date=today))
    po = test.command('create_purchase_order', dict(supplier_id=supplier, currency='USD'))
    line = test.command('add_purchase_line', dict(
        purchase_order_id=po['id'], quote_version_id=quote['id'], quantity=10))
    allocation = test.command('allocate_purchase_line', dict(
        po_line_id=line['id'], demand_line_id=demand['id'], quantity=10, cost_share_minor=10000))
    test.command('approve_purchase_order', {'purchase_order_id': po['id']})

    def opening(location, label, quantity, expiry):
        result = test.command('open_stock', dict(
            item_id=item, location_id=location, quantity=quantity, source_ref='Opening ' + label,
            lot_number=label, expiry_date=expiry))
        return result['lot_id']

    expired = opening(central, 'EXPIRED', 3, test.yesterday)
    held = opening(central, 'HELD', 4, future)
    opening(central, 'TODAY', 5, today)
    free = opening(central, 'FREE', 6, future)
    opening(south, 'SOUTH', 6, None)

    receipt = test.command('receive_delivery', dict(
        delivery_ref='TOY-DELIVERY', received_on=today,
        lines=[dict(po_line_id=line['id'], item_id=item, location_id=central,
                    quantity=7, lot_number='PO-LOT', expiry_date=future,
                    allocations=[dict(purchase_allocation_id=allocation['id'],
                                      demand_line_id=demand['id'], quantity=7)])]))
    reservation = receipt['lines'][0]['reservations'][0]['reservation_id']
    for number, quantity, event in [('TOY-A', 2, 'delivered'), ('TOY-B', 1, 'in_transit')]:
        shipment = test.command('create_shipment', dict(
            shipment_number=number, order_ref=demand['order_ref']))['shipment_id']
        test.command('add_shipment_line', dict(
            shipment_id=shipment, reservation_id=reservation, quantity=quantity))
        test.command('dispatch', dict(
            shipment_id=shipment, carrier='Fixture Carrier', tracking_ref=number, as_of=today))
        test.command('record_tracking_event', dict(
            shipment_id=shipment, event=event, occurred_at=datetime.now(timezone.utc).isoformat()))

    # These engine commands are absent from the host command registry. Each
    # owns a transaction and goes through the normal stock invariants.
    with db.connect(url, f'business:{test.bid}') as conn:
        stock.hold_lot(conn, held, 'Inspect packaging', 'inventory-hold')
        stock.count_stock(conn, item, 8, 'Cycle count', 'inventory-count',
                          location_id=central, lot_id=free)
        stock.write_off(conn, item, 1, 'expired', 'inventory-write-off',
                        location_id=central, lot_id=expired)
        # No PO means no promised date. This receipt is outside the known-date denominator.
        stock.receive(conn, item, 2, 'Unattributed receipt', 'inventory-unknown',
                      lot_number='UNLINKED', location_id=south, received_on=today)
    return dict(item=item, central=central, south=south, supplier=supplier, demand=demand['id'],
                purchase_order=po['id'], reservation=reservation, held=held, expired=expired, free=free)
