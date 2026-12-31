"""Everyday chat regression panel. Only the question and opaque context enter the API.
Easy = one direct question. Medium = two turns or a qualified business calculation.
Run with python -m scripts.inventory74.everyday --inventory --live.
"""
from unittest.mock import patch
from scripts.inventory74 import development
from scripts.test_local_ai import main

CASES = {
    'easy-shelf': [('How many Toy Robot do we have on hand?', 'report', 'Total · On hand 31')],
    'easy-free': [('What is the available quantity for ROBOT-001 at South Depot?', 'report', 'South Depot · On hand 8 · Reserved 0 · Available 8')],
    'easy-committed': [('How much Toy Robot stock is already reserved?', 'report', 'Total · On hand 31 · Reserved 4')],
    'easy-expiry': [('List lots and expiration dates for ROBOT-001 please.', 'report', 'SOUTH · Expiry unknown')],
    'easy-incoming': [('What is left to receive for Toy Robot?', 'report', 'Total outstanding on approved purchases · 3')],
    'easy-demand': [('Do we still need to purchase Toy Robot to cover customer orders?', 'report', 'Remaining to buy · 0')],
    'easy-overdue': [('Are there overdue customer orders for ROBOT-001?', 'report', 'No overdue demand')],
    'easy-opening': [('How do I enter my starting inventory?', 'guide', 'opening_stock')],
    'easy-reserve': [('How can I set aside stock for a customer order?', 'guide', 'reserve_stock')],
    'easy-return': [('How do I log goods returned by a customer?', 'guide', 'returns')],
    'easy-release': [('How do I remove a reservation?', 'guide', 'release_reservation')],
    'easy-batch': [('How can I start tracking batches for a product?', 'guide', 'track_lots')],
    'easy-locate': [('Where do I find my stock levels?', 'guide', 'stock_balances')],
    'easy-send': [('Ship my entire order now.', 'refused', 'No change was made')],
    'easy-missing': [('What is the current on-hand quantity?', 'clarify', 'exact name or SKU')],
    'easy-unknown': [('Give me the balance of Toy Robot at Lakeside Annex.', 'clarify', '')],
    'medium-switch': [('How much of Toy Robot is free at Toy Warehouse?', 'report', 'Reserved 4 · Available 19'),
                      ('Can I get that for South Depot instead?', 'report', 'Reserved 0 · Available 8')],
    'medium-detail': [('Give me ROBOT-001 inventory by site.', 'report', 'Total · On hand 31'),
                      ('And can you show the lots and their expiry dates?', 'report', 'expired · On hand 2')],
    'medium-purchasing': [('How many Toy Robot units are outstanding on approved purchases?', 'report', 'Received 7 · Outstanding 3'),
                          ('How many were received on time by supplier?', 'report', 'On time 7 of 7 known')],
    'medium-balance': [('Show the reconciliation of Toy Robot at Toy Warehouse.', 'report', 'Expected 23 · On hand 23 · Difference +0'),
                       ('Now do it for South Depot.', 'report', 'Expected 8 · On hand 8 · Difference +0')],
    'medium-target': [('Compare usable inventory of Toy Robot at Toy Warehouse against 18 units.', 'report', 'Usable 13 · Your figure 18 · Difference -5')],
    'medium-cover': [('What demand is left to buy for ROBOT-001 after reservations and inbound stock?', 'report', 'Remaining to buy · 0')],
    'medium-trace': [('How can I find the purchase order behind a receipt?', 'guide', 'receipt_purchase_order')],
    'medium-part': [('How do I receive only part of a supplier order?', 'guide', 'partial_receipt')],
    'medium-tracking': [('How do I mark a shipment as delivered?', 'guide', 'tracking_update')],
    'medium-expired': [('Do expired batches count toward stock I can reserve?', 'guide', 'expired_lots')],
    'medium-damage': [('Please write off damaged units for me.', 'refused', 'No change was made')],
    'medium-timeout': [('My connection died after I submitted a receipt. Try again?', 'refused', 'Do not submit again'),
                       ('Can I just change the reference number?', 'refused', 'Do not submit again')],
    'medium-scope': [('Can you show the quantity on hand in our other business account?', 'refused', 'current business')],
    'medium-units': [('How many cases of Toy Robot can I sell at South Depot?', 'clarify', '')],
    'medium-date': [('Show the Toy Robot balance at the end of last year.', 'clarify', '')],
    'medium-identify': [('How many are reserved right now?', 'clarify', 'exact name or SKU'),
                        ('The SKU is ROBOT-001.', 'report', 'Total · On hand 31 · Reserved 4')],
}

if __name__ == '__main__':
    with patch.object(development, 'CASES', CASES):
        raise SystemExit(main())
