"""
Clear failures for bad input and unhelpful model output.

Before this fix the API answered 500 for a model reply it could not parse,
saved an event for an empty paste, and answered 409 for an action id that does
not exist. Each check below pins one of those user-facing answers.

Run it the way CI does, from the operations_nerd folder:

    python tests/test_clear_errors.py

Plain script, no pytest: the suite is scripts, and CI runs every test_*.py in
its own process with `python <file>`.
"""

import json
import os
import sys
import tempfile
from contextlib import contextmanager

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient

from db import db as d
import pipeline.service as pipeline_service
from main import app

BUSINESS = dict(
    name="Riverbend Realty",
    industry_pack="realestate",
    pack_version="0.1.0",
    settings={"office_hours": "9-6"},
)
SOURCE = "inbound_email"
BODY = "Hi, is the condo at 5th and Main still available?"

_original_get_conn = d.get_conn
_original_call_llm = pipeline_service.call_llm


@contextmanager
def fresh_app():
    """A throwaway database wired into the same module the routes use."""
    folder = tempfile.mkdtemp(prefix="clear-errors-")
    db_path = os.path.join(folder, "test.db")
    d.init_db(db_path=db_path, reset=True)

    @contextmanager
    def conn():
        with _original_get_conn(db_path) as c:
            yield c

    d.get_conn = conn
    try:
        yield TestClient(app), conn
    finally:
        d.get_conn = _original_get_conn


@contextmanager
def model_replies(*replies):
    """Replace the model call. A single string is returned for every call."""
    queue = list(replies)

    def fake(prompt, response_schema=None):
        if len(queue) == 1:
            return queue[0]
        return queue.pop(0)

    pipeline_service.call_llm = fake
    try:
        yield
    finally:
        pipeline_service.call_llm = _original_call_llm


def business(conn) -> int:
    with conn() as c:
        return d.create_business(c, **BUSINESS)


def count(conn, table) -> int:
    with conn() as c:
        return c.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]


def extraction(action_type="send_availability_reply"):
    return json.dumps({
        "intent": "availability_check",
        "listing_ref": "5th and Main",
        "urgency": "low",
        "action_type": action_type,
    })


CHECKS = []


def check(fn):
    CHECKS.append(fn)
    return fn


@check
def empty_body_is_rejected():
    with fresh_app() as (client, conn):
        bid = business(conn)
        r = client.post("/events", json={"business_id": bid, "source": SOURCE, "raw_content": ""})
        assert r.status_code == 422, f"expected 422, got {r.status_code}"
        assert "empty" in r.json()["detail"].lower(), r.json()["detail"]


@check
def whitespace_body_is_rejected():
    with fresh_app() as (client, conn):
        bid = business(conn)
        r = client.post("/events", json={"business_id": bid, "source": SOURCE, "raw_content": "  \n\t "})
        assert r.status_code == 422, f"expected 422, got {r.status_code}"


@check
def rejected_body_saves_no_event():
    with fresh_app() as (client, conn):
        bid = business(conn)
        client.post("/events", json={"business_id": bid, "source": SOURCE, "raw_content": "   "})
        assert count(conn, "events") == 0


@check
def rejected_body_spends_no_model_call():
    with fresh_app() as (client, conn):
        bid = business(conn)

        def boom(*args, **kwargs):
            raise AssertionError("the pipeline should not call the model for an empty body")

        pipeline_service.call_llm = boom
        try:
            r = client.post("/events", json={"business_id": bid, "source": SOURCE, "raw_content": " "})
            assert r.status_code == 422, f"expected 422, got {r.status_code}"
        finally:
            pipeline_service.call_llm = _original_call_llm


@check
def unknown_business_is_404():
    with fresh_app() as (client, _conn):
        r = client.post("/events", json={"business_id": 999, "source": SOURCE, "raw_content": BODY})
        assert r.status_code == 404, f"expected 404, got {r.status_code}"


@check
def unknown_source_is_422_and_saves_nothing():
    with fresh_app() as (client, conn):
        bid = business(conn)
        r = client.post("/events", json={"business_id": bid, "source": "carrier_pigeon", "raw_content": BODY})
        assert r.status_code == 422, f"expected 422, got {r.status_code}"
        assert count(conn, "events") == 0


@check
def unparseable_model_reply_is_422_not_500():
    with fresh_app() as (client, conn), model_replies("I think this is a showing request!"):
        bid = business(conn)
        r = client.post("/events", json={"business_id": bid, "source": SOURCE, "raw_content": BODY})
        assert r.status_code == 422, f"expected 422, got {r.status_code}"
        assert "not valid JSON" in r.json()["detail"], r.json()["detail"]
        assert count(conn, "drafted_actions") == 0


@check
def model_reply_that_is_not_an_object_is_422():
    with fresh_app() as (client, conn), model_replies('["availability_check"]'):
        bid = business(conn)
        r = client.post("/events", json={"business_id": bid, "source": SOURCE, "raw_content": BODY})
        assert r.status_code == 422, f"expected 422, got {r.status_code}"
        assert count(conn, "drafted_actions") == 0


@check
def missing_action_type_is_422():
    with fresh_app() as (client, conn), model_replies('{"intent": "availability_check"}'):
        bid = business(conn)
        r = client.post("/events", json={"business_id": bid, "source": SOURCE, "raw_content": BODY})
        assert r.status_code == 422, f"expected 422, got {r.status_code}"
        assert "action_type" in r.json()["detail"], r.json()["detail"]
        assert count(conn, "drafted_actions") == 0


@check
def action_type_outside_the_pack_vocabulary_is_422():
    with fresh_app() as (client, conn), model_replies(extraction("Check Property Availability")):
        bid = business(conn)
        r = client.post("/events", json={"business_id": bid, "source": SOURCE, "raw_content": BODY})
        assert r.status_code == 422, f"expected 422, got {r.status_code}"
        assert "send_availability_reply" in r.json()["detail"], r.json()["detail"]
        assert count(conn, "drafted_actions") == 0


@check
def a_good_event_still_drafts_and_waits_for_approval():
    replies = (extraction(), "Yes, 5th and Main is still available. Would Saturday suit a showing?")
    with fresh_app() as (client, conn), model_replies(*replies):
        bid = business(conn)
        r = client.post("/events", json={"business_id": bid, "source": SOURCE, "raw_content": BODY})
        assert r.status_code == 200, f"expected 200, got {r.status_code}"
        assert r.json()["drafted_action"]["status"] == "pending_approval", r.json()
        assert count(conn, "drafted_actions") == 1


@check
def pending_actions_for_unknown_business_is_404():
    with fresh_app() as (client, _conn):
        r = client.get("/businesses/999/pending-actions")
        assert r.status_code == 404, f"expected 404, got {r.status_code}"


@check
def pending_actions_for_a_real_business_is_still_200():
    with fresh_app() as (client, conn):
        bid = business(conn)
        r = client.get(f"/businesses/{bid}/pending-actions")
        assert r.status_code == 200, f"expected 200, got {r.status_code}"
        assert r.json() == [], r.json()


@check
def approve_unknown_action_is_404():
    with fresh_app() as (client, _conn):
        r = client.post("/drafted-actions/999/approve")
        assert r.status_code == 404, f"expected 404, got {r.status_code}"


@check
def reject_unknown_action_is_404():
    with fresh_app() as (client, _conn):
        r = client.post("/drafted-actions/999/reject")
        assert r.status_code == 404, f"expected 404, got {r.status_code}"


@check
def approving_twice_is_still_409():
    replies = (extraction(), "Yes, still available.")
    with fresh_app() as (client, conn), model_replies(*replies):
        bid = business(conn)
        created = client.post(
            "/events", json={"business_id": bid, "source": SOURCE, "raw_content": BODY}
        ).json()
        action_id = created["drafted_action"]["id"]
        first = client.post(f"/drafted-actions/{action_id}/approve")
        second = client.post(f"/drafted-actions/{action_id}/approve")
        assert first.status_code == 200, f"expected 200, got {first.status_code}"
        assert first.json()["status"] == "sent", first.json()
        assert second.status_code == 409, f"expected 409, got {second.status_code}"


def main() -> int:
    failed = []
    for fn in CHECKS:
        try:
            fn()
            print(f"ok    {fn.__name__}")
        except Exception as error:  # noqa: BLE001 - report and keep going
            failed.append(fn.__name__)
            print(f"FAIL  {fn.__name__}: {error}")
    print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed")
    if failed:
        print("failed: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
