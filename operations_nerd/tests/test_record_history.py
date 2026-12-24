"""
Record history: GET /api/businesses/{id}/records/{entity}/{record_id}/history

Every create, update and delete appends a row, in the same transaction as the
write it describes. The history outlives the record, which is the case an audit
trail exists for. Runs like the other tests:
python tests/test_record_history.py from operations_nerd/.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

os.environ["LLM_PROVIDER"] = "stub"
from fastapi.testclient import TestClient
from db import db as d
from main import app
from agentic import chat
from agentic.anthropic_llm import LLMResult

os.environ["SIGNUP_INVITE_CODE"] = "let-me-in"
os.environ["RATE_LIMIT_ENABLED"] = "0"
d.init_db(reset=True)

PASSWORD = "correct horse battery"
_counter = [0]


class StubLLM:
    def __init__(self):
        self.ops = []

    def __call__(self, system, messages, schema):
        return LLMResult(json.dumps({"reply": "ok", "operations": self.ops}), "stub", 1, 1, 1)


STUB = StubLLM()
chat.run_llm = STUB


def new_account() -> TestClient:
    _counter[0] += 1
    client = TestClient(app)
    r = client.post("/api/auth/signup", json={
        "email": f"history{_counter[0]}@example.com", "password": PASSWORD, "invite_code": "let-me-in"})
    assert r.status_code == 201, r.text
    return client


def apply_ops(client, bid, ops) -> dict:
    STUB.ops = ops
    r = client.post(f"/api/businesses/{bid}/chat", json={"messages": [{"role": "user", "content": "change"}]})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["status"] == "pending", p
    r = client.post(f"/api/proposals/{p['proposal_id']}/approve")
    assert r.status_code == 200, r.text
    return r.json()


def setup():
    """Member --Home--> Location, so a link key is in play alongside fields."""
    client = new_account()
    r = client.post("/api/businesses", json={"name": "History Biz"})
    assert r.status_code == 201, r.text
    bid = r.json()["id"]
    apply_ops(client, bid, [
        {"op": "create_entity_type", "label": "Member", "ref": "member"},
        {"op": "create_entity_type", "label": "Location", "ref": "loc"},
        {"op": "add_field", "entity": "member", "label": "Name", "type": "text"},
        {"op": "add_field", "entity": "member", "label": "Email", "type": "text"},
        {"op": "add_field", "entity": "loc", "label": "City", "type": "text"},
        {"op": "add_link", "label": "Home", "from": "member", "to": "loc", "cardinality": "many_to_one"},
    ])
    spec = client.get(f"/api/businesses/{bid}").json()["spec"]
    member = next(e["key"] for e in spec["entities"] if e["label"] == "Member")
    loc = next(e["key"] for e in spec["entities"] if e["label"] == "Location")
    home = next(l["key"] for l in spec["links"] if l["label"] == "Home")
    name = next(f["key"] for f in next(e for e in spec["entities"] if e["key"] == member)["fields"] if f["label"] == "Name")
    email = next(f["key"] for f in next(e for e in spec["entities"] if e["key"] == member)["fields"] if f["label"] == "Email")
    city = next(f["key"] for f in next(e for e in spec["entities"] if e["key"] == loc)["fields"] if f["label"] == "City")
    return client, bid, member, loc, home, name, email, city


def add(client, bid, entity_key, values):
    r = client.post(f"/api/businesses/{bid}/records/{entity_key}", json={"values": values})
    assert r.status_code == 201, r.text
    return r.json()


def history(client, bid, entity_key, record_id):
    return client.get(f"/api/businesses/{bid}/records/{entity_key}/{record_id}/history")


def actions(body):
    return [e["action"] for e in body["events"]]


# ---------- what gets recorded ----------

def test_creating_a_record_is_recorded():
    c, bid, member, loc, home, name, email, city = setup()
    rec = add(c, bid, member, {name: "Asha"})
    body = history(c, bid, member, rec["id"]).json()
    assert actions(body) == ["created"]
    assert body["exists"] is True and body["deleted"] is False


def test_the_create_event_names_the_fields_that_were_set():
    c, bid, member, loc, home, name, email, city = setup()
    rec = add(c, bid, member, {name: "Asha", email: "asha@example.com"})
    event = history(c, bid, member, rec["id"]).json()["events"][0]
    assert sorted(f["label"] for f in event["changed"]) == ["Email", "Name"]
    assert all(f["key"] for f in event["changed"])


def test_an_update_records_only_what_changed():
    c, bid, member, loc, home, name, email, city = setup()
    rec = add(c, bid, member, {name: "Asha", email: "asha@example.com"})
    c.patch(f"/api/businesses/{bid}/records/{member}/{rec['id']}", json={"values": {email: "new@example.com"}})
    body = history(c, bid, member, rec["id"]).json()
    assert actions(body) == ["created", "updated"]
    assert [f["label"] for f in body["events"][1]["changed"]] == ["Email"]


def test_an_update_that_changes_nothing_records_nothing():
    c, bid, member, loc, home, name, email, city = setup()
    rec = add(c, bid, member, {name: "Asha"})
    c.patch(f"/api/businesses/{bid}/records/{member}/{rec['id']}", json={"values": {name: "Asha"}})
    assert actions(history(c, bid, member, rec["id"]).json()) == ["created"]


def test_a_link_change_is_recorded_with_the_link_label():
    c, bid, member, loc, home, name, email, city = setup()
    place = add(c, bid, loc, {city: "Jaipur"})
    rec = add(c, bid, member, {name: "Asha"})
    c.patch(f"/api/businesses/{bid}/records/{member}/{rec['id']}", json={"values": {home: place["id"]}})
    event = history(c, bid, member, rec["id"]).json()["events"][-1]
    assert event["action"] == "updated"
    assert [f["label"] for f in event["changed"]] == ["Home"]


def test_a_rejected_write_records_nothing():
    c, bid, member, loc, home, name, email, city = setup()
    # a link pointing at a record that does not exist is refused
    def count():
        with d.get_conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM record_events WHERE business_id = ?", (bid,)).fetchone()[0]
    before = count()
    r = c.post(f"/api/businesses/{bid}/records/{member}", json={"values": {name: "Asha", home: 999999}})
    assert r.status_code == 422, r.text
    assert count() == before, "a refused write must not leave an event behind"


def test_events_are_in_order_and_carry_who_did_them():
    c, bid, member, loc, home, name, email, city = setup()
    rec = add(c, bid, member, {name: "Asha"})
    c.patch(f"/api/businesses/{bid}/records/{member}/{rec['id']}", json={"values": {name: "Asha Rao"}})
    c.patch(f"/api/businesses/{bid}/records/{member}/{rec['id']}", json={"values": {email: "a@example.com"}})
    body = history(c, bid, member, rec["id"]).json()
    assert actions(body) == ["created", "updated", "updated"]
    assert [e["id"] for e in body["events"]] == sorted(e["id"] for e in body["events"])
    me = c.get("/api/auth/me").json()
    assert all(e["actor_account_id"] == me["id"] for e in body["events"])


def test_a_deleted_record_keeps_its_history():
    c, bid, member, loc, home, name, email, city = setup()
    rec = add(c, bid, member, {name: "Asha"})
    assert c.delete(f"/api/businesses/{bid}/records/{member}/{rec['id']}").status_code == 200
    body = history(c, bid, member, rec["id"]).json()
    assert actions(body) == ["created", "deleted"]
    assert body["exists"] is False and body["deleted"] is True


def test_history_for_a_record_that_never_existed_is_empty():
    c, bid, member, loc, home, name, email, city = setup()
    body = history(c, bid, member, 999999).json()
    assert body["events"] == [] and body["exists"] is False and body["deleted"] is False


def test_history_is_scoped_to_the_account():
    c, bid, member, loc, home, name, email, city = setup()
    rec = add(c, bid, member, {name: "Asha"})
    stranger = new_account()
    assert history(stranger, bid, member, rec["id"]).status_code == 404


def test_history_for_an_unknown_entity_is_404():
    c, bid, member, loc, home, name, email, city = setup()
    rec = add(c, bid, member, {name: "Asha"})
    assert history(c, bid, "not_an_entity", rec["id"]).status_code == 404


def test_one_records_history_does_not_include_anothers():
    c, bid, member, loc, home, name, email, city = setup()
    a = add(c, bid, member, {name: "Asha"})
    b = add(c, bid, member, {name: "Bikram"})
    c.patch(f"/api/businesses/{bid}/records/{member}/{b['id']}", json={"values": {email: "b@example.com"}})
    assert actions(history(c, bid, member, a["id"]).json()) == ["created"]
    assert actions(history(c, bid, member, b["id"]).json()) == ["created", "updated"]


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as e:
            failed += 1
            print("FAIL", name, "-", repr(e))
    print(f"\n{len(tests) - failed} tests passed" + (f", {failed} FAILED" if failed else ""))
    sys.exit(1 if failed else 0)
