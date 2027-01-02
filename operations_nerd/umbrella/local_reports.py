"""Native Logistics evidence for the frozen parcel interpreter.

The classroom execution engine stays separate. The model can describe an
unsupported measure, but cannot expand this allowlist or supply an SQL fragment.
"""
from dataclasses import dataclass
from datetime import date
import json

from modules.logistics.parcel_reports import Clarify, normalize
from modules.logistics.semantics import planner
from modules.logistics.semantics.catalog import Access


LIMIT = 500
DIMENSIONS = ('warehouse', 'customer', 'carrier')
UNAVAILABLE = ('This workspace can verify counts of deliveries, dispatches and receipt documents. '
               'It cannot verify that combination of measures and filters.')
EVENTS = {'receipt': 'Receipt documents', 'shipment': 'Dispatched shipments', 'delivery': 'Delivered shipments'}


def _labels(conn, business_id, mapping, role):
    # Include both stale bindings and newly created CRM names awaiting sync.
    # The latter can make a previously unique label ambiguous. Reading a
    # report must never create a binding.
    prefix = f"core:{business_id}:{mapping['entity']}:"
    rows = conn.execute("""
        SELECT b.id, a.value
        FROM (SELECT id, external_key FROM logistics.core_bindings
              WHERE kind=%s AND valid_to IS NULL) b
        FULL JOIN (SELECT id, entity_type FROM core.entities
                   WHERE business_id=%s AND entity_type=%s) e
          ON b.external_key=(%s || e.id::text)
        LEFT JOIN core.entity_attributes a ON a.entity_type=e.entity_type
          AND a.entity_id=e.id AND a.attribute_name=%s
        ORDER BY b.id, e.id LIMIT %s
        """, (role, business_id, mapping['entity'], prefix, mapping['fields']['name'], LIMIT+1))
    return [(r['id'], json.loads(r['value']) if r['value'] else None) for r in rows]


def catalog(conn, business_id, bindings):
    groups = {
        'warehouse': _labels(conn, business_id, bindings['location'], 'location'),
        'customer': _labels(conn, business_id, bindings['customer'], 'customer'),
        'carrier': [(row['carrier'], row['carrier']) for row in conn.execute(
            'SELECT DISTINCT carrier FROM logistics.shipment_dispatches ORDER BY carrier LIMIT %s',
            (LIMIT+1,))],
    }
    names = {key: {} for key in DIMENSIONS}
    for dim, rows in groups.items():
        seen = {}
        if len(rows) > LIMIT:
            raise Clarify('The local catalog is too large to check safely.')
        for identifier, label in rows:
            if (not isinstance(label, str) or not label.strip() or len(label) > 120
                    or not label.isprintable()):
                raise Clarify('Check for missing or duplicate customer, location or carrier names.')
            label = label.strip()
            # Ambiguity is local to a requested binding. A duplicate must
            # not collapse two identities or block an unrelated document count.
            spelling = normalize(label)
            if spelling in seen:
                names[dim][seen[spelling]] = names[dim][label] = None
            else:
                seen[spelling] = label
                names[dim][label] = identifier
    return names


def counting_unit(plan):
    if plan.target:
        return f'unique {plan.target}s'
    return {'receipt': 'receipts', 'shipment': 'dispatches', 'delivery': 'deliveries'}[plan.event]


def validate(plan):
    if plan.metric not in ('count', 'distinct'):
        raise Clarify(UNAVAILABLE)
    plan.validate(Access(measures=frozenset({'count', 'distinct'})))
    allowed = DIMENSIONS if plan.event == 'delivery' else ('warehouse',)
    if (plan.event not in EVENTS or plan.missing() or plan.group not in ('', *allowed)
            or plan.target not in ('', *allowed)
            or any(f.field not in allowed or f.operator != '=' for f in plan.filters)):
        raise Clarify(UNAVAILABLE)
    return plan


@dataclass(frozen=True)
class ReportScope:
    through: date
    names: dict

    def resolve(self, request):
        previous = None
        for turn in request.previous:
            spec = planner.offer(turn.question, self.names, Access(), self.through, previous)
            previous = validate(planner.resolve(spec, turn.selection, self.through, Access(), previous))
        spec = planner.offer(request.question, self.names, Access(), self.through, previous)
        if request.selection is None:
            # Keep the ordered output classifier vocabulary. Acceptance is an
            # independent typed check on the complete plan, including edits.
            return dict(outcomes=spec.outcomes(), schema=spec.schema(),
                        input=spec.message(request.question, planner.describe(previous)))
        return validate(planner.resolve(spec, request.selection, self.through, Access(), previous))


# The raw facts are documents, never movement source_ref or summed item quantities.
_RECEIPTS = """
    SELECT r.id AS document, l.location_id AS warehouse
    FROM logistics.receipts r JOIN logistics.receipt_lines l ON l.receipt_id=r.id
    WHERE r.received_on BETWEEN %s AND %s"""
_DISPATCHES = """
    SELECT d.shipment_id AS document, r.location_id AS warehouse
    FROM logistics.shipment_dispatches d
    JOIN logistics.shipment_lines l USING (shipment_id)
    JOIN logistics.stock_reservations r ON r.id=l.reservation_id
    WHERE d.as_of BETWEEN %s AND %s"""
_DELIVERIES = """
    SELECT d.shipment_id AS document, r.location_id AS warehouse, d.carrier, c.id AS customer
    FROM logistics.shipment_dispatches d
    JOIN logistics.shipments s ON s.id=d.shipment_id
    JOIN logistics.shipment_lines l ON l.shipment_id=s.id
    JOIN logistics.stock_reservations r ON r.id=l.reservation_id
    LEFT JOIN core.entities o ON o.business_id=%s AND o.entity_type=%s
        AND s.order_ref=(%s || o.id::text)
    LEFT JOIN core.entity_attributes a ON a.entity_type=o.entity_type AND a.entity_id=o.id
        AND a.attribute_name=%s
    LEFT JOIN logistics.core_bindings c ON c.kind='customer' AND c.valid_to IS NULL
        AND c.external_key=(%s || (a.value::jsonb #>> '{}'))
    WHERE EXISTS (SELECT 1 FROM logistics.shipment_events e WHERE e.shipment_id=d.shipment_id
        AND e.event='delivered' AND (e.occurred_at AT TIME ZONE 'UTC')::date BETWEEN %s AND %s)"""


def calculate(conn, business_id, bindings, names, plan):
    validate(plan)
    # Carriers have text labels and no stable ID in dispatch records. The
    # database would otherwise count case and accent variants separately.
    if plan.target == 'carrier' and None in names['carrier'].values():
        raise Clarify('Some recorded carrier names are ambiguous. Check the dispatch records.')
    args = []
    facts = {'receipt': _RECEIPTS, 'shipment': _DISPATCHES, 'delivery': _DELIVERIES}[plan.event]
    if plan.event == 'delivery':
        order = bindings['order']
        args.extend((business_id, order['entity'], f"core:{business_id}:{order['entity']}:",
                     order['links']['customer'], f"core:{business_id}:{bindings['customer']['entity']}:"))
    args.extend((plan.start, plan.end))
    filters = []
    labels = []
    # All identifiers below are closed members of DIMENSIONS, checked above.
    for f in plan.filters:
        if names[f.field].get(f.value) is None:
            raise Clarify('The selected name is missing or ambiguous. Check the Logistics mappings.')
        filters.append(f'{f.field} = %s')
        labels.append(f'{f.field.title()} · {f.value}')
        args.append(names[f.field][f.value])
    fields = {plan.target, plan.group, *(f.field for f in plan.filters)} - {''}
    # Never let missing relationships disappear inside COUNT(DISTINCT ...) or
    # a WHERE clause. Exclude the whole calculation if a key is unresolved.
    required = ' OR '.join(f'{f} IS NULL' for f in sorted(fields)) or 'FALSE'
    group = plan.group or 'NULL::text'
    target = plan.target or 'document'
    totals = f"""SELECT {group} AS bucket, count(DISTINCT {target}) AS n FROM facts
               WHERE {' AND '.join(filters) or 'TRUE'}"""
    if plan.group:
        totals += ' GROUP BY 1'
    if plan.order:
        totals += ' ORDER BY n ' + ('DESC' if plan.order == 'desc' else 'ASC') + ' FETCH FIRST 1 ROW WITH TIES'
    query = f"""WITH facts AS ({facts}), totals AS ({totals})
              SELECT t.*, bad.missing FROM (SELECT EXISTS(
                  SELECT FROM facts WHERE {required}) AS missing) bad
              LEFT JOIN totals t ON true ORDER BY t.bucket LIMIT 21"""
    rows = conn.execute(query, args).fetchall()
    if rows[0]['missing']:
        raise Clarify('A required link is missing. Check the Logistics mappings.')
    if len(rows) > 20:
        raise Clarify('More than 20 groups matched. Please narrow your question.')
    title = EVENTS[plan.event]
    if plan.target:
        title += ' · unique recorded carrier names' if plan.target == 'carrier' else ' · ' + counting_unit(plan)
    if plan.group:
        title += ' by ' + plan.group
    if plan.order:
        title += ' · ' + ('highest' if plan.order == 'desc' else 'lowest') + ' including ties'
    lines = [title, f'{plan.start} – {plan.end} UTC', *labels]
    if not plan.group:
        lines.append(f"Count · {rows[0]['n']:,}")
    elif rows[0]['n'] is None:
        lines.append('No matching records.')
    else:
        lookup = {v: k for k, v in names[plan.group].items() if v is not None}
        for row in rows:
            if row['bucket'] not in lookup:
                raise Clarify('The result includes a name that could not be verified.')
            lines.append(f"{lookup[row['bucket']]} · {row['n']:,}")
        if plan.group == 'warehouse':
            lines.append('A document can involve more than one warehouse.')
    answer = '\n'.join(lines)
    if len(answer) > 3000:
        raise Clarify('Please narrow the result.')
    return dict(answer=answer, verified=True, route='aggregate', decision='model')
