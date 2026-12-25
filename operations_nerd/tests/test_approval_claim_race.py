"""
Concurrent decisions on one drafted action must not double-send.

approve_and_send / reject_action used to read the action, check it was
pending_approval, and then update it unconditionally. Two requests racing
on the same action (double-click, two approvers, approve vs reject) could
both pass the check before either committed, so the action was sent twice
-- or sent even though the other request rejected it. maybe_auto_approve
had no pending check at all, so calling it on an already-decided action
sent it again and flipped its status back to "sent".

The fix claims the action with a conditional UPDATE
(... WHERE status = 'pending_approval') and only the request whose update
actually changed the row may send. The loser gets ApprovalError (409 at
the API), or None from maybe_auto_approve.

The race is reproduced deterministically, without threads or timing: a
wrapping connection lets request A read the pending row, then runs request
B's whole decision to completion on its own connection, and only then
hands A its now-stale row -- exactly the interleaving two concurrent
requests can produce.

Run it the way CI does, from the operations_nerd folder:

    python tests/test_approval_claim_race.py

Plain script, no pytest: the suite is scripts, and CI runs every test_*.py
in its own process with `python <file>`.
"""

import os
import sys
import tempfile
from contextlib import contextmanager
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from db import db as d
import approval.service as approval_service
from approval.service import (
    approve_and_send,
    reject_action,
    maybe_auto_approve,
    ApprovalError,
)

_folder = tempfile.mkdtemp(prefix="approval-claim-race-")
DB_PATH = os.path.join(_folder, "test.db")
d.init_db(db_path=DB_PATH, reset=True)


@contextmanager
def conn():
    with d.get_conn(DB_PATH) as c:
        yield c


sends = []


def counting_send(action):
    sends.append(action["id"])


with conn() as c:
    BUSINESS_ID = d.create_business(
        c, "Riverbend Realty", "realestate", "0.1.0",
        settings={"office_hours": "9-6"},
    )
    EVENT_ID = d.create_event(
        c, BUSINESS_ID, source="inbound_email",
        raw_content="Is the condo at 5th and Main still available?",
    )


def seed_action():
    with conn() as c:
        return d.create_drafted_action(
            c, event_id=EVENT_ID, business_id=BUSINESS_ID,
            action_type="send_availability_reply",
            payload={"body": "Yes, it's still available!"},
        )


def status_of(action_id):
    with conn() as c:
        return d.get_drafted_action(c, action_id)["status"]


class _FetchedCursor:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class InterleavingConn:
    """Request A's connection. The first SELECT's row is fetched while the
    action is still pending, then request B's decision runs to completion
    (and commits) on its own connection, and only then does A get its
    stale row back."""

    def __init__(self, real_conn, compete):
        self._conn = real_conn
        self._compete = compete
        self._fired = False

    def execute(self, sql, params=()):
        cursor = self._conn.execute(sql, params)
        if not self._fired and sql.lstrip().upper().startswith("SELECT"):
            self._fired = True
            row = cursor.fetchone()
            self._compete()
            return _FetchedCursor(row)
        return cursor

    def __getattr__(self, name):
        return getattr(self._conn, name)


def race(decide_a, decide_b):
    """Run decide_a on a connection that stalls after its first read while
    decide_b completes on another connection. Returns (action_id, raised)
    where raised says whether decide_a got ApprovalError."""
    action_id = seed_action()
    sends.clear()

    def compete():
        with conn() as c_b:
            decide_b(c_b, action_id)

    raised = False
    try:
        with conn() as c_a:
            decide_a(InterleavingConn(c_a, compete), action_id)
    except ApprovalError:
        raised = True
    return action_id, raised


with patch.object(approval_service, "_simulated_send", counting_send):

    # ---- approve vs approve: exactly one send, loser is refused ----
    print("Testing approve racing approve...")
    action_id, raised = race(approve_and_send, approve_and_send)
    assert sends == [action_id], f"expected exactly one send, got {sends}"
    assert raised, "second approve should have raised ApprovalError"
    assert status_of(action_id) == "sent"
    print("  One send, loser refused, status sent.")

    # ---- approve vs reject: a rejected action must never be sent ----
    print("Testing approve racing reject...")
    action_id, raised = race(approve_and_send, reject_action)
    assert raised, "approve after reject should have raised ApprovalError"
    assert sends == [], f"rejected action was sent: {sends}"
    assert status_of(action_id) == "rejected"
    print("  No send, status stays rejected.")

    # ---- reject vs approve: the approval stands, reject is refused ----
    print("Testing reject racing approve...")
    action_id, raised = race(reject_action, approve_and_send)
    assert raised, "reject after approve should have raised ApprovalError"
    assert sends == [action_id], f"expected exactly one send, got {sends}"
    assert status_of(action_id) == "sent"
    print("  One send, loser refused, status sent.")

    # ---- maybe_auto_approve must not resurrect a decided action ----
    print("Testing maybe_auto_approve on decided actions...")
    with conn() as c:
        d.set_approval_policy(c, BUSINESS_ID, "send_availability_reply",
                              auto_approve=True)

    action_id = seed_action()
    with conn() as c:
        reject_action(c, action_id)
    sends.clear()
    with conn() as c:
        assert maybe_auto_approve(c, action_id) is None
    assert sends == [], f"rejected action was auto-sent: {sends}"
    assert status_of(action_id) == "rejected"
    print("  Rejected action not auto-approved or sent.")

    action_id = seed_action()
    with conn() as c:
        approve_and_send(c, action_id)
    sends.clear()
    with conn() as c:
        assert maybe_auto_approve(c, action_id) is None
    assert sends == [], f"already-sent action was sent again: {sends}"
    assert status_of(action_id) == "sent"
    print("  Already-sent action not sent again.")

    with conn() as c:
        assert maybe_auto_approve(c, 999999) is None
    print("  Missing action returns None instead of crashing.")

    # ---- happy paths still work ----
    print("Testing uncontested decisions still work...")
    action_id = seed_action()
    sends.clear()
    with conn() as c:
        assert approve_and_send(c, action_id)["status"] == "sent"
    assert sends == [action_id]

    action_id = seed_action()
    with conn() as c:
        assert reject_action(c, action_id)["status"] == "rejected"

    action_id = seed_action()
    sends.clear()
    with conn() as c:
        assert maybe_auto_approve(c, action_id)["status"] == "sent"
    assert sends == [action_id]
    print("  Approve, reject and auto-approve all still work.")

print("Approval claim race test passed.")
