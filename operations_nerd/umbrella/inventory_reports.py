"""Current, single-item inventory. Only typed plans select report queries."""
from dataclasses import dataclass
from datetime import date
import re
from time import monotonic
import unicodedata

from modules.logistics import purchasing, stock
from modules.logistics.parcel_reports import Clarify

METRICS = {
    'balance': 'current on hand, reserved, available and usable units by location',
    'ledger': 'reconcile current stock with opening, receipts, dispatches, adjustments and write-offs',
    'lots': 'list recorded lots, expiry dates, hold status and free units across all locations',
    'purchases': 'approved purchase lines still outstanding, with quantity received and expected date',
    'demand': 'remaining to buy to cover submitted demand after shipments, reservations and approved inbound',
    'overdue': 'past-due customer demand still undelivered today, including quantities already shipped',
    'timing': 'all recorded receipt units by supplier, on time vs late with unknown promise dates separate',
}
LOCAL = {'balance', 'ledger'}
MAX_ROWS = 20
MAX_NAMES = 500
TOO_MANY = 'Too many rows to check safely. Narrow the report or open Logistics reports.'


class UnboundNumber(Clarify):
    """The request includes a number outside the matched record identifiers."""


def normalize(value):
    return unicodedata.normalize('NFKC', value).casefold().strip()


def label(value):
    if not isinstance(value, str) or not value.isprintable() or not value.strip() or len(value) > 120:
        raise Clarify('A required inventory label is missing or invalid. Check the CRM mapping.')
    return value.strip()


def catalog(conn, business, bindings):
    """Read current mapped keys only. Include unsynced names in ambiguity checks."""
    result = {}
    for role in ('item', 'location'):
        mapping = bindings[role]
        fields = mapping['fields']
        keys = ['name', 'sku', 'unit'] if role == 'item' else ['name']
        rows = conn.execute("""
            SELECT e.id AS record, b.id, a.attrs
              FROM (SELECT id, entity_type FROM core.entities
                    WHERE business_id=%s AND entity_type=%s) e
              FULL JOIN (SELECT id,external_key FROM logistics.core_bindings
                         WHERE kind=%s AND valid_to IS NULL) b ON b.external_key=%s || e.id::text
              LEFT JOIN LATERAL (
                SELECT jsonb_object_agg(attribute_name, value::jsonb) AS attrs
                FROM core.entity_attributes WHERE entity_id=e.id AND entity_type=e.entity_type
                AND attribute_name=ANY(%s)
              ) a ON true
              ORDER BY e.id, b.id LIMIT %s
            """, (business, mapping['entity'], role, f"core:{business}:{mapping['entity']}:",
                  [fields[k] for k in keys], MAX_NAMES+1)).fetchall()
        if len(rows) > MAX_NAMES:
            raise Clarify('The inventory catalog exceeds the local limit of 500 items or locations.')
        result[role] = [dict(id=r['id'], record=r['record'],
                             **{k: label((r['attrs'] or {}).get(fields[k])) for k in keys}) for r in rows]
    return result


def entities(question, names, *, allow_scalar=False):
    """Exact literals only. A longer name absorbs contained words, never other constraints."""
    text = normalize(question)
    if any(not c.isprintable() and not c.isspace() for c in text):
        raise Clarify('Please use printable names or SKUs.')
    aliases = {}
    for role, records in names.items():
        for record in records:
            for field in ('name', 'sku'):
                if field in record:
                    aliases.setdefault(normalize(record[field]), set()).add((role, record['id']))
    found = {}
    for alias in sorted(aliases, key=len, reverse=True):
        pattern = r'(?<!\w)(?<!\w[./-])' + re.escape(alias) + r'(?!\w|[./-]\w)'
        matches = list(re.finditer(pattern, text))
        if not matches:
            continue
        if len(aliases[alias]) != 1:
            raise Clarify('That name is ambiguous. Use a unique SKU and one exact location name.')
        role, key = next(iter(aliases[alias]))
        if alias.isnumeric() and any(not re.search(r'\bsku\s*[:#]?\s*$', text[:m.start()]) for m in matches):
            raise Clarify('Please prefix a numeric product code with SKU.')
        text = re.sub(pattern, '\x01' if role == 'item' else '\x02', text)
        if key is None:
            raise Clarify('This CRM record has no active Logistics binding. Check the workspace first.')
        if role in found and found[role] != key:
            raise Clarify('Please ask about one item and at most one location at a time.')
        found[role] = key
    # Isolate a single plain whole quantity *after* binding record spans.
    # Never reinterpret fragments of codes, dates, decimals, ranges or signs.
    if allow_scalar:
        match = re.search(r'(?<!\S)(0|[1-9][0-9]{0,8})(?=\s|[.,?!]?(?:\s|$))', text)
        if match and not any(c.isnumeric() for c in text[:match.start()] + text[match.end():]):
            prefix = text[:match.start()].rstrip()
            suffix = text[match.end():].lstrip()
            if not (prefix.endswith(('+', '-', '−', '/', '#', '$', '£', '€')) or suffix.startswith(('%', '/'))):
                found['scalar'] = int(match.group())
                text = text[:match.start()] + 'USER_QUANTITY' + text[match.end():]
    if any(c.isnumeric() for c in text):
        raise UnboundNumber('I cannot verify that number, date or identifier. Use a current report and an exact item name or SKU.')
    return found, text.replace('\x01', 'MATCHED_PRODUCT').replace('\x02', 'MATCHED_SITE')


def record(names, role, key):
    for entry in names[role]:
        if entry['id'] == key and key is not None:
            return entry
    raise Clarify('An inventory reference is missing. Check the Logistics mappings.')


BASES = {'physical': 'On hand', 'available': 'Available', 'usable': 'Usable', 'reserved': 'Reserved'}


@dataclass(frozen=True)
class Comparison:
    basis: str
    quantity: int

    def describe(self, totals):
        hand, reserved, free, usable = totals
        actual = dict(physical=hand, reserved=reserved, available=free, usable=usable)[self.basis]
        gap = actual - self.quantity
        return (f'User comparison only · {BASES[self.basis]} {actual} · Your figure {self.quantity} · '
                f'Difference {gap:+} · Shortfall {max(0, -gap)} · Surplus {max(0, gap)}. '
                'This does not change stock or establish a saved target.')


@dataclass(frozen=True)
class Plan:
    metric: str
    item: int
    location: int | None = None
    comparison: Comparison | None = None

    def validate(self, names):
        if self.comparison is not None:
            c = self.comparison
            if (self.metric != 'balance' or not isinstance(c, Comparison) or c.basis not in BASES
                    or type(c.quantity) is not int or not 0 <= c.quantity < 10**9):
                raise Clarify('Invalid stock comparison.')
        if self.metric not in METRICS or self.location is not None and self.metric not in LOCAL:
            raise Clarify('That report covers all locations. Ask again without a location filter.')
        record(names, 'item', self.item)
        if self.location is not None:
            record(names, 'location', self.location)
        return self


def bounded(conn, sql, params):
    rows = conn.execute(sql + ' LIMIT %s', (*params, MAX_ROWS+1)).fetchall()
    if len(rows) > MAX_ROWS:
        raise Clarify(TOO_MANY)
    return rows


def stock_rows(conn, plan, names, today, deadline):
    rows = bounded(conn, """
        SELECT location_id, on_hand, reserved FROM logistics.stock_levels
        WHERE item_id=%s AND (%s::bigint IS NULL OR location_id=%s) ORDER BY location_id
        """, (plan.item, plan.location, plan.location))
    if not rows:
        return ['No stock entries for this scope. A physical quantity cannot be confirmed.']
    lines = []
    total = [0]*4
    ledger = [0]*7
    for row in rows:
        if monotonic() > deadline:
            raise Clarify(TOO_MANY)
        loc = row['location_id']
        name = record(names, 'location', loc)['name']
        if sum(normalize(r['name']) == normalize(name) for r in names['location']) != 1:
            raise Clarify('Duplicate location labels prevent a reliable breakdown.')
        hand, reserved = row['on_hand'], row['reserved']
        if plan.metric == 'balance':
            free = hand - reserved
            usable = stock.usable_available(conn, plan.item, today, loc)
            if not 0 <= usable <= free <= hand:
                raise Clarify('The recorded stock quantities are inconsistent. Check the ledger.')
            lines.append(f'{name} · On hand {hand} · Reserved {reserved} · Available {free} · Usable {usable}')
            total = [a+b for a, b in zip(total, (hand, reserved, free, usable), strict=True)]
        else:
            # The opening and outbound entries are ledger events. Cross-check receipts
            # and corrections independently against their source documents.
            r = conn.execute("""
                SELECT
                  COALESCE(sum(quantity) FILTER (WHERE movement_type='opening'),0) AS opening,
                  COALESCE(-sum(quantity) FILTER (WHERE movement_type='shipment'),0) AS shipped,
                  (SELECT COALESCE(sum(quantity),0) FROM logistics.receipt_lines
                     WHERE item_id=%s AND location_id=%s) AS received,
                  (SELECT COALESCE(sum(quantity),0) FROM logistics.stock_adjustments
                     WHERE kind='count' AND item_id=%s AND location_id=%s) AS change,
                  (SELECT COALESCE(-sum(quantity),0) FROM logistics.stock_adjustments
                     WHERE kind='write_off' AND item_id=%s AND location_id=%s) AS loss
                FROM logistics.stock_movements WHERE item_id=%s AND location_id=%s
                """, (plan.item, loc)*4).fetchone()
            expected = r['opening'] + r['received'] - r['shipped'] + r['change'] - r['loss']
            figures = (r['opening'], r['received'], r['shipped'], r['change'], r['loss'], expected, hand)
            ledger = [a+b for a,b in zip(ledger, figures, strict=True)]
            lines.append(f"{name} · Opening {r['opening']} · Received {r['received']} · Shipped {r['shipped']} · "
                         f"Count adjustments {r['change']:+} · Written off {r['loss']} · Expected {expected} · "
                         f"On hand {hand} · Difference {hand-expected:+}")
    if plan.metric == 'balance':
        if len(rows) > 1:
            lines.append('Total · On hand {} · Reserved {} · Available {} · Usable {}'.format(*total))
        if plan.comparison:
            lines.append(plan.comparison.describe(total))
        lines.append('Available is on hand minus active unshipped reservations. Usable also excludes held and expired lots.')
    else:
        if len(rows) > 1:
            lines.append(('Total · Opening {} · Received {} · Shipped {} · Count adjustments {:+} · '
                          'Written off {} · Expected {} · On hand {} · Difference {:+}')
                         .format(*ledger, ledger[6]-ledger[5]))
        lines.append('This checks recorded entries. A physical count is needed to detect missing goods.')
    return lines


def other_rows(conn, plan, today, deadline, display):
    item = plan.item
    if plan.metric == 'lots':
        rows = bounded(conn, """SELECT lot_number, expiry_date, on_hold, on_hand, allocated
            FROM logistics.stock_lot_levels WHERE item_id=%s ORDER BY expiry_date NULLS LAST, lot_id""", (item,))
        lines = []
        if len({normalize(label(r['lot_number'])) for r in rows}) != len(rows):
            raise Clarify('Duplicate lot labels prevent a reliable breakdown.')
        for r in rows:
            expiry = r['expiry_date']
            state = ('held' if r['on_hold'] else 'no hold') + (' · expired' if expiry and expiry < today else '')
            lines.append(f"{label(r['lot_number'])} · Expiry {expiry or 'unknown'} · {state} · "
                         f"On hand {r['on_hand']} · Unreserved {r['on_hand']-r['allocated']}")
        return lines or ['No lots recorded for this item.']
    if plan.metric == 'purchases':
        rows = bounded(conn, """
            SELECT p.id, l.id AS line, l.quantity, q.expected_date, COALESCE(sum(r.quantity),0) AS received
            FROM logistics.purchase_order_lines l JOIN logistics.purchase_orders p ON p.id=l.purchase_order_id
            JOIN logistics.quote_versions q ON q.id=l.quote_version_id
            LEFT JOIN logistics.receipt_lines r ON r.po_line_id=l.id
            WHERE l.item_id=%s AND p.status='approved'
            GROUP BY p.id,l.id,l.quantity,q.expected_date HAVING l.quantity>COALESCE(sum(r.quantity),0)
            ORDER BY p.id,l.id""", (item,))
        lines = [f"PO {r['id']} · Line {r['line']} · Ordered {r['quantity']} · Received {r['received']} · "
                 f"Outstanding {r['quantity']-r['received']} · Expected {r['expected_date'] or 'unknown'}" for r in rows]
        lines.append(f"Total outstanding on approved purchases · {sum(r['quantity']-r['received'] for r in rows)}")
        return lines
    if plan.metric == 'demand':
        rows = bounded(conn, """SELECT id, quantity FROM logistics.demand_lines
                                WHERE item_id=%s ORDER BY id""", (item,))
        total = 0
        lines = []
        for r in rows:
            if monotonic() > deadline:
                raise Clarify(TOO_MANY)
            position = purchasing._demand_position(conn, r['id'])
            need = max(0, r['quantity']-position['shipped']-position['reserved']-position['inbound'])
            total += need
            lines.append(f"Demand {r['id']} · Ordered {r['quantity']} · Shipped {position['shipped']} · "
                         f"Reserved {position['reserved']} · Approved inbound {position['inbound']} · Uncovered {need}")
        if not rows:
            return ['No submitted customer demand for this item.']
        return [*lines, f'Remaining to buy · {total}',
                'Approved inbound counts purchase allocations without matching receipt allocations. '
                'It may include units already received into unreserved stock.',
                'Coverage is calculated per submitted line. Check unreserved usable stock before buying.']
    if plan.metric == 'overdue':
        rows = bounded(conn, """
            SELECT f.demand_line_id, d.required_by, f.quantity, f.shipped, f.delivered
            FROM logistics.demand_fulfillment f JOIN logistics.demand_lines d ON d.id=f.demand_line_id
            WHERE f.item_id=%s AND d.required_by<%s AND f.delivered<f.quantity
            ORDER BY d.required_by, f.demand_line_id""", (item, today))
        lines = [f"Demand {r['demand_line_id']} · Due {r['required_by']} · Shipped {r['shipped']} · "
                 f"Delivered {r['delivered']} · Still due {r['quantity']-r['delivered']}" for r in rows]
        return [*(lines or ['No overdue demand with a known due date.']), 'Lines without a due date are excluded.']
    if plan.metric != 'timing':
        raise Clarify('Unsupported inventory calculation.')
    rows = bounded(conn, """
        SELECT p.supplier_id,
          COALESCE(sum(l.quantity) FILTER (WHERE r.received_on<=q.expected_date),0) AS timely,
          COALESCE(sum(l.quantity) FILTER (WHERE r.received_on>q.expected_date),0) AS late,
          COALESCE(sum(l.quantity) FILTER (WHERE r.received_on IS NULL OR q.expected_date IS NULL),0) AS unknown
        FROM logistics.receipt_lines l JOIN logistics.receipts r ON r.id=l.receipt_id
        LEFT JOIN logistics.purchase_order_lines pl ON pl.id=l.po_line_id
        LEFT JOIN logistics.purchase_orders p ON p.id=pl.purchase_order_id
        LEFT JOIN logistics.quote_versions q ON q.id=pl.quote_version_id
        WHERE l.item_id=%s GROUP BY p.supplier_id ORDER BY p.supplier_id""", (item,))
    if not rows:
        return ['No receipt portions recorded for this item.']
    refs = conn.execute("""SELECT * FROM logistics.core_bindings
        WHERE kind='supplier' AND id=ANY(%s)""", ([r['supplier_id'] for r in rows if r['supplier_id']],))
    suppliers = {r['id']: label(r['snapshot'].get('name')) for r in display.decorate_references(conn, refs.fetchall())
                 if r.get('core_unavailable') is False}
    lines = ['Receipt units by supplier reference, using the expected date on the purchase line.']
    totals = [0, 0, 0]
    for r in rows:
        key = r['supplier_id']
        if key and key not in suppliers:
            raise Clarify('A supplier reference is missing. Check the CRM mapping.')
        name = f"{suppliers[key]} (ref {key})" if key else 'Unlinked receipts'
        known = r['timely'] + r['late']
        totals = [a+b for a,b in zip(totals, (r['timely'], known, r['unknown']), strict=True)]
        lines.append(f"{name} · On time {r['timely']} of {known} known · Late {r['late']} · Unknown date {r['unknown']}")
    lines.append('Total · On time {} of {} known · Unknown date {}'.format(*totals))
    return lines


def calculate(conn, plan, names, today: date, display):
    deadline = monotonic()+2.5
    plan.validate(names)
    item = record(names, 'item', plan.item)
    location = record(names, 'location', plan.location)['name'] if plan.location else 'All locations'
    lines = (stock_rows(conn, plan, names, today, deadline) if plan.metric in LOCAL
             else other_rows(conn, plan, today, deadline, display))
    answer = '\n'.join([f"{item['name']} ({item['sku']}) · Unit {item['unit']}",
                        f'{location} · Current records · {today} UTC', *lines])
    if len(answer) > 3000 or monotonic() > deadline:
        raise Clarify(TOO_MANY)
    return answer
