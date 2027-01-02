"""Explicit removals from a reauthorized analytical scope. No access policy lives in the patch."""

from dataclasses import replace
from datetime import timedelta

from ..parcel_reports import Clarify


def removable(plan):
    """Use the same capability list for both the model and the compiler."""
    if plan.missing():
        return set()
    available = {c.field for c in plan.filters} - set(plan.definition.required) - {plan.party}
    available.add("period")
    if plan.group:
        available.add("group")
    if plan.order:
        available.add("rank")
    if plan.seconds:
        available.add("deadline")
    return available


def apply_discard(plan, selection, through, access):
    plan.validate(access)
    fields = set(selection.discard)
    available = removable(plan)
    changed = set()
    if selection.calendar != "default":
        changed.add("period")
    if selection.group_by != "none":
        changed.add("group")
    if selection.status != "all":
        changed.add("status")
    if selection.rank != "none":
        changed.add("rank")
    for role in selection.bindings.values():
        field = role.partition("_")[0]
        if role in ("lookback", "dates", "since"):
            field = "period"
        if field == "transit" and plan.metric == "reliability":
            field = "deadline"
        changed.add(field)
    if (
        plan.missing()
        or len(fields) != len(selection.discard)
        or not fields <= available
        or fields & changed
    ):
        raise Clarify("Specify only optional conditions to clear. Supply required inputs first.")
    updates = {"filters": tuple(c for c in plan.filters if c.field not in fields)}
    if "period" in fields:
        updates.update(start=through - timedelta(days=plan.definition.days - 1), end=through)
    if "deadline" in fields:
        updates.update(seconds=None, deadline_op="<=")
    if "group" in fields:
        updates["group"] = ""
    if "rank" in fields:
        updates["order"] = ""
    return replace(plan, **updates).validate(access)
