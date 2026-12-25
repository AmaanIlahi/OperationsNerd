"""
Deleting a record: DELETE /api/businesses/{id}/records/{entity}/{record_id}

A link is stored on the linking record, so deleting a record another one points
at would leave that other record pointing at nothing. The delete therefore
refuses while anything still links to it, naming what does. Runs like the other
tests: python tests/test_records_delete.py from operations_nerd/.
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
        self.ops, self.reply = [], "ok"

    def __call__(self, system, messages, schema):
        return LLMResult(json.dumps({"reply": self.reply, "operations": self.ops}), "stub", 1, 1, 1)


STUB = StubLLM()
chat.run_llm = STUB


def new_account() -> TestClient:
    _counter[0] += 1
    client = TestClient(app)
    r = client.post("/api/auth/signup", json={
        "email": f"delete{_counter[0]}@example.com", "password": PASSWORD, "invite_code": "let-me-in"})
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


def get_spec(client, bid) -> dict:
    return client.get(f"/api/businesses/{bid}").json()["spec"]


def setup():
    """Member --Home--> Location (many_to_one): two locations, one member
    pointing at the first, one pointing nowhere."""
    client = new_account()
    r = client.post("/api/businesses", json={"name": "Delete Biz"})
    assert r.status_code == 201, r.text
    bid = r.json()["id"]
    apply_ops(client, bid, [
        {"op": "create_entity_type", "label": "Member", "ref": "member"},
        {"op": "create_entity_type", "label": "Location", "ref": "loc"},
        {"op": "add_field", "entity": "member", "label": "Name", "type": "text"},
        {"op": "add_field", "entity": "loc", "label": "City", "type": "text"},
        {"op": "add_link", "label": "Home", "from": "member", "to": "loc", "cardinality": "many_to_one"},
    ])
    spec = get_spec(client, bid)
    member = next(e["key"] for e in spec["entities"] if e["label"] == "Member")
    loc = next(e["key"] for e in spec["entities"] if e["label"] == "Location")
    home = next(l["key"] for l in spec["links"] if l["label"] == "Home")
    member_name = next(f["key"] for f in next(e for e in spec["entities"] if e["key"] == member)["fields"]
                       if f["label"] == "Name")
    loc_city = next(f["key"] for f in next(e for e in spec["entities"] if e["key"] == loc)["fields"]
                    if f["label"] == "City")

    def add(entity_key, values):
        r = client.post(f"/api/businesses/{bid}/records/{entity_key}", json={"values": values})
        assert r.status_code == 201, r.text
        return r.json()

    home_loc = add(loc, {loc_city: "Jaipur"})
    spare_loc = add(loc, {loc_city: "Pune"})
    member_rec = add(member, {member_name: "Asha", home: home_loc["id"]})
    lone_member = add(member, {member_name: "Bikram"})
    return client, bid, member, loc, home, home_loc, spare_loc, member_rec, lone_member


def delete(client, bid, entity_key, record_id):
    return client.delete(f"/api/businesses/{bid}/records/{entity_key}/{record_id}")


# ---------- the plain case ----------

def test_deleting_a_record_removes_it():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    r = delete(c, bid, member, lone["id"])
    assert r.status_code == 200, r.text
    assert r.json() == {"deleted": True, "id": lone["id"], "entity": member}
    ids = [rec["id"] for rec in c.get(f"/api/businesses/{bid}/records/{member}").json()["records"]]
    assert lone["id"] not in ids and member_rec["id"] in ids


def test_a_deleted_record_cannot_be_read_back():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    assert delete(c, bid, member, lone["id"]).status_code == 200
    assert c.get(f"/api/businesses/{bid}/records/{member}/{lone['id']}").status_code == 404


def test_deleting_twice_is_a_404_the_second_time():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    assert delete(c, bid, member, lone["id"]).status_code == 200
    assert delete(c, bid, member, lone["id"]).status_code == 404


def test_deleting_leaves_the_other_records_alone():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    delete(c, bid, member, lone["id"])
    other = c.get(f"/api/businesses/{bid}/records/{member}/{member_rec['id']}").json()
    assert other["values"]
    assert other["links"][home]["id"] == home_loc["id"]


def test_deleting_a_record_drops_its_attribute_rows():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    delete(c, bid, member, lone["id"])
    with d.get_conn() as conn:
        left = conn.execute("SELECT COUNT(*) FROM entity_attributes WHERE entity_type = ? AND entity_id = ?",
                            (member, lone["id"])).fetchone()[0]
    assert left == 0


def test_deleting_an_unlinked_target_works():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    assert delete(c, bid, loc, spare_loc["id"]).status_code == 200


# ---------- the linked case ----------

def test_deleting_a_linked_target_is_refused_with_its_links():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    r = delete(c, bid, loc, home_loc["id"])
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert "still linked" in detail["message"]
    assert len(detail["linked_by"]) == 1
    entry = detail["linked_by"][0]
    assert entry["link_key"] == home and entry["link_label"] == "Home"
    assert entry["from_entity"] == member
    assert [rec["id"] for rec in entry["records"]] == [member_rec["id"]]
    assert entry["records"][0]["label"] == "Asha"


def test_the_refused_record_is_still_there():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    assert delete(c, bid, loc, home_loc["id"]).status_code == 409
    assert c.get(f"/api/businesses/{bid}/records/{loc}/{home_loc['id']}").status_code == 200


def test_deleting_after_the_link_is_moved_works():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    assert delete(c, bid, loc, home_loc["id"]).status_code == 409
    r = c.patch(f"/api/businesses/{bid}/records/{member}/{member_rec['id']}", json={"values": {home: spare_loc["id"]}})
    assert r.status_code == 200, r.text
    assert delete(c, bid, loc, home_loc["id"]).status_code == 200


def test_the_holder_can_be_deleted_instead():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    assert delete(c, bid, member, member_rec["id"]).status_code == 200
    assert delete(c, bid, loc, home_loc["id"]).status_code == 200


def test_a_linked_by_read_agrees_with_the_refusal():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    linked = c.get(f"/api/businesses/{bid}/records/{loc}/{home_loc['id']}/linked-by").json()
    refused = delete(c, bid, loc, home_loc["id"]).json()["detail"]
    assert linked["linked_by"] == refused["linked_by"]


# ---------- links the app does not show ----------

def test_an_archived_link_still_blocks_the_delete():
    """The app does not draw an archived link, so the owner cannot see what is
    holding the record. The refusal has to name it, or they are stuck."""
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    apply_ops(c, bid, [{"op": "archive_link", "link": home}])
    r = delete(c, bid, loc, home_loc["id"])
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert "not shown in the app" in detail["message"], detail["message"]
    assert "Home" in detail["message"], "the message names the link that is blocking it"
    entry = detail["linked_by"][0]
    assert entry["hidden"] is True
    assert entry["hidden_because"] == "the link is archived"
    assert [rec["id"] for rec in entry["records"]] == [member_rec["id"]]


def test_a_link_on_an_archived_entity_still_blocks_the_delete():
    """Archiving an entity archives its links with it. Restoring the entity later
    would bring back a link pointing at a record that no longer exists."""
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    apply_ops(c, bid, [{"op": "archive_entity_type", "entity": member}])
    r = delete(c, bid, loc, home_loc["id"])
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    entry = detail["linked_by"][0]
    assert entry["hidden"] is True
    assert entry["hidden_because"] == "the Member entity is archived", entry["hidden_because"]
    assert "Member" in detail["message"] and "not shown in the app" in detail["message"]


def test_linked_by_still_hides_what_the_app_hides():
    """The delete refuses on hidden links; the read the app draws stays honest
    about what the owner can actually act on."""
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    apply_ops(c, bid, [{"op": "archive_link", "link": home}])
    linked = c.get(f"/api/businesses/{bid}/records/{loc}/{home_loc['id']}/linked-by").json()
    assert linked["linked_by"] == []
    assert delete(c, bid, loc, home_loc["id"]).status_code == 409


# ---------- scope ----------

def test_another_account_cannot_delete():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    stranger = new_account()
    assert delete(stranger, bid, member, lone["id"]).status_code == 404
    assert c.get(f"/api/businesses/{bid}/records/{member}/{lone['id']}").status_code == 200


def test_unknown_entity_and_record_are_404():
    c, bid, member, loc, home, home_loc, spare_loc, member_rec, lone = setup()
    assert delete(c, bid, "not_an_entity", lone["id"]).status_code == 404
    assert delete(c, bid, member, 999999).status_code == 404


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
