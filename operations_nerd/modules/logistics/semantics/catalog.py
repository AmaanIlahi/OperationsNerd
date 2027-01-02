"""Versioned parcel definitions. SQL identifiers are selected exclusively from this catalog."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..parcel_reports import Clarify

VERSION = "logistics.v1"
DIMENSIONS = ("warehouse", "city", "customer", "shipper", "carrier")
FIELDS = {k: ("destination" if k == "city" else k) for k in DIMENSIONS}
# base column, number of base units per display unit, display unit, noun
QUANTITIES = {
    "weight": ("grams", 1000, "kg", "weight"),
    "volume": ("cm3", 1000, "L", "volume"),
    "transit": ("transit_seconds", 3600, "hours", "transit time"),
    "freight": ("freight_centavos", 100, "BRL", "freight"),
}
OPERATORS = {"=", ">", "<", ">=", "<="}
AGGREGATES = {"avg": "Mean", "sum": "Total", "min": "Minimum", "max": "Maximum", "median": "Median"}
DELIVERY = frozenset(DIMENSIONS) | {"weight", "volume", "transit", "status"}
LEDGER = frozenset({"warehouse"})


@dataclass(frozen=True)
class Definition:
    days: int
    required: tuple[str, ...]
    filters: frozenset[str]
    groups: frozenset[str] = frozenset()


REPORTS = {
    "delay": Definition(30, ("party",), DELIVERY - {"status"}),
    "flow": Definition(30, ("warehouse",), LEDGER),
    "reliability": Definition(182, ("warehouse", "city"), DELIVERY - {"status", "transit", "carrier"}),
    "cost": Definition(182, ("city", "mass", "size"), frozenset({"warehouse", "city"})),
}
SUMMARY = Definition(182, (), DELIVERY, frozenset(DIMENSIONS))
MOVEMENT = Definition(182, (), LEDGER, LEDGER)


@dataclass(frozen=True)
class Access:
    # None is the unrestricted demo owner. An empty set grants no access.
    warehouses: frozenset[str] | None = None
    measures: frozenset[str] = frozenset(REPORTS) | frozenset(AGGREGATES) | {"distinct", "count"}


@dataclass(frozen=True)
class Condition:
    field: str
    operator: str
    value: str | Decimal | int


@dataclass(frozen=True)
class Plan:
    metric: str
    start: date
    end: date
    filters: tuple[Condition, ...]
    event: str = "delivery"
    target: str = ""
    group: str = ""
    order: str = ""
    party: str = ""
    seconds: Decimal | None = None
    deadline_op: str = "<="
    mass: Decimal | None = None
    size: Decimal | None = None

    @property
    def definition(self):
        return REPORTS.get(self.metric, SUMMARY if self.event == "delivery" else MOVEMENT)

    def value(self, key):
        return next((f.value for f in self.filters if f.field == key), None)

    def missing(self):
        for key in self.definition.required:
            if key == "party":
                if not self.value(self.party):
                    return self.party or "party"
            elif not (self.value(key) or getattr(self, key, None)):
                return key
        return ""

    def validate(self, access):
        if (
            self.metric not in Access().measures
            or self.metric not in access.measures
            or access.warehouses == frozenset()
        ):
            raise Clarify("This report is outside your permitted scope.")
        if self.event not in ("delivery", "receipt", "shipment", "flow") or self.start > self.end:
            raise Clarify("Check the event and date range.")
        if self.event != "delivery" and self.metric not in ("flow", "count"):
            raise Clarify("The movement ledger supports warehouse counts and dates only.")
        if (self.event == "flow") != (self.metric == "flow"):
            raise Clarify("Choose warehouse activity or deliveries.")
        if self.group and self.group not in self.definition.groups:
            raise Clarify("I can’t group this measure by that field.")
        if self.order and (not self.group or self.order not in ("asc", "desc")):
            raise Clarify("Which group should I rank?")
        if self.metric == "distinct":
            if self.target not in DIMENSIONS or self.target == self.group:
                raise Clarify("Which unique entity should I count, and which should label each row?")
        elif self.metric in AGGREGATES:
            if self.target not in QUANTITIES:
                raise Clarify("Which measurement should I use?")
        elif self.target:
            raise Clarify("Please specify a single measure.")
        if self.metric == "delay" and self.party not in ("", "customer", "shipper"):
            raise Clarify("Choose a customer or shipper for delay.")
        for f in self.filters:
            if f.field not in self.definition.filters:
                raise Clarify(f"I can’t apply the {f.field} filter to this {self.event} report.")
            if f.operator not in OPERATORS or (f.field not in QUANTITIES and f.operator != "="):
                raise Clarify("I can’t verify the comparison.")
            if (
                f.field == "warehouse"
                and access.warehouses is not None
                and f.value not in access.warehouses
            ):
                raise Clarify("That warehouse is unavailable.")
        if self.seconds is not None and (
            self.metric != "reliability" or self.deadline_op not in ("<", "<=")
        ):
            raise Clarify("I can’t apply this transit target to that report.")
        if (self.mass or self.size) and self.metric != "cost":
            raise Clarify("Specify a comparison for the weight or volume.")
        return self
