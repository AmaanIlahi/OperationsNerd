"""
CSV export of one entity's records: GET /api/businesses/{id}/records/{entity}/export.csv

The point of an export is the whole set in one file a spreadsheet can open, so the
tests cover the columns, the cell values, the quoting, and that it is not paginated
and not readable by another account. Runs like the other tests:
python tests/test_records_csv_export.py from operations_nerd/.
"""

import csv
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

os.environ["LLM_PROVIDER"] = "stub"
from fastapi.testclient import TestClient
from db import db as d
from main import app
from agentic import records

os.environ["SIGNUP_INVITE_CODE"] = "let-me-in"
os.environ["RATE_LIMIT_ENABLED"] = "0"
d.init_db(reset=True)

PASSWORD = "correct horse battery"
_counter = [0]


def new_account() -> TestClient:
    _counter[0] += 1
    client = TestClient(app)
    r = client.post("/api/auth/signup", json={
        "email": f"csv{_counter[0]}@example.com", "password": PASSWORD, "invite_code": "let-me-in"})
    assert r.status_code == 201, r.text
    return client


def make_business(client, name="CSV Biz") -> dict:
    r = client.post("/api/businesses", json={"name": name, "template": "health_club"})
    assert r.status_code == 201, r.text
    return r.json()


def entity(spec, label):
    return next(e for e in spec["entities"] if e["label"] == label)


def field_key(spec, entity_label, field_label):
    return next(f for f in entity(spec, entity_label)["fields"] if f["label"] == field_label)["key"]


def add(client, bid, entity_key, values, expect=201):
    r = client.post(f"/api/businesses/{bid}/records/{entity_key}", json={"values": values})
    assert r.status_code == expect, r.text
    return r.json()


def export(client, bid, entity_key):
    r = client.get(f"/api/businesses/{bid}/records/{entity_key}/export.csv")
    return r


def rows(response):
    return list(csv.reader(io.StringIO(response.text.lstrip("\ufeff"))))


# ---------- the file ----------

def test_export_returns_every_record():
    c = new_account()
    biz = make_business(c)
    lead = entity(biz["spec"], "Lead")["key"]
    name = field_key(biz["spec"], "Lead", "Full name")
    for i in range(3):
        add(c, biz["id"], lead, {name: f"Lead {i}"})
    r = export(c, biz["id"], lead)
    assert r.status_code == 200, r.text
    assert len(rows(r)) == 4, "a header plus one row per record"


def test_empty_entity_exports_only_the_header():
    c = new_account()
    biz = make_business(c)
    lead = entity(biz["spec"], "Lead")["key"]
    r = export(c, biz["id"], lead)
    assert r.status_code == 200
    assert len(rows(r)) == 1


def test_header_lists_fields_in_spec_order():
    c = new_account()
    biz = make_business(c)
    lead = entity(biz["spec"], "Lead")
    header = rows(export(c, biz["id"], lead["key"]))[0]
    labels = [f["label"] for f in lead["fields"] if not f["archived"]]
    assert header[:2] == ["id", "name"]
    assert header[2:2 + len(labels)] == labels
    assert header[-2:] == ["created_at", "updated_at"]


def test_each_value_lands_in_its_own_column():
    c = new_account()
    biz = make_business(c)
    lead = entity(biz["spec"], "Lead")["key"]
    name = field_key(biz["spec"], "Lead", "Full name")
    email = field_key(biz["spec"], "Lead", "Email")
    phone = field_key(biz["spec"], "Lead", "Phone")
    add(c, biz["id"], lead, {name: "Ann Lee", email: "ann@example.com", phone: "5550100"})
    table = rows(export(c, biz["id"], lead))
    header, row = table[0], table[1]
    assert row[header.index("Full name")] == "Ann Lee"
    assert row[header.index("Email")] == "ann@example.com"
    assert row[header.index("Phone")] == "5550100"
    assert row[header.index("name")] == "Ann Lee", "the display name column repeats the first value"


def test_missing_values_are_empty_cells():
    c = new_account()
    biz = make_business(c)
    lead = entity(biz["spec"], "Lead")["key"]
    name = field_key(biz["spec"], "Lead", "Full name")
    add(c, biz["id"], lead, {name: "Only A Name"})
    header, row = rows(export(c, biz["id"], lead))[:2]
    assert len(row) == len(header)
    assert row[header.index("Email")] == ""
    assert row[header.index("Stage")] == ""


def test_commas_and_quotes_round_trip():
    c = new_account()
    biz = make_business(c)
    lead = entity(biz["spec"], "Lead")["key"]
    name = field_key(biz["spec"], "Lead", "Full name")
    add(c, biz["id"], lead, {name: 'Smith, John "JJ"'})
    table = rows(export(c, biz["id"], lead))
    assert table[1][table[0].index("Full name")] == 'Smith, John "JJ"'


def test_a_newline_in_a_value_stays_in_one_row():
    c = new_account()
    biz = make_business(c)
    member = entity(biz["spec"], "Member")["key"]
    name = field_key(biz["spec"], "Member", "Full name")
    notes = field_key(biz["spec"], "Member", "Notes")
    add(c, biz["id"], member, {name: "Two Lines", notes: "first\nsecond"})
    table = rows(export(c, biz["id"], member))
    assert len(table) == 2, "a newline inside a cell must not create a second row"
    assert table[1][table[0].index("Notes")] == "first\nsecond"


def test_a_formula_looking_value_is_neutralised():
    c = new_account()
    biz = make_business(c)
    lead = entity(biz["spec"], "Lead")["key"]
    name = field_key(biz["spec"], "Lead", "Full name")
    add(c, biz["id"], lead, {name: "=HYPERLINK(\"http://evil.example\")"})
    header, row = rows(export(c, biz["id"], lead))[:2]
    assert row[header.index("Full name")].startswith("'="), "a spreadsheet must not run an exported cell"


def test_a_formula_looking_field_label_is_neutralised_in_the_header():
    """A field label is owner-editable input, so it goes through the same escape
    path as a value. Before this, only the cells were escaped and a field labelled
    "=1+1" ran as a formula when the file was opened."""
    header = records._csv_header(
        [{"label": "=1+1"}, {"label": "Email"}, {"label": "@SUM(A1)"}],
        [{"label": "+1"}],
    )
    assert header[:2] == ["id", "name"]
    assert header[2] == "'=1+1", "a formula-looking field label must not run"
    assert header[3] == "Email", "an ordinary label is untouched"
    assert header[4] == "'@SUM(A1)"
    assert header[5] == "'+1", "link labels are owner-editable too"
    assert header[-2:] == ["created_at", "updated_at"]


def test_the_file_starts_with_a_utf8_bom():
    """Excel guesses the encoding without it, so non-English characters come out
    wrong. The BOM is the only thing before the header row."""
    c = new_account()
    biz = make_business(c)
    lead = entity(biz["spec"], "Lead")["key"]
    r = export(c, biz["id"], lead)
    assert r.text.startswith("\ufeff"), "the file must open as UTF-8 in Excel"
    assert rows(r)[0][0] == "id", "the BOM is not part of the first header cell"


def test_response_is_a_csv_attachment():
    c = new_account()
    biz = make_business(c)
    lead = entity(biz["spec"], "Lead")["key"]
    r = export(c, biz["id"], lead)
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"] == f'attachment; filename="{lead}-records.csv"'


# ---------- the cell helper ----------

def test_negative_numbers_are_left_alone():
    assert records._csv_text(-5) == "-5"
    assert records._csv_text("-5.25") == "-5.25", "a negative number is data, not a formula"


def test_none_booleans_and_lists_have_plain_text():
    assert records._csv_text(None) == ""
    assert records._csv_text(True) == "true"
    assert records._csv_text(False) == "false"
    assert records._csv_text(["a", "b"]) == "a; b"


def test_at_and_plus_prefixes_are_neutralised():
    assert records._csv_text("@SUM(A1)").startswith("'@")
    assert records._csv_text("+1+1").startswith("'+")


# ---------- scope ----------

def test_export_is_not_paginated():
    c = new_account()
    biz = make_business(c)
    lead = entity(biz["spec"], "Lead")["key"]
    name = field_key(biz["spec"], "Lead", "Full name")
    for i in range(120):
        add(c, biz["id"], lead, {name: f"Lead {i}"})
    table = rows(export(c, biz["id"], lead))
    assert len(table) == 121, f"the default page is {records.DEFAULT_LIMIT}; an export is the whole set"


def test_export_is_scoped_to_its_account():
    owner = new_account()
    biz = make_business(owner)
    lead = entity(biz["spec"], "Lead")["key"]
    stranger = new_account()
    assert export(stranger, biz["id"], lead).status_code == 404


def test_unknown_entity_is_404():
    c = new_account()
    biz = make_business(c)
    assert export(c, biz["id"], "not_a_real_entity").status_code == 404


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
