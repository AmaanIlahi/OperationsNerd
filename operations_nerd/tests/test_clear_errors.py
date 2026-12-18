"""
Clear failures for bad input and unhelpful model output.

Before this file's fixes the API answered 500 for a model reply it could not
parse, saved an event for an empty paste, and answered 409 for an action id
that does not exist. Each test below pins one of those user-facing answers.
"""

import os
import sys
from contextlib import contextmanager

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

from db import db as d  # noqa: E402
from main import app  # noqa: E402
import pipeline.service as pipeline_service  # noqa: E402

BUSINESS = dict(
    name="Riverbend Realty",
    industry_pack="realestate",
    pack_version="0.1.0",
    settings={"office_hours": "9-6"},
)
VALID_SOURCE = "inbound_email"
VALID_BODY = "Hi, is the condo at 5th and Main still available?"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """A throwaway database wired into the same module the routes use."""
    db_path = str(tmp_path / "test.db")
    d.init_db(db_path=db_path, reset=True)

    original = d.get_conn

    @contextmanager
    def conn():
        with original(db_path) as c:
            yield c

    monkeypatch.setattr(d, "get_conn", conn)
    return {"db_path": db_path, "conn": conn}


@pytest.fixture()
def client(env):
    return TestClient(app)


def _business(env) -> int:
    with env["conn"]() as c:
        return d.create_business(c, **BUSINESS)


def _events(env) -> list:
    with env["conn"]() as c:
        row = c.execute("SELECT COUNT(*) AS n FROM events").fetchone()
        return row["n"]


def _actions(env) -> list:
    with env["conn"]() as c:
        rows = c.execute("SELECT * FROM drafted_actions").fetchall()
        return [dict(r) for r in rows]


def _extraction(intent="availability_check", action_type="send_availability_reply"):
    import json

    return json.dumps({"intent": intent, "listing_ref": "5th and Main", "urgency": "low",
                       "action_type": action_type})


def test_empty_body_is_rejected(client, env):
    business_id = _business(env)
    r = client.post("/events", json={"business_id": business_id, "source": VALID_SOURCE, "raw_content": ""})
    assert r.status_code == 422
    assert "empty" in r.json()["detail"].lower()


def test_whitespace_only_body_is_rejected(client, env):
    business_id = _business(env)
    r = client.post("/events", json={"business_id": business_id, "source": VALID_SOURCE, "raw_content": "  \n\t  "})
    assert r.status_code == 422


def test_rejected_body_saves_no_event(client, env):
    business_id = _business(env)
    client.post("/events", json={"business_id": business_id, "source": VALID_SOURCE, "raw_content": "   "})
    assert _events(env) == 0


def test_rejected_body_spends_no_model_call(client, env, monkeypatch):
    business_id = _business(env)

    def boom(*a, **k):
        raise AssertionError("the pipeline should not call the model for an empty body")

    monkeypatch.setattr(pipeline_service, "call_llm", boom)
    r = client.post("/events", json={"business_id": business_id, "source": VALID_SOURCE, "raw_content": " "})
    assert r.status_code == 422


def test_unknown_business_is_404(client):
    r = client.post("/events", json={"business_id": 999, "source": VALID_SOURCE, "raw_content": VALID_BODY})
    assert r.status_code == 404


def test_unknown_source_is_422_and_saves_nothing(client, env):
    business_id = _business(env)
    r = client.post("/events", json={"business_id": business_id, "source": "carrier_pigeon", "raw_content": VALID_BODY})
    assert r.status_code == 422
    assert _events(env) == 0


def test_unparseable_model_reply_is_422_not_500(client, env, monkeypatch):
    business_id = _business(env)
    monkeypatch.setattr(pipeline_service, "call_llm", lambda *a, **k: "I think this is a showing request!")
    r = client.post("/events", json={"business_id": business_id, "source": VALID_SOURCE, "raw_content": VALID_BODY})
    assert r.status_code == 422
    assert "not valid JSON" in r.json()["detail"]
    assert _actions(env) == []


def test_model_reply_that_is_not_an_object_is_422(client, env, monkeypatch):
    business_id = _business(env)
    monkeypatch.setattr(pipeline_service, "call_llm", lambda *a, **k: '["availability_check"]')
    r = client.post("/events", json={"business_id": business_id, "source": VALID_SOURCE, "raw_content": VALID_BODY})
    assert r.status_code == 422
    assert _actions(env) == []


def test_missing_action_type_is_422(client, env, monkeypatch):
    business_id = _business(env)
    monkeypatch.setattr(pipeline_service, "call_llm", lambda *a, **k: '{"intent": "availability_check"}')
    r = client.post("/events", json={"business_id": business_id, "source": VALID_SOURCE, "raw_content": VALID_BODY})
    assert r.status_code == 422
    assert "action_type" in r.json()["detail"]
    assert _actions(env) == []


def test_action_type_outside_the_pack_vocabulary_is_422(client, env, monkeypatch):
    business_id = _business(env)
    monkeypatch.setattr(
        pipeline_service, "call_llm",
        lambda *a, **k: _extraction(action_type="Check Property Availability"),
    )
    r = client.post("/events", json={"business_id": business_id, "source": VALID_SOURCE, "raw_content": VALID_BODY})
    assert r.status_code == 422
    assert "send_availability_reply" in r.json()["detail"]
    assert _actions(env) == []


def test_a_good_event_still_drafts_and_waits_for_approval(client, env, monkeypatch):
    business_id = _business(env)
    replies = iter([_extraction(), "Yes, 5th and Main is still available. Would Saturday suit a showing?"])
    monkeypatch.setattr(pipeline_service, "call_llm", lambda *a, **k: next(replies))
    r = client.post("/events", json={"business_id": business_id, "source": VALID_SOURCE, "raw_content": VALID_BODY})
    assert r.status_code == 200
    body = r.json()
    assert body["drafted_action"]["status"] == "pending_approval"
    assert len(_actions(env)) == 1


def test_pending_actions_for_unknown_business_is_404(client):
    r = client.get("/businesses/999/pending-actions")
    assert r.status_code == 404


def test_pending_actions_for_a_real_business_is_still_200(client, env):
    business_id = _business(env)
    r = client.get(f"/businesses/{business_id}/pending-actions")
    assert r.status_code == 200
    assert r.json() == []


def test_approve_unknown_action_is_404(client):
    r = client.post("/drafted-actions/999/approve")
    assert r.status_code == 404


def test_reject_unknown_action_is_404(client):
    r = client.post("/drafted-actions/999/reject")
    assert r.status_code == 404


def test_approving_twice_is_still_409(client, env, monkeypatch):
    business_id = _business(env)
    replies = iter([_extraction(), "Yes, still available."])
    monkeypatch.setattr(pipeline_service, "call_llm", lambda *a, **k: next(replies))
    created = client.post("/events", json={"business_id": business_id, "source": VALID_SOURCE,
                                           "raw_content": VALID_BODY}).json()
    action_id = created["drafted_action"]["id"]
    first = client.post(f"/drafted-actions/{action_id}/approve")
    second = client.post(f"/drafted-actions/{action_id}/approve")
    assert first.status_code == 200
    assert first.json()["status"] == "sent"
    assert second.status_code == 409


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
