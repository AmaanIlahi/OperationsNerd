"""Model-owned interpretation. Compile only closed catalog choices with grounded values.

This module never calls the rule-based interpreter. Literal discovery inventories
authorized strings and physical quantities without choosing their business meaning.
"""

from dataclasses import dataclass, replace
from time import monotonic
from uuid import uuid4
from datetime import date, timedelta
from decimal import Decimal
import re
from typing import Annotated

from pydantic import Field
from ..http_models import Input
from ..parcel_reports import Clarify, normalize
from .execute import catalog, execute
from .edits import apply_discard, removable
from . import NEED, log
from .catalog import VERSION, Access, Condition, Plan, DIMENSIONS, AGGREGATES, QUANTITIES, REPORTS

MEASURES = {
    "customer_delay": ("delay", "delivery", "customer"),
    "shipper_delay": ("delay", "delivery", "shipper"),
    "warehouse_flow": ("flow", "flow", ""),
    "freight_quote": ("cost", "delivery", ""),
    "carrier_reliability": ("reliability", "delivery", ""),
    "count_deliveries": ("count", "delivery", ""),
    "count_dispatches": ("count", "shipment", ""),
    "count_receipts": ("count", "receipt", ""),
    **{"distinct_" + x: ("distinct", "delivery", x) for x in DIMENSIONS},
    **{op + "_" + x: (op, "delivery", x) for op in AGGREGATES for x in QUANTITIES},
}
# Literal unit conversions, independent of comparison, measure and event.
UNITS = {}
for field, scale, words in [
    ("weight", 1000, "kg kilogram kilograms"),
    ("weight", 1, "g gram grams"),
    ("volume", 1000, "l liter liters litre litres"),
    ("volume", 1, "cm3 cm³ cm^3"),
    ("volume", 1000000, "m3 m³ m^3"),
    ("transit", 3600, "h hr hrs hour hours"),
    ("transit", 86400, "day days"),
    ("week", 7, "week weeks"),
    ("month", 1, "month months"),
]:
    for word in words.split():
        UNITS[word] = (field, scale)

LITERAL = re.compile(
    r"(?<![\w.+-])(?:(?P<day>\d{4}-\d\d-\d\d)\b|(?P<num>\d+(?:\.\d+)?|\.\d+)\s*(?P<unit>"
    + "|".join(map(re.escape, sorted(UNITS, key=len, reverse=True)))
    + r")\b)"
)

Key = Annotated[str, Field(min_length=1, max_length=120)]


class Selection(Input):
    measure: Key
    group_by: Key = "none"
    rank: Key = "none"
    calendar: Key = "default"
    status: Key = "all"
    matching: Key = "include"
    bindings: dict[Key, Key] = Field(default_factory=dict, max_length=12)
    discard: list[Key] = Field(default_factory=list, max_length=12)


class PlannedTurn(Input):
    question: str = Field(min_length=1, max_length=1000)
    selection: Selection


class PlanningRequest(Input):
    question: str = Field(min_length=1, max_length=1000)
    previous: list[PlannedTurn] = Field(default_factory=list, max_length=5)
    selection: Selection | None = None
    validate_only: bool = False


def check(
    condition,
    reason="I couldn’t verify every requested condition. Please clarify the measure and filters.",
):
    if not condition:
        raise Clarify(reason)


def months(through, n):
    check(1 <= n <= 6)
    first = (through + timedelta(days=1)).replace(day=1)
    last = first - timedelta(days=1)
    for _ in range(n):
        first = (first - timedelta(days=1)).replace(day=1)
    return first, last


def rolling(through, n):
    check(1 <= n <= 182)
    return through - timedelta(days=n - 1), through


def choices(values):
    return {"type": "string", "enum": list(values)}


def closed(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


@dataclass
class Offer:
    measures: list
    bindings: dict
    periods: dict
    unbound: bool
    prior: Plan | None = None

    def outcomes(self):
        # Units describe the requested result, irrespective of input filters.
        units = {
            "delay": "late hours and fraction of transit time",
            "cost": "freight charge",
            "reliability": "carrier performance",
            "count": "count",
            "distinct": "count",
            "flow": "count",
        }
        quantities = {
            "freight": "freight charge",
            "transit": "transit duration",
            "weight": "weight",
            "volume": "volume",
        }
        result = {}
        for key in self.measures:
            if key == "refine":
                result["continue previous request"] = [key]
            elif key in MEASURES:
                op, _, target = MEASURES[key]
                unit = quantities[target] if op in AGGREGATES else units[op]
                result.setdefault(unit, []).append(key)
        return result

    def variants(self):
        yield closed({"measure": choices(["unsupported"])})
        slots = self.bindings
        if self.unbound or not all(slots.values()):
            return
        # Keep the structured vocabulary consistent with each measure's input
        # contract. Incompatible entity roles and quote bounds are never offered.
        parties = {
            value.field
            for slot in slots.values()
            for value in slot.values()
            if isinstance(value, Condition) and value.field in ("shipper", "customer")
        }
        # Equality filters already fix a dimension to one value. Grouping
        # or ranking by that same constant cannot produce a breakdown.
        constants = {
            value.field
            for slot in slots.values()
            for value in slot.values()
            if isinstance(value, Condition) and value.field in DIMENSIONS
        }
        groups = [key for key in DIMENSIONS if key not in constants]
        kinds = {}
        for key in self.measures:
            if key == "refine":
                kinds.setdefault("refine", []).append(key)
            elif key in MEASURES:
                op, _, role = MEASURES[key]
                if op == "delay" and parties - {role}:
                    continue
                kinds.setdefault(op if op in REPORTS else "summary", []).append(key)
        for kind, keys in kinds.items():
            props = {"measure": choices(keys)}
            prior = self.prior if kind == "refine" else None
            contract = prior.metric if prior else kind
            definition = prior.definition if prior else REPORTS.get(kind)
            if kind in ("summary", "refine"):
                props.update(
                    group_by=choices(["none", *groups]),
                    rank=choices(["none", "highest", "lowest"]),
                    status=choices(["all", "late", "on_time"]),
                )
            allowed = {}
            for token, options in slots.items():
                compatible = {}
                for name, value in options.items():
                    if isinstance(value, Condition):
                        if definition and value.field not in definition.filters:
                            if (
                                contract == "cost"
                                and value.field in ("weight", "volume")
                                and value.operator == "="
                            ):
                                pass
                            elif (
                                contract == "reliability"
                                and value.field == "transit"
                                and value.operator in ("<", "<=")
                            ):
                                pass
                            else:
                                continue
                    compatible[name] = value
                allowed[token] = compatible
            if not all(allowed.values()):
                continue
            # An explicit date range or a lookback-only slot consumes the window.
            fixed = any(
                all(isinstance(v, tuple) for v in options.values()) for options in allowed.values()
            )
            props["calendar"] = choices(["default"] if fixed else self.periods)
            if any(
                isinstance(x, Condition) and x.field in ("weight", "volume")
                for options in allowed.values()
                for x in options.values()
            ):
                props["matching"] = choices(
                    ["include"] if contract == "cost" else ["include", "exclude"]
                )
            if slots:
                props["bindings"] = closed({k: choices(v) for k, v in allowed.items()})
            yield closed(props)

    def schema(self):
        return {"anyOf": list(self.variants()), "x-guidance": {"whitespace_pattern": ""}}

    def message(self, question, previous):
        return dict(
            groups=["none", *DIMENSIONS],
            calendar=list(self.periods),
            bindings={k: list(v) for k, v in self.bindings.items()},
            previous=previous,
            removable=sorted(removable(self.prior)) if self.prior else [],
            question=question,
        )


def offer(question, names, access, through, prior=None):
    text = normalize(question)
    bindings = {}
    aliases = {}
    for dim, values in names.items():
        for value in values:
            aliases.setdefault(normalize(value), set()).add((dim, value))
    # A longer entity name can contain a shorter one. Never resolve ambiguous
    # normalized spellings by the database's incidental iteration order.
    for alias in sorted(aliases, key=len, reverse=True):
        pattern = r"(?<!\w)" + re.escape(alias) + r"(?!\w)"
        if re.search(pattern, text):
            check(len(aliases[alias]) == 1, "Please clarify the ambiguous name.")
            ((dim, name),) = aliases[alias]
            bindings[name] = {dim: Condition(dim, "=", name)}
            text = re.sub(pattern, " ", text)
    periods = {
        "default": None,
        "yesterday": (through, through),
        "last week": rolling(through, 7),
        "last month": months(through, 1),
        "this month": ((through + timedelta(days=1)).replace(day=1), through),
    }
    dates = []
    for literal in LITERAL.finditer(text):
        if literal["day"]:
            dates.append(literal["day"])
            continue
        n, u = literal["num"], literal["unit"]
        check(len(n) <= 15 and len(n.partition(".")[2]) <= 6)
        field, factor = UNITS[u]
        value = Decimal(n) * factor
        token = n + " " + u
        check(token not in bindings, "Please clarify the repeated measurement.")
        bindings[token] = {}
        if field in ("week", "month") or (field == "transit" and factor == 86400):
            if n.isdigit() and 1 <= int(n) <= 182:
                try:
                    span = (
                        months(through, int(n))
                        if field == "month"
                        else rolling(through, int(n) * (7 if field == "week" else 1))
                    )
                    bindings[token]["lookback"] = span
                except Clarify:
                    pass
        if field in QUANTITIES:
            for op, label in [
                (">", "greater_than"),
                (">=", "at_least"),
                ("<", "less_than"),
                ("<=", "at_most"),
                ("=", "equal"),
            ]:
                bindings[token][field + "_" + label] = Condition(field, op, value)
    if dates:
        check(len(dates) <= 2)
        try:
            a, b = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
        except ValueError:
            raise Clarify("Please check the calendar dates.")
        token = " to ".join(dates)
        bindings[token] = {"dates": (a, b)}
        if len(dates) == 1:
            bindings[token]["since"] = (a, through)
    measures = [k for k, (op, _, _) in MEASURES.items() if op in access.measures]
    if prior:
        measures.append("refine")
    # Numeric literals that cannot be tied to a unit or date must never disappear.
    leftover = LITERAL.sub(" ", text)
    unbound = bool(re.search(r"\d", leftover))
    check(len(bindings) <= 12)
    return Offer(measures, bindings, periods, unbound, prior)


def validate_bounds(filters):
    for key in {f.field for f in filters}:
        items = [f for f in filters if f.field == key]
        if len(items) == 1:
            continue
        lower = [f for f in items if f.operator.startswith(">")]
        upper = [f for f in items if f.operator.startswith("<")]
        check(
            len(items) == 2 and len(lower) == len(upper) == 1 and lower[0].value < upper[0].value,
            "I need a single value or one consistent range for each filter.",
        )


class WindowConflict(Clarify):
    """A planned duration overlaps a chosen calendar window."""


def resolve(spec, selection, through, access, previous=None):
    """Decode model-selected semantic roles. No interpretation of user prose here."""
    variant = next(
        (v for v in spec.variants() if selection.measure in v["properties"]["measure"]["enum"]), None
    )
    check(variant and selection.measure != "unsupported")
    fields = variant["properties"]
    if "discard" in selection.model_fields_set:
        check(selection.measure == "refine" and previous is not None and selection.discard)
        cleared = apply_discard(previous, selection, through, access)
        plain = Selection.model_validate(selection.model_dump(exclude_unset=True, exclude={"discard"}))
        if not (
            plain.bindings
            or plain.group_by != "none"
            or plain.rank != "none"
            or plain.calendar != "default"
            or plain.status != "all"
        ):
            # A removal alone still needs the exact catalog contract and cannot skip literals.
            check(not spec.bindings and plain.model_fields_set == set(fields))
            check(all(getattr(plain, key) in rule["enum"] for key, rule in fields.items()))
            return cleared.validate(access)
        return resolve(spec, plain, through, access, cleared)
    check(selection.model_fields_set == set(fields))
    for key, rule in fields.items():
        if key != "bindings":
            check(getattr(selection, key) in rule["enum"])
    check(set(spec.bindings) == set(selection.bindings))
    refine = selection.measure == "refine"
    if refine:
        check(previous is not None)
        plan = previous
    else:
        metric, event, target = MEASURES[selection.measure]
        party = target if metric == "delay" else ""
        days = REPORTS[metric].days if metric in REPORTS else 182
        plan = Plan(
            metric, *rolling(through, days), (), event, party=party, target="" if party else target
        )
    interval = spec.periods[selection.calendar]
    updates = {}
    conditions = []
    for token, role in selection.bindings.items():
        check(role in fields["bindings"]["properties"][token]["enum"])
        value = spec.bindings[token].get(role)
        check(value is not None)
        if isinstance(value, tuple):
            if interval is not None:
                raise WindowConflict(
                    "Choose one window. For a numeric lookback the calendar must be default."
                )
            interval = value
        elif plan.metric == "cost" and value.field in ("weight", "volume"):
            key = "mass" if value.field == "weight" else "size"
            check(
                value.operator == "=" and value.value > 0 and key not in updates,
                "A quote needs one positive weight and volume.",
            )
            updates[key] = value.value
        elif plan.metric == "reliability" and value.field == "transit":
            check(
                value.operator in ("<", "<=") and value.value > 0 and "seconds" not in updates,
                "Use one positive upper bound for transit time.",
            )
            updates.update(seconds=value.value, deadline_op=value.operator)
        else:
            conditions.append(value)
    if selection.matching == "exclude":
        comparators = {">": "<=", ">=": "<", "<": ">=", "<=": ">"}
        bounds = [f for f in conditions if f.field in QUANTITIES]
        check(
            len(bounds) == 1 and bounds[0].operator in comparators,
            "Please specify a single measurement exclusion.",
        )
        conditions = [
            replace(f, operator=comparators[f.operator]) if f == bounds[0] else f for f in conditions
        ]
    if interval:
        start, end = interval
        check(
            through - timedelta(days=181) <= start <= end <= through,
            "Choose dates within the loaded history.",
        )
        updates.update(start=start, end=end)
    if selection.status != "all":
        conditions.append(Condition("status", "=", int(selection.status == "on_time")))
    if selection.group_by != "none":
        updates["group"] = selection.group_by
    if selection.rank != "none":
        updates["order"] = {"highest": "desc", "lowest": "asc"}[selection.rank]
    keys = {f.field for f in conditions}
    if refine:
        check(conditions or updates, "Which detail should change?")
        need = plan.missing()
        check(
            not need or need in keys or need in updates,
            "Please supply the missing detail or ask the full question again.",
        )
        # Replace a whole dimension. Never drop unrelated conditions.
        for field in keys:
            check(
                sum(f.field == field for f in plan.filters) <= 1,
                "Please restate the entire range to change a two-sided bound.",
            )
        conditions = [f for f in plan.filters if f.field not in keys] + conditions
    validate_bounds(conditions)
    if plan.metric == "delay":
        check(
            not ({f.field for f in conditions} & {"customer", "shipper"}) - {plan.party},
            "Choose one customer or shipper for a delay summary.",
        )
    return replace(plan, filters=tuple(conditions), **updates).validate(access)


def describe(plan):
    if plan is None:
        return None
    return dict(
        metric=plan.metric,
        event=plan.event,
        party=plan.party,
        target=plan.target,
        group=plan.group,
        order=plan.order,
        from_date=str(plan.start),
        through=str(plan.end),
        missing=plan.missing(),
        filters=[(f.field, f.operator, str(f.value)) for f in plan.filters],
        weight_grams=str(plan.mass or ""),
        volume_cm3=str(plan.size or ""),
        deadline=plan.deadline_op + str(plan.seconds) + " seconds" if plan.seconds else "",
    )


def model_request(conn, request: PlanningRequest, access: Access):
    start = monotonic()
    audit = dict(id=uuid4().hex, definition=VERSION, mode="model", outcome="error")
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            conn.execute("SET LOCAL TIME ZONE 'America/Sao_Paulo'")
            conn.execute("SET LOCAL statement_timeout='2500ms'")
            row = conn.execute("""SELECT (result->>'through')::date AS through FROM command_requests
                WHERE idempotency_key='parcel-demo-v1' AND operation='demo.parcels'""").fetchone()
            check(row, "Load the local parcel demo before asking for reports.")
            through = row["through"]
            names = catalog(conn, access)
            previous = None
            for turn in request.previous:
                spec = offer(turn.question, names, access, through, previous)
                previous = resolve(spec, turn.selection, through, access, previous)
            spec = offer(request.question, names, access, through, previous)
            if request.selection is None:
                audit["outcome"] = "offered"
                return dict(
                    outcomes=spec.outcomes(),
                    schema=spec.schema(),
                    input=spec.message(request.question, describe(previous)),
                )
            try:
                plan = resolve(spec, request.selection, through, access, previous)
            except Clarify as exc:
                if not request.validate_only:
                    raise
                audit["outcome"] = "incompatible"
                # Only a calendar collision can be retried. Neither an unavailable
                # operation nor a denied condition can switch the population.
                return dict(
                    verified=False, answer=str(exc), incompatible=isinstance(exc, WindowConflict)
                )
            if request.validate_only:
                audit["outcome"] = "review"
                return dict(resolved=describe(plan))
            route = "report" if plan.metric in REPORTS else "aggregate"
            audit.update(
                metric=plan.metric,
                event=plan.event,
                route=route,
                fields=[(f.field, f.operator) for f in plan.filters],
            )
            if plan.missing():
                audit["outcome"] = "missing"
                return dict(verified=False, answer=NEED[plan.missing()], pending=True)
            answer = execute(conn, plan, access, audit)
            audit["outcome"] = "verified"
            return dict(verified=True, route=route, decision="model", answer=answer)
    except Clarify as exc:
        audit["outcome"] = "clarify"
        return dict(verified=False, answer=str(exc))
    finally:
        audit["ms"] = round(1000 * (monotonic() - start))
        log.info("parcel decision %s", audit)
