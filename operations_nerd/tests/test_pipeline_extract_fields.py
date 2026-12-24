"""Extract-field validation tests with a mocked LLM.

The extraction schema declares every extract_field required and a string,
but a model can ignore it. A missing or non-string field must raise
PipelineError (not a 500 from draft rendering) and must leave the event
unprocessed with no drafted action, so it can be retried cleanly. A
drafting failure must likewise leave the event unprocessed.
"""

import sys
import os
import json
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from db import db as d
from packs.loader import load_pack
from pipeline.service import PipelineError, process_event

GOOD = {"intent": "availability_check", "listing_ref": "5th and Main",
        "urgency": "high", "action_type": "send_availability_reply"}


def run(extraction, draft="Yes, still available!"):
    d.init_db(reset=True)
    pack = load_pack("realestate")

    def fake(prompt, response_schema=None):
        if response_schema is not None:
            return json.dumps(extraction)
        if isinstance(draft, Exception):
            raise draft
        return draft

    with d.get_conn() as conn:
        bid = d.create_business(conn, "Riverbend Realty", "realestate", "0.1.0",
                                settings={"office_hours": "9-6"})
        eid = d.create_event(conn, bid, source="inbound_email",
                             raw_content="Is the condo available?")
        with patch("pipeline.service.call_llm", side_effect=fake):
            try:
                result = process_event(conn, pack, eid)
            except Exception as e:  # noqa: BLE001 - inspected by caller
                result = e
        event = d.get_event(conn, eid)
        drafts = d.list_drafted_actions(conn, bid)
    return result, event, drafts


print("Testing missing extract_field...")
bad = {k: v for k, v in GOOD.items() if k != "listing_ref"}
result, event, drafts = run(bad)
assert isinstance(result, PipelineError), f"expected PipelineError, got {result!r}"
assert not event["processed"] and drafts == []
print("  OK:", result)

print("Testing non-string extract_field...")
result, event, drafts = run({**GOOD, "urgency": 3})
assert isinstance(result, PipelineError), f"expected PipelineError, got {result!r}"
assert not event["processed"] and drafts == []
print("  OK:", result)

print("Testing drafting failure leaves event unprocessed...")
result, event, drafts = run(GOOD, draft=RuntimeError("llm down"))
assert isinstance(result, RuntimeError), f"expected RuntimeError, got {result!r}"
assert not event["processed"] and drafts == []
print("  OK:", result)

print("Testing happy path unchanged...")
result, event, drafts = run(GOOD)
assert result["action_type"] == "send_availability_reply", result
assert event["processed"] == 1 and len(drafts) == 1
print("  OK:", result["action_type"])

print("\nAll extract_fields tests passed.")
