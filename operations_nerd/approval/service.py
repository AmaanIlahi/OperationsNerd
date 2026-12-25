"""
Human Approval.

Default is to ask a human before anything goes out. A business owner can
mark specific action_types as auto-approve via approval_policies, which
routes drafted actions straight through instead of waiting in the pending
list. Either path funnels through the same _simulated_send, so approved
and auto-approved actions can never diverge in what "sending" means.
"""

import logging

from db import db as d


_log = logging.getLogger(__name__)


class ApprovalError(Exception):
    pass


class ApprovalNotFound(ApprovalError):
    """The drafted action does not exist. Separate from ApprovalError so the
    API can answer 404 for a missing id and 409 for a real action in the
    wrong state, instead of calling both a conflict."""
    pass


def _simulated_send(action: dict):
    """Dummy send for this POC. No real delivery, this is confirmed scope.
    Logs at INFO so sends are visible in uvicorn's structured logs."""
    _log.info(
        "simulated_send action_id=%s action_type=%s payload=%s",
        action["id"], action["action_type"], action["payload"],
    )


def _claim_pending(conn, action_id: int, status: str, decided_at: bool) -> bool:
    """Atomically move a pending action to `status`, returning whether this
    caller won the claim. Reading the status first and updating after would
    let two concurrent decisions (double-click, two approvers, approve vs
    reject) both see pending_approval and both act -- sending twice, or
    sending an action the other request just rejected. The conditional
    update means exactly one decision proceeds; the rest change no row."""
    return d.set_action_status(
        conn, action_id, status,
        decided_at=decided_at, expected_status="pending_approval",
    ) == 1


def _not_pending_error(conn, action_id: int) -> ApprovalError:
    current = d.get_drafted_action(conn, action_id)
    status = current["status"] if current else "missing"
    return ApprovalError(
        f"Drafted action {action_id} is not pending approval (current status: {status})"
    )


def approve_and_send(conn, action_id: int) -> dict:
    action = d.get_drafted_action(conn, action_id)
    if not action:
        raise ApprovalNotFound(f"No drafted action with id {action_id}")
    if not _claim_pending(conn, action_id, "approved", decided_at=True):
        raise _not_pending_error(conn, action_id)

    action["status"] = "approved"
    _simulated_send(action)
    d.set_action_status(conn, action_id, "sent")

    return d.get_drafted_action(conn, action_id)


def reject_action(conn, action_id: int) -> dict:
    action = d.get_drafted_action(conn, action_id)
    if not action:
        raise ApprovalNotFound(f"No drafted action with id {action_id}")

    # Human decision: mark the moment a person said no.
    if not _claim_pending(conn, action_id, "rejected", decided_at=True):
        raise _not_pending_error(conn, action_id)

    return d.get_drafted_action(conn, action_id)


def maybe_auto_approve(conn, action_id: int) -> dict | None:
    action = d.get_drafted_action(conn, action_id)
    if not action:
        return None
    if not d.is_auto_approved(conn, action["business_id"], action["action_type"]):
        return None

    # Auto-approval is policy-driven, not a human decision: decided_at stays
    # NULL. created_at + the status value reconstruct the timeline without
    # conflating auto-approval with a human "yes". The claim also stops a
    # repeat call from re-sending an action that was already decided.
    if not _claim_pending(conn, action_id, "auto_approved", decided_at=False):
        return None
    action["status"] = "auto_approved"
    _simulated_send(action)
    d.set_action_status(conn, action_id, "sent", decided_at=False)

    return d.get_drafted_action(conn, action_id)
