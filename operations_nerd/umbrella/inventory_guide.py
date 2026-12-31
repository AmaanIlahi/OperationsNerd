"""Owner-facing help for the integrated Logistics workspace.

Topics follow the workflow audit in documentation/local-ai-phase-7-4-inventory-map.md.
The first string describes the intent. The second is standalone guidance derived
from frontend_app/logistics.js, logistics_adapter.OPERATIONS and the Logistics
engine. A help topic grants no data access and never runs an operation.
"""

GUIDE = {
    "receive_delivery": (
        "Record incoming goods against an approved supplier purchase allocation",
        "In Logistics → Receiving → Receive delivery, enter Delivery reference, Purchase allocation, "
        "Stock location, Quantity received and Received on. Choose an approved purchase allocation. "
        "For a tracked item, include Lot number. The form reserves the units for that customer demand.",
    ),
    "receipt_purchase_order": (
        "Trace a receipt to its purchase order",
        "In Reports → Received portions, find the matching supplier, item, quantity and Received date. "
        "Match Purchase line to Line in Purchasing → Purchase lines to see the Purchase order. "
        "Those tables omit the delivery reference. If several portions match, check the original paperwork.",
    ),
    "partial_receipt": (
        "Receive part of a purchase and check the outstanding quantity",
        "In Receiving → Receive delivery, enter only the units that arrived in Quantity received. "
        "Use a new Delivery reference only for a distinct, previously unrecorded delivery. Reports → Outstanding purchases shows "
        "Ordered, Received and Outstanding for approved lines with units still due. The Received columns "
        "in Purchase lines and Purchase allocations can be blank.",
    ),
    "multi_item_receipt": (
        "Record several different items arriving in one supplier delivery",
        "Receiving → Receive delivery takes one Purchase allocation per submission. Record each portion "
        "separately with a unique Delivery reference only after checking it was not already recorded. "
        "Keep a link to the original delivery note. "
        "Each submission counts as a separate receipt.",
    ),
    # A receipt without explicit reservation portions still needs an approved purchase line.
    "shelf_purchase": (
        "Buy or receive extra shelf stock without a customer order",
        "Receiving → Receive delivery requires a Purchase allocation for customer demand. "
        "There is no general shelf-purchase form. Keep the supplier paperwork for review. "
        "Record opening stock is for initial balances only. It cannot receive or close a purchase order.",
    ),
    "opening_stock": (
        "Enter existing quantities when setting up initial stock balances",
        "Use opening stock only for initial setup. Never use it to correct a count or replace an existing balance. "
        "In Stock → Record opening stock, enter Item, Location, Opening quantity and Count sheet reference. "
        "For tracked items enter the Lot number and the optional Expiry date if known. "
        "Enter each initial quantity once, by location and lot if tracked. Finish all locations before "
        "any other stock movement for that item. Each opening entry adds units.",
    ),
    "stock_balances": (
        "Understand on hand, reserved, available and usable stock at each location",
        "Open Stock → Stock balances or Reports → Current inventory. For each item and location, "
        "On hand is the recorded balance. Reserved covers active, unshipped units. Available is On hand "
        "minus Reserved. Held or expired lots can still appear in Available and reduce what you can use.",
    ),
    "reserve_stock": (
        "Set aside existing stock for a customer order before shipment",
        "Submit the order in Orders → Submit customer order. In Shipping → Reserve available stock, "
        "choose Customer demand and Location, then enter Quantity and Reservation date. Check Reservations "
        "for the actual quantity. Limited usable stock can result in a partial reservation or none.",
    ),
    "release_reservation": (
        "Free reserved units after a customer changes or cancels an order",
        "In Shipping → Release reservation, choose the Active reservation. Releasing it frees the entire "
        "unshipped remainder. Check for draft shipments first, since they cannot dispatch against a released "
        "reservation. The submitted order and its lines stay locked. Release does not cancel the order.",
    ),
    "track_lots": (
        "Enable lot or batch tracking for an item",
        "In Stock → Track lots for an item, choose Item before its first stock movement, including opening "
        "stock. A later zero balance does not erase movement history. Lot tracking cannot be turned off.",
    ),
    "lot_entry": (
        "Enter a lot number and expiry date at receipt or opening",
        "Enable lot tracking before recording any stock. In Receiving → Receive delivery or Stock → Record "
        "opening stock, enter Lot number for a tracked item and Expiry date if known. Reuse the same expiry "
        "for that item and lot. Once saved, even a blank expiry cannot be changed.",
    ),
    "lot_list": (
        "Find recorded lots and their expiry dates",
        "Stock → Stock balances groups units by item and location. It has no lot list or expiry column. "
        "Keep the lot numbers and expiry dates from your opening and receiving records. A missing date "
        "means the expiry is unknown.",
    ),
    "expired_lots": (
        "Understand how expiry and holds affect reservation and dispatch",
        "For tracked items, Shipping checks lots on the Reservation date and again on the Dispatch date. "
        "It skips held lots and lots past their recorded expiry. The expiry date itself is allowed. "
        "An undated lot has no expiry check. Expired units still count in On hand.",
    ),
    # Shipment evidence alone cannot confirm the customer received a recalled lot.
    "lot_recall": (
        "Trace customers who received units from a recalled lot",
        "There is no customer recall list in Shipping. Check your lot dispatch records against Shipping → "
        "Shipments and Reports → Shipment status. Verify the exact lot and delivery evidence separately. "
        "A reservation or dispatch alone cannot confirm receipt by a customer.",
    ),
    "lot_hold": (
        "Block a batch from shipping during inspection or quarantine",
        "The Stock tab has no lot hold control. Separate the affected units and pause dispatch until "
        "the lot is cleared. Shipping → Release reservation frees units for another reservation, so it "
        "cannot quarantine the lot.",
    ),
    "stock_count": (
        "Correct the recorded quantity after a physical stock count",
        "The Stock tab has no count correction form. Compare the physical count with On hand in "
        "Stock → Stock balances. Record the item, location, lot if tracked, count and difference for "
        "review. Record opening stock would add units and cannot correct an existing balance.",
    ),
    "write_off": (
        "Remove damaged, lost or expired units from inventory",
        "The Stock tab has no write-off form. Set affected units aside where possible and record the "
        "item, location, lot if tracked, quantity and reason. Damage or expiry alone does not reduce On hand.",
    ),
    "stock_transfer": (
        "Transfer stock between locations",
        "Logistics has no transfer form. Keep a record of the item, quantity, lot if tracked and both "
        "locations. For new receipts, choose Stock location in Receiving → Receive delivery. Recording "
        "another receipt or opening balance for an existing unit would double-count it.",
    ),
    "returns": (
        "Record customer returns or send faulty goods back to a supplier",
        "Logistics has no customer or supplier return form. Keep the original shipment or purchase "
        "reference, item, lot if tracked, quantity, condition and date for review. A delivery update "
        "does not reverse a stock movement.",
    ),
    "partial_shipment": (
        "Ship part of an order and leave the remainder open",
        "In Shipping, check the order, active reservations and existing drafts first. "
        "Use Create shipment for the customer order and Add shipment line for each stock reservation "
        "and quantity. For a full shipment, verify that every outstanding line is covered before dispatch. "
        "For a partial shipment, include only ready units and leave the remainder for a later draft. "
        "Dispatch shipment moves every line in the selected draft. Review it before entering Carrier, "
        "Dispatch date and Tracking reference.",
    ),
    "tracking_update": (
        "Record carrier progress or confirm customer delivery",
        "In Shipping → Record delivery update, choose a dispatched Shipment, select Update and enter "
        "Occurred at. Add Notes if needed. Choose Delivered only after confirming receipt. The event "
        "updates shipment status. Stock already moved at dispatch.",
    ),
    "reorder_stock": (
        "Order more stock from a supplier for a customer shortage",
        "Reserve usable stock first. For remaining customer demand, use Purchasing → Add supplier quote, "
        "Create purchase draft, Add purchase line, Allocate purchase to demand, then Approve purchase order. "
        "Allocate the entire line. Approval records the commitment. On hand increases at Receive delivery.",
    ),
    "low_stock_alert": (
        "Set a minimum stock level or get automatic low-stock warnings",
        "Logistics has no built-in minimum stock alert. Keep a minimum for each item and location "
        "and compare it regularly with Reports → Current inventory. Specify whether the minimum refers "
        "to On hand or Available.",
    ),
    # A physical purchase-line remainder can span multiple demand allocations.
    "demand_coverage": (
        "Calculate uncovered customer demand after shipments, reservations and inbound purchases",
        "For each line in Orders → Customer demand, subtract units shipped, active unshipped reservations "
        "and approved allocations still due for that line. Stop at zero. Reports → Outstanding purchases "
        "shows whole purchase lines that can cover several demands. Check usable free stock before buying.",
    ),
    "stock_reconciliation": (
        "Reconcile on-hand inventory with opening stock, receipts, dispatches and adjustments",
        "Compare Stock → Stock balances → On hand with opening units plus receipts, minus units dispatched, "
        "plus signed count corrections and minus write-offs. Use the same item and locations. Reports → "
        "Received portions and Shipping → Reservations → Shipped provide only part of the evidence. "
        "A physical count is still needed to confirm actual stock.",
    ),
    "below_normal": (
        "Compare current inventory with a normal stock level by percentage",
        "Logistics has no built-in normal stock level. Choose a positive baseline for the same item, "
        "locations and measure in Reports → Current inventory. The percentage drop is 100 × (baseline − "
        "current) ÷ baseline. For example, a drop of more than 10% requires strictly less than 90% of "
        "the baseline. The report date cannot reconstruct past balances.",
    ),
}

# Facts only. These may be displayed after two matching workflow readings
# when the purpose is unclear. No steps to submit or alter a record.
CAPABILITIES = {
    "receipt_purchase_order": GUIDE["receipt_purchase_order"][1],
    "expired_lots": GUIDE["expired_lots"][1],
    "lot_recall": GUIDE["lot_recall"][1],
    "lot_hold": "The Stock tab has no lot hold control. Releasing a reservation does not quarantine stock.",
    "write_off": "The Stock tab has no write-off form. Damage or expiry alone does not reduce On hand.",
    "track_lots": "Lot tracking is available in Stock only before the first stock movement, including "
                  "opening stock. It cannot be turned off, even if the balance returns to zero.",
    "lot_entry": "Tracked items have a Lot number and an optional Expiry date at opening or receipt. "
                 "Tracking must be enabled before the first movement. The saved expiry cannot be changed.",
    "stock_count": "There is no count correction form in Stock. Opening stock is additive and cannot correct a count.",
    "stock_transfer": "There is no transfer form. Re-entering existing stock would double-count it.",
    "returns": "There is no customer or supplier return form. Delivery updates do not reverse stock movements.",
    "low_stock_alert": "Logistics has no built-in minimum stock alert or saved minimum to check.",
    "below_normal": "A normal level is not recorded. A comparison requires a baseline for the same measure and scope.",
}
