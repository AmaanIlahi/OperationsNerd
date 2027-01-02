"""One approved population for both reports and aggregate queries."""

from decimal import Decimal, ROUND_HALF_UP

from .catalog import AGGREGATES, FIELDS, QUANTITIES, REPORTS
from ..parcel_reports import Clarify, format_delay, format_cost, format_flow, format_reliability

LEDGER = """(SELECT w.external_key AS warehouse, m.as_of, m.quantity, m.source_ref, m.movement_type
             FROM stock_movements m JOIN core_bindings w ON w.id=m.location_id
             WHERE m.request_key='parcel-demo-v1' AND m.movement_type IN ('receipt','shipment')) movements"""
COLUMNS = {**FIELDS, **{k: v[0] for k, v in QUANTITIES.items()}, "status": "(late_seconds=0)::int"}


def catalog(conn, access):
    restriction = "" if access.warehouses is None else " WHERE warehouse=ANY(%s)"
    args = () if access.warehouses is None else (sorted(access.warehouses),)
    select = ",".join(f"array_agg(DISTINCT {column}) AS {key}" for key, column in FIELDS.items())
    # Check the authorized view in the same snapshot as the aggregate. Multiple
    # movement lines or missing promises must not inflate sums or success rates.
    check = """count(*)=count(DISTINCT shipment_id) AND
               count(*)=count(promised_by) AND count(*)=count(delivered_at) AND
               count(*)=count(transit_seconds) AND count(*)=count(late_seconds) AND
               bool_and(transit_seconds>0 AND late_seconds BETWEEN 0 AND transit_seconds)
               AS valid"""
    row = conn.execute(f"SELECT {select},{check} FROM demo_deliveries" + restriction, args).fetchone()
    if not row["warehouse"]:
        raise Clarify("No parcel data is available for this workspace and access level.")
    if not row.pop("valid") or any(None in values for values in row.values()):
        raise Clarify("The delivery records could not be verified. Please check the parcel data.")
    return row


def population(plan, access):
    plan.validate(access)
    if plan.missing():
        raise Clarify("Missing a required condition.")
    source, day = (
        ("demo_deliveries", "delivered_at::date") if plan.event == "delivery" else (LEDGER, "as_of")
    )
    predicates = [day + " BETWEEN %s AND %s"]
    params = [plan.start, plan.end]
    if access.warehouses is not None:
        predicates.append("warehouse=ANY(%s)")
        params.append(sorted(access.warehouses))
    if plan.event in ("receipt", "shipment"):
        predicates.append("movement_type=%s")
        params.append(plan.event)
    for f in plan.filters:
        predicates.append(f"{COLUMNS[f.field]} {f.operator} %s")
        params.append(f.value)
    return "WITH eligible AS (SELECT * FROM " + source + " WHERE " + " AND ".join(predicates) + ") ", params


def scope(plan, access):
    dates = f"{plan.start:%b} {plan.start.day}, {plan.start.year} – {plan.end:%b} {plan.end.day}, {plan.end.year}"
    labels = [
        {"delivery": "Deliveries", "receipt": "Receipts", "shipment": "Dispatches", "flow": "Movements"}[
            plan.event
        ],
        dates,
    ]
    for f in sorted(plan.filters, key=lambda f: (f.field, f.operator)):
        if f.field in QUANTITIES:
            _, scale, unit, label = QUANTITIES[f.field]
            labels.append(f"{label} {f.operator} {f.value / scale:g} {unit}")
        elif f.field == "status":
            labels.append("on time" if f.value else "late")
        else:
            labels.append(f"{f.field} {f.value}")
    if plan.metric == "cost":
        labels.append(f"{plan.mass / 1000:g} kg, {plan.size / 1000:g} L")
    if access.warehouses is not None:
        labels.append("restricted warehouses")
    return " · ".join(labels) + "\nSão Paulo time"


def summary(run, p):
    if p.metric == "count":
        label = {"delivery": "Deliveries", "shipment": "Parcels shipped", "receipt": "Parcels received"}[
            p.event
        ]
        expr = "count(DISTINCT shipment_id)" if p.event == "delivery" else "count(DISTINCT source_ref)"
        unit = ""
    elif p.metric == "distinct":
        label = "Distinct " + ("cities" if p.target == "city" else p.target + "s")
        expr = f"count(DISTINCT {FIELDS[p.target]})"
        unit = ""
    else:
        col, scale, unit, noun = QUANTITIES[p.target]
        label = AGGREGATES[p.metric] + " " + noun
        # The discrete middle pair preserves exact centavos, including half-cent medians.
        if p.metric == "median":
            expr = f"(percentile_disc(0.5) WITHIN GROUP (ORDER BY {col})::numeric + percentile_disc(0.5) WITHIN GROUP (ORDER BY {col} DESC)::numeric)/2"
        else:
            expr = f"{p.metric}({col})::numeric"
        expr = f"({expr})/{scale}"
    group = FIELDS[p.group] if p.group else "NULL::text"
    query = f"SELECT {group} AS bucket, {expr} AS value FROM eligible"
    if p.group:
        query += " GROUP BY 1"
        label += " by " + p.group
    if p.order:
        label = ("Highest " if p.order == "desc" else "Lowest ") + label.lower()
        direction = "DESC" if p.order == "desc" else "ASC"
        query = f"SELECT * FROM ({query} ORDER BY 2 {direction} FETCH FIRST ROW WITH TIES) winners"
    rows = run(query + " ORDER BY 1 LIMIT 21")
    if len(rows) > 20:
        raise Clarify("More than 20 groups matched. Please narrow the question.")
    lines = []
    for row in rows:
        if row["value"] is None:
            continue
        if row["value"] < 0 or (p.group and not row["bucket"]):
            raise Clarify("The data did not pass the result checks.")
        value = (
            f"{row['value'].quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f} {unit}"
            if unit
            else f"{row['value']:,}"
        )
        lines.append((row["bucket"] + " · " if p.group else "") + value)
    return f"**{label}**\n" + ("\n".join(lines) or "No matching records.")


def verify_population(plan, access, prefix, params):
    # Verify the constrained compiler output against the original plan. Compare
    # bound values as well as operators. No model-supplied SQL enters this path.
    delivery = plan.event == "delivery"
    source = "demo_deliveries" if delivery else LEDGER
    day = "delivered_at::date" if delivery else "as_of"
    expected = f"WITH eligible AS (SELECT * FROM {source} WHERE {day} BETWEEN %s AND %s"
    values = [plan.start, plan.end]
    if access.warehouses is not None:
        expected += " AND warehouse=ANY(%s)"
        values.append(sorted(access.warehouses))
    if plan.event in {"shipment", "receipt"}:
        expected += " AND movement_type=%s"
        values.append(plan.event)
    for condition in plan.filters:
        column = COLUMNS[condition.field]
        expected += f" AND {column} {condition.operator} %s"
        values.append(condition.value)
    if prefix != expected + ") " or params != values:
        raise Clarify("The query does not match the requested conditions.")


def execute(conn, p, access, audit=None):
    prefix, params = population(p, access)
    verify_population(p, access, prefix, params)

    def run(query, extra=()):
        rows = conn.execute(prefix + query, (*params, *extra)).fetchall()
        if audit is not None:
            audit["result_rows"] = len(rows)
        return rows

    if p.metric == "delay":
        row = run("""SELECT count(*) AS total, count(*) FILTER (WHERE late_seconds>0) AS late,
                   sum(late_seconds)/3600 AS hours, sum(transit_seconds)/3600 AS transit,
                   sum(late_seconds)/nullif(sum(transit_seconds),0) AS fraction,
                   count(DISTINCT shipment_id) AS unique_count,
                   count(promised_by) AS promised FROM eligible""")[0]
        if row["total"] and (
            row["unique_count"] != row["total"]
            or row["promised"] != row["total"]
            or row["fraction"] is None
            or not 0 <= row["fraction"] <= 1
        ):
            raise Clarify("The selected delivery times could not be verified.")
        body = format_delay(row, p.party, p.value(p.party))
    elif p.metric == "flow":
        row = run("""SELECT coalesce(sum(quantity) FILTER (WHERE movement_type='receipt'),0) AS inbound,
                   coalesce(-sum(quantity) FILTER (WHERE movement_type='shipment'),0) AS outbound
                   FROM eligible""")[0]
        body = format_flow(row, p.value("warehouse"))
    elif p.metric == "cost":
        row = run(
            """, neighbors AS (SELECT freight_centavos FROM eligible
                WHERE grams BETWEEN %s/1.5 AND %s*1.5 AND cm3 BETWEEN %s/1.5 AND %s*1.5
                ORDER BY power(ln(grams/%s::numeric),2)+power(ln(cm3/%s::numeric),2),shipment_id LIMIT 25)
                SELECT count(*) AS n, percentile_disc(ARRAY[0.25,0.5,0.75])
                WITHIN GROUP (ORDER BY freight_centavos) AS prices FROM neighbors""",
            (p.mass, p.mass, p.size, p.size, p.mass, p.size),
        )[0]
        body = format_cost(row, p.value("warehouse"), p.value("city"))
        if access.warehouses is not None and not p.value("warehouse"):
            body = body.replace("across all origins", "across permitted origins")
    elif p.metric == "reliability":
        condition = "late_seconds=0"
        criterion = "by the promised date"
        args = ()
        if p.seconds is not None:
            condition = f"transit_seconds {p.deadline_op} %s"
            args = (p.seconds,)
            word = "within" if p.deadline_op == "<=" else "under"
            criterion = f"{word} {p.seconds / 3600:g} hours of dispatch"
        rows = run(
            f""", results AS (SELECT carrier, {condition} AS met FROM eligible)
            SELECT carrier,count(*) AS n,count(*) FILTER (WHERE met) AS hits,avg(met::int) AS rate
            FROM results GROUP BY carrier ORDER BY count(*)>=10 DESC,rate DESC,n DESC,carrier""",
            args,
        )
        if any(not 0 <= r["hits"] <= r["n"] or not 0 <= r["rate"] <= 1 for r in rows):
            raise Clarify("Carrier rates could not be verified.")
        body = format_reliability(rows, p.value("warehouse"), p.value("city"), criterion)
    else:
        body = summary(run, p)
    return body + "\n\n" + scope(p, access)
