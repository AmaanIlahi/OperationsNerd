"""
HTTP API for the accounting module: a FastAPI router over accounting.py's
commands, queries and reports.

Every POST and PATCH needs an Idempotency-Key header, which becomes the
command's idempotency key, so a client can retry safely. Errors map to status
codes: ValueError 422, NotFound 404, IdempotencyConflict / InvalidState /
Unbalanced and database rule violations 409; a database that is missing,
unreadable or whose schema was tampered with (accounting.SchemaTampered) 503.

Every amount is a whole number of cents, in and out, named *_cents, so nothing
in the wire format can round.

Every string field and the Idempotency-Key header have a length cap
(accounting.MAX_TEXT, or MAX_LONG_TEXT for notes, terms and memos), and a
journal entry, invoice or bill is capped at accounting.MAX_LINES lines;
accounting.py checks the same caps.

Each request checks the database before using it: a file that was set up before
and has since disappeared is a 503 (it is not quietly recreated empty), one
whose schema is behind this code is migrated, and verify_schema() runs every
time.

The database is the file named by ACCOUNTING_DATABASE_PATH. There is no
per-business database routing or auth on main yet, so this router is a local
development surface only: main.py mounts it when ACCOUNTING_MODULE_ENABLED=1
and never when APP_ENV=production. Once the per-business database and login
land, the router should take the signed-in business's connection instead (see
README).
"""

import importlib.util
import os
import sqlite3
import sys
import threading
from pathlib import Path as _FilePath
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field


def _sibling(name: str, filename: str):
    """Loads a file from this folder by path, without putting the folder on sys.path.

    modules/hr/ has a migrate.py of its own and imports it by plain name, so adding this
    folder to sys.path would quietly hand HR our copy when both routers are mounted.
    Nothing here changes sys.path; accounting.py loads its own migrate.py the same way.
    """
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _FilePath(__file__).resolve().with_name(filename))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


accounting = _sibling("accounting", "accounting.py")

router = APIRouter(prefix="/accounting", tags=["accounting"])

_ready: set[str] = set()
_ready_lock = threading.Lock()


def database_path() -> str:
    path = os.environ.get("ACCOUNTING_DATABASE_PATH")
    if not path:
        raise HTTPException(503, "ACCOUNTING_DATABASE_PATH is not set")
    return path


def get_conn():
    path = database_path()
    with _ready_lock:
        known = path in _ready
    try:
        # A database this process has already set up is opened without create, so a file that has been deleted
        # (or moved away) is a 503 until it is put back, instead of a new empty database.
        conn = accounting.connect(path, check_same_thread=False, create=not known)
    except sqlite3.DatabaseError as e:
        raise HTTPException(503, f"the accounting database can't be opened: {e}")
    try:
        _prepare(conn, path, known)
    except BaseException:
        conn.close()
        raise
    try:
        yield conn
    finally:
        conn.close()


def _prepare(conn, path, known):
    try:
        if not known or accounting.schema_version(conn) != accounting.latest_version():
            with _ready_lock:
                accounting.init_db(conn)             # migrates if needed, then verify_schema()
                _ready.add(path)
        else:
            accounting.verify_schema(conn)
    except accounting.SchemaTampered as e:
        raise HTTPException(503, f"SchemaTampered: {e}")
    except sqlite3.DatabaseError as e:
        raise HTTPException(503, f"the accounting database can't be used: {e}")


def _key(idempotency_key: str = Header(..., alias="Idempotency-Key", max_length=accounting.MAX_TEXT)) -> str:
    return idempotency_key


def _check_body(body: dict, required: set[str], optional: set[str] | None = None) -> None:
    if not isinstance(body, dict):
        raise HTTPException(422, "body must be a JSON object")
    missing = required - set(body)
    if missing:
        raise HTTPException(422, f"missing fields: {', '.join(sorted(missing))}")
    extra = set(body) - required - (optional or set())
    if extra:
        raise HTTPException(422, f"unknown fields: {', '.join(sorted(extra))}")


def _session_token(request: Request) -> str | None:
    return request.cookies.get(accounting._auth.SESSION_COOKIE)


def require_admin(request: Request, conn=Depends(get_conn)) -> str:
    token = _session_token(request)
    actor = accounting._auth.session_username(conn, token)
    if actor is None:
        raise HTTPException(401, "login required")
    if not accounting._auth.is_admin_actor(conn, actor):
        raise HTTPException(403, "accounting administrator required")
    return actor


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except accounting.NotFound as e:
        raise HTTPException(404, str(e))
    except (accounting.IdempotencyConflict, accounting.InvalidState, accounting.Unbalanced,
            accounting.InsufficientFundBalance, accounting.NegativeCash, accounting.UnmappedCash,
            accounting.ApprovalRequired) as e:
        raise HTTPException(409, f"{type(e).__name__}: {e}")
    except (accounting.AdminRequired, accounting.AuthRequired) as e:
        raise HTTPException(403, f"{type(e).__name__}: {e}")
    except ValueError as e:
        raise HTTPException(422, str(e))
    except OverflowError:
        # A number too big for SQLite's 64-bit integers that accounting.py didn't catch first.
        raise HTTPException(422, "a number in the request is too large")
    except sqlite3.IntegrityError as e:
        raise HTTPException(409, f"rejected by the database: {e}")
    except accounting.SchemaTampered as e:
        raise HTTPException(503, f"SchemaTampered: {e}")
    except sqlite3.DatabaseError as e:
        # The file went away, became unreadable or stayed locked: not the client's fault, and not a crash.
        raise HTTPException(503, f"the accounting database can't be used: {e}")


class _Body(BaseModel):
    # strict: no silent coercion, so {"quantity": "3"} or {"account_id": true} is a 422 instead of
    # becoming 3 or account 1 (accounting.py refuses bools for ids and amounts too).
    model_config = ConfigDict(extra="forbid", strict=True)


Text = Annotated[str, Field(max_length=accounting.MAX_TEXT)]
LongText = Annotated[str, Field(max_length=accounting.MAX_LONG_TEXT)]
Date = Annotated[str, Field(max_length=10)]
AccountType = Literal["asset", "liability", "equity", "income", "expense"]
Status = Literal["draft", "sent", "paid", "void", "overdue"]
FundRestriction = Literal["unrestricted", "temporarily_restricted", "permanently_restricted"]


def _lines(models) -> list[dict]:
    """The line models as plain dicts with the fields that weren't given left out, so accounting.py sees
    exactly what a direct caller would pass (it refuses, for instance, both account_id and account_code)."""
    return [{k: v for k, v in model.model_dump().items() if v is not None} for model in models]


class NewAccount(_Body):
    code: Text
    name: Text
    account_type: AccountType
    role: Optional[Literal["accounts_receivable", "accounts_payable"]] = None
    notes: Optional[LongText] = None


class AccountChanges(_Body):
    changes: dict                                   # its values are checked (and capped) by update_account


class JournalLine(_Body):
    account_id: Optional[int] = None
    account_code: Optional[Text] = None
    debit_cents: Optional[int] = None
    credit_cents: Optional[int] = None
    fund_id: Optional[int] = None
    memo: Optional[LongText] = None


class NewJournalEntry(_Body):
    entry_date: Date
    memo: LongText
    lines: Annotated[list[JournalLine], Field(min_length=2, max_length=accounting.MAX_LINES)]
    source: Literal["manual", "payroll"] = "manual"
    source_ref: Optional[Text] = None


class Reversal(_Body):
    entry_date: Optional[Date] = None
    memo: Optional[LongText] = None


_NO_REVERSAL = Reversal()


class NewParty(_Body):
    name: Text
    email: Optional[Text] = None
    phone: Optional[Text] = None
    billing_address: Optional[Text] = None
    payment_terms_days: int = 0
    terms: Optional[LongText] = None
    notes: Optional[LongText] = None


class PartyChanges(_Body):
    changes: dict                                   # checked by update_customer / update_supplier


class DocumentLine(_Body):
    description: Text
    quantity: int | float = 1
    unit_price_cents: int
    account_id: Optional[int] = None
    account_code: Optional[Text] = None


class NewFund(_Body):
    code: Text
    name: Text
    restriction_type: FundRestriction
    purpose_description: Optional[LongText] = None
    grantor: Optional[Text] = None
    start_date: Optional[Date] = None
    end_date: Optional[Date] = None


class FundChanges(_Body):
    changes: dict


class GrantReceipt(_Body):
    fund_id: int
    entry_date: Date
    amount_cents: int
    cash_account_id: int
    revenue_account_id: int
    memo: LongText
    grantor: Optional[Text] = None
    source_ref: Optional[Text] = None


class FundRelease(_Body):
    from_fund_id: int
    amount_cents: int
    entry_date: Date
    memo: LongText
    donor_restricted_account_id: int
    unrestricted_net_assets_account_id: int
    clearing_account_id: int


class NewInvoice(_Body):
    customer_id: int
    invoice_number: Text
    issue_date: Date
    lines: Annotated[list[DocumentLine], Field(min_length=1, max_length=accounting.MAX_LINES)]
    due_date: Optional[Date] = None
    terms: Optional[LongText] = None
    notes: Optional[LongText] = None
    fund_id: Optional[int] = None


class NewBill(_Body):
    supplier_id: int
    bill_number: Text
    issue_date: Date
    lines: Annotated[list[DocumentLine], Field(min_length=1, max_length=accounting.MAX_LINES)]
    due_date: Optional[Date] = None
    terms: Optional[LongText] = None
    notes: Optional[LongText] = None
    fund_id: Optional[int] = None


class Posting(_Body):
    """Sending an invoice or receiving a bill: the date its entry carries, the document's own issue date
    by default."""
    entry_date: Optional[Date] = None


_NO_POSTING = Posting()


class NewPayment(_Body):
    amount_cents: int
    payment_date: Date
    account_id: int                                 # where the money arrived, or left from
    reference: Optional[Text] = None


class Void(_Body):
    reason: LongText
    entry_date: Optional[Date] = None


# ---------------------------------------------------------------- chart of accounts

@router.get("/accounts")
def list_accounts(account_type: Optional[AccountType] = None, active_only: bool = False,
                  conn=Depends(get_conn)):
    return _call(accounting.accounts, conn, account_type=account_type, active_only=active_only)


@router.post("/accounts", status_code=201)
def add_account(body: NewAccount, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.add_account, conn, key, body.code, body.name, body.account_type, role=body.role,
                 notes=body.notes)


@router.get("/accounts/{account_id}")
def get_account(account_id: int, conn=Depends(get_conn)):
    return _call(accounting.account, conn, account_id)


@router.patch("/accounts/{account_id}")
def update_account(account_id: int, body: AccountChanges, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.update_account, conn, account_id, body.changes, key)


@router.get("/accounts/{account_id}/balance")
def account_balance(account_id: int, as_of: Optional[str] = Query(None, max_length=10), conn=Depends(get_conn)):
    return _call(accounting.account_balance, conn, account_id, as_of=as_of)


# ---------------------------------------------------------------- funds

@router.get("/funds")
def list_funds(active_only: bool = False, as_of: Optional[str] = Query(None, max_length=10),
               conn=Depends(get_conn)):
    return _call(accounting.funds, conn, active_only=active_only, as_of=as_of)


@router.post("/funds", status_code=201)
def add_fund(body: NewFund, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.add_fund, conn, key, body.code, body.name, body.restriction_type,
                 purpose_description=body.purpose_description, grantor=body.grantor,
                 start_date=body.start_date, end_date=body.end_date)


@router.get("/funds/{fund_id}")
def get_fund(fund_id: int, as_of: Optional[str] = Query(None, max_length=10), conn=Depends(get_conn)):
    return _call(accounting.fund, conn, fund_id, as_of=as_of)


@router.patch("/funds/{fund_id}")
def update_fund(fund_id: int, body: FundChanges, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.update_fund, conn, fund_id, body.changes, key)


@router.post("/funds/grant-receipt", status_code=201)
def record_grant_receipt(body: GrantReceipt, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.record_grant_receipt, conn, key, body.fund_id, body.entry_date, body.amount_cents,
                 body.cash_account_id, body.revenue_account_id, body.memo, grantor=body.grantor,
                 source_ref=body.source_ref)


@router.post("/funds/release-from-restriction", status_code=201)
def release_from_restriction(body: FundRelease, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.release_from_restriction, conn, key, body.from_fund_id, body.amount_cents,
                 body.entry_date, body.memo, body.donor_restricted_account_id,
                 body.unrestricted_net_assets_account_id, body.clearing_account_id)


# ---------------------------------------------------------------- the journal

@router.get("/journal")
def list_journal(from_date: Optional[str] = Query(None, max_length=10),
                 to_date: Optional[str] = Query(None, max_length=10),
                 source: Optional[str] = Query(None, max_length=accounting.MAX_TEXT),
                 limit: int = Query(500, ge=1, le=10_000), conn=Depends(get_conn)):
    return _call(accounting.journal_entries, conn, from_date=from_date, to_date=to_date, source=source,
                 limit=limit)


@router.post("/journal", status_code=201)
def post_journal_entry(body: NewJournalEntry, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.post_journal_entry, conn, key, body.entry_date, body.memo, _lines(body.lines),
                 source=body.source, source_ref=body.source_ref)


@router.get("/journal/{entry_id}")
def get_journal_entry(entry_id: int, conn=Depends(get_conn)):
    return _call(accounting.journal_entry, conn, entry_id)


@router.post("/journal/{entry_id}/reverse", status_code=201)
def reverse_journal_entry(entry_id: int, body: Optional[Reversal] = None, key: str = Depends(_key),
                          conn=Depends(get_conn)):
    body = body or _NO_REVERSAL
    return _call(accounting.reverse_journal_entry, conn, entry_id, key, entry_date=body.entry_date,
                 memo=body.memo)


# ---------------------------------------------------------------- customers and suppliers

@router.get("/customers")
def list_customers(active_only: bool = False, conn=Depends(get_conn)):
    return _call(accounting.customers, conn, active_only=active_only)


@router.post("/customers", status_code=201)
def add_customer(body: NewParty, key: str = Depends(_key), conn=Depends(get_conn)):
    fields = body.model_dump()
    return _call(accounting.add_customer, conn, key, fields.pop("name"), **fields)


@router.get("/customers/{customer_id}")
def get_customer(customer_id: int, conn=Depends(get_conn)):
    return _call(accounting.customer, conn, customer_id)


@router.patch("/customers/{customer_id}")
def update_customer(customer_id: int, body: PartyChanges, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.update_customer, conn, customer_id, body.changes, key)


@router.get("/suppliers")
def list_suppliers(active_only: bool = False, conn=Depends(get_conn)):
    return _call(accounting.suppliers, conn, active_only=active_only)


@router.post("/suppliers", status_code=201)
def add_supplier(body: NewParty, key: str = Depends(_key), conn=Depends(get_conn)):
    fields = body.model_dump()
    return _call(accounting.add_supplier, conn, key, fields.pop("name"), **fields)


@router.get("/suppliers/{supplier_id}")
def get_supplier(supplier_id: int, conn=Depends(get_conn)):
    return _call(accounting.supplier, conn, supplier_id)


@router.patch("/suppliers/{supplier_id}")
def update_supplier(supplier_id: int, body: PartyChanges, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.update_supplier, conn, supplier_id, body.changes, key)


# ---------------------------------------------------------------- invoices

@router.get("/invoices")
def list_invoices(customer_id: Optional[int] = None, status: Optional[Status] = None,
                  as_of: Optional[str] = Query(None, max_length=10), open_only: bool = False,
                  conn=Depends(get_conn)):
    return _call(accounting.invoices, conn, customer_id=customer_id, status=status, as_of=as_of,
                 open_only=open_only)


@router.post("/invoices", status_code=201)
def create_invoice(body: NewInvoice, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.create_invoice, conn, key, body.customer_id, body.invoice_number, body.issue_date,
                 _lines(body.lines), due_date=body.due_date, terms=body.terms, notes=body.notes,
                 fund_id=body.fund_id)


@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: int, as_of: Optional[str] = Query(None, max_length=10), conn=Depends(get_conn)):
    return _call(accounting.invoice, conn, invoice_id, as_of=as_of)


@router.post("/invoices/{invoice_id}/send")
def send_invoice(invoice_id: int, body: Optional[Posting] = None, key: str = Depends(_key),
                 conn=Depends(get_conn)):
    body = body or _NO_POSTING
    return _call(accounting.send_invoice, conn, invoice_id, key, entry_date=body.entry_date)


@router.post("/invoices/{invoice_id}/payments", status_code=201)
def record_invoice_payment(invoice_id: int, body: NewPayment, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.record_invoice_payment, conn, invoice_id, body.amount_cents, body.payment_date,
                 body.account_id, key, reference=body.reference)


@router.post("/invoices/{invoice_id}/void")
def void_invoice(invoice_id: int, body: Void, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.void_invoice, conn, invoice_id, body.reason, key, entry_date=body.entry_date)


# ---------------------------------------------------------------- bills

@router.get("/bills")
def list_bills(supplier_id: Optional[int] = None, status: Optional[Status] = None,
               as_of: Optional[str] = Query(None, max_length=10), open_only: bool = False,
               conn=Depends(get_conn)):
    return _call(accounting.bills, conn, supplier_id=supplier_id, status=status, as_of=as_of,
                 open_only=open_only)


@router.post("/bills", status_code=201)
def create_bill(body: NewBill, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.create_bill, conn, key, body.supplier_id, body.bill_number, body.issue_date,
                 _lines(body.lines), due_date=body.due_date, terms=body.terms, notes=body.notes,
                 fund_id=body.fund_id)


@router.get("/bills/{bill_id}")
def get_bill(bill_id: int, as_of: Optional[str] = Query(None, max_length=10), conn=Depends(get_conn)):
    return _call(accounting.bill, conn, bill_id, as_of=as_of)


@router.post("/bills/{bill_id}/receive")
def receive_bill(bill_id: int, body: Optional[Posting] = None, key: str = Depends(_key), conn=Depends(get_conn)):
    body = body or _NO_POSTING
    return _call(accounting.receive_bill, conn, bill_id, key, entry_date=body.entry_date)


@router.post("/bills/{bill_id}/payments", status_code=201)
def record_bill_payment(bill_id: int, body: NewPayment, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.record_bill_payment, conn, bill_id, body.amount_cents, body.payment_date,
                 body.account_id, key, reference=body.reference)


@router.post("/bills/{bill_id}/void")
def void_bill(bill_id: int, body: Void, key: str = Depends(_key), conn=Depends(get_conn)):
    return _call(accounting.void_bill, conn, bill_id, body.reason, key, entry_date=body.entry_date)


# ---------------------------------------------------------------- reports

@router.get("/reports/trial-balance")
def trial_balance(as_of: Optional[str] = Query(None, max_length=10), include_empty: bool = False,
                  fund_id: Optional[int] = None, conn=Depends(get_conn)):
    return _call(accounting.trial_balance, conn, as_of=as_of, include_empty=include_empty, fund_id=fund_id)


@router.get("/reports/profit-and-loss")
def profit_and_loss(from_date: str = Query(..., max_length=10), to_date: str = Query(..., max_length=10),
                    fund_id: Optional[int] = None, conn=Depends(get_conn)):
    return _call(accounting.profit_and_loss, conn, from_date, to_date, fund_id=fund_id)


@router.get("/reports/balance-sheet")
def balance_sheet(as_of: Optional[str] = Query(None, max_length=10), fund_id: Optional[int] = None,
                  conn=Depends(get_conn)):
    return _call(accounting.balance_sheet, conn, as_of=as_of, fund_id=fund_id)


@router.get("/reports/fund-balances")
def fund_balances(as_of: Optional[str] = Query(None, max_length=10), conn=Depends(get_conn)):
    return _call(accounting.fund_balances, conn, as_of=as_of)


@router.get("/reports/statement-of-activities")
def statement_of_activities(from_date: str = Query(..., max_length=10), to_date: str = Query(..., max_length=10),
                            conn=Depends(get_conn)):
    return _call(accounting.statement_of_activities, conn, from_date, to_date)


@router.get("/reports/ar-aging")
def ar_aging(as_of: Optional[str] = Query(None, max_length=10), conn=Depends(get_conn)):
    return _call(accounting.ar_aging, conn, as_of=as_of)


@router.get("/reports/ap-aging")
def ap_aging(as_of: Optional[str] = Query(None, max_length=10), conn=Depends(get_conn)):
    return _call(accounting.ap_aging, conn, as_of=as_of)


@router.post("/auth/register")
def register_admin(body: dict, conn=Depends(get_conn)):
    _check_body(body, {"username", "password"})
    try:
        return accounting.register_admin_user(conn, body["username"], body["password"])
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.post("/auth/login")
def auth_login(body: dict, response: Response, conn=Depends(get_conn)):
    _check_body(body, {"username", "password"})
    try:
        out = accounting.auth_login(conn, body["username"], body["password"])
    except accounting._auth.AuthError as e:
        raise HTTPException(401, str(e))
    response.set_cookie(accounting._auth.SESSION_COOKIE, out["session_token"], httponly=True, samesite="lax",
                        max_age=accounting._auth.SESSION_DAYS * 86400)
    return {"username": out["username"]}


@router.post("/auth/logout")
def auth_logout(request: Request, response: Response, conn=Depends(get_conn)):
    accounting.auth_logout(conn, _session_token(request) or "")
    response.delete_cookie(accounting._auth.SESSION_COOKIE)
    return {"logged_out": True}


@router.get("/auth/me")
def auth_me(request: Request, conn=Depends(get_conn)):
    return _call(accounting.auth_me, conn, _session_token(request))


@router.post("/cash-accounts/map")
def map_cash_account(body: dict, key: str = Depends(_key), actor: str = Depends(require_admin), conn=Depends(get_conn)):
    _check_body(body, {"account_id"}, {"fund_id", "is_cash"})
    if body.get("actor") is not None:
        raise HTTPException(422, "actor must come from the authenticated session, not the request body")
    return _call(accounting.map_cash_account, conn, key, body["account_id"], body.get("fund_id"),
                 actor=actor, is_cash=body.get("is_cash", True))


@router.get("/constraints")
def list_constraints(conn=Depends(get_conn)):
    return _call(accounting.constraint_rules, conn)


@router.get("/constraints/events")
def list_constraint_events(rule_name: Optional[str] = Query(None, max_length=accounting.MAX_TEXT),
                             conn=Depends(get_conn)):
    return _call(accounting.constraint_events, conn, rule_name)


@router.post("/constraints/suspend")
def suspend_constraint(body: dict, key: str = Depends(_key), actor: str = Depends(require_admin), conn=Depends(get_conn)):
    _check_body(body, {"rule_name", "reason"})
    return _call(accounting.suspend_constraint, conn, key, body["rule_name"], actor, body["reason"])


@router.post("/constraints/reinstate")
def reinstate_constraint(body: dict, key: str = Depends(_key), actor: str = Depends(require_admin),
                         conn=Depends(get_conn)):
    _check_body(body, {"rule_name", "reason"})
    return _call(accounting.reinstate_constraint, conn, key, body["rule_name"], actor, body["reason"])


@router.get("/auto-approve-policy")
def get_auto_approve_policy(conn=Depends(get_conn)):
    return _call(accounting.auto_approve_policy, conn)


@router.patch("/auto-approve-policy")
def patch_auto_approve_policy(body: dict, key: str = Depends(_key), actor: str = Depends(require_admin), conn=Depends(get_conn)):
    _check_body(body, {"bill_payment_threshold_cents", "invoice_payment_threshold_cents"})
    return _call(accounting.set_auto_approve_policy, conn, key,
                 bill_payment_threshold_cents=body["bill_payment_threshold_cents"],
                 invoice_payment_threshold_cents=body["invoice_payment_threshold_cents"], actor=actor)


@router.post("/bank-imports", status_code=201)
def import_bank_csv(body: dict, key: str = Depends(_key), conn=Depends(get_conn)):
    _check_body(body, {"cash_account_id", "imported_on", "csv_text"}, {"filename", "bank_link_id"})
    return _call(accounting.import_bank_csv, conn, key, body["cash_account_id"], body["imported_on"],
                 body["csv_text"], filename=body.get("filename"), bank_link_id=body.get("bank_link_id"))


@router.post("/bank-imports/file", status_code=201)
def import_bank_file(body: dict, key: str = Depends(_key), conn=Depends(get_conn)):
    _check_body(body, {"cash_account_id", "imported_on", "file_text"}, {"format", "filename", "bank_link_id"})
    fmt = body.get("format", "csv")
    return _call(accounting.import_bank_file, conn, key, body["cash_account_id"], body["imported_on"],
                 body["file_text"], format=fmt, filename=body.get("filename"),
                 bank_link_id=body.get("bank_link_id"))


@router.post("/bank-links", status_code=201)
def create_bank_link(body: dict, key: str = Depends(_key), conn=Depends(get_conn)):
    _check_body(body, {"display_name", "link_kind", "ledger_account_id"}, {"fund_id"})
    return _call(accounting.create_bank_link, conn, key, body["display_name"], body["link_kind"],
                 body["ledger_account_id"], fund_id=body.get("fund_id"))


@router.get("/bank-links")
def list_bank_links(conn=Depends(get_conn)):
    return _call(accounting.bank_links, conn)


@router.get("/bank-imports")
def list_bank_imports(cash_account_id: Optional[int] = None, conn=Depends(get_conn)):
    return _call(accounting.bank_imports, conn, cash_account_id)


@router.post("/bank-imports/lines/{line_id}/post", status_code=201)
def post_bank_import_line(line_id: int, body: dict, key: str = Depends(_key), conn=Depends(get_conn)):
    _check_body(body, {"offset_account_id"}, {"fund_id", "memo"})
    return _call(accounting.post_bank_import_line, conn, key, line_id, body["offset_account_id"],
                 fund_id=body.get("fund_id"), memo=body.get("memo"))


@router.post("/reconciliations", status_code=201)
def start_reconciliation(body: dict, key: str = Depends(_key), conn=Depends(get_conn)):
    _check_body(body, {"cash_account_id", "statement_end_date", "statement_ending_balance_cents"})
    return _call(accounting.start_bank_reconciliation, conn, key, body["cash_account_id"],
                 body["statement_end_date"], body["statement_ending_balance_cents"])


@router.post("/reconciliations/{reconciliation_id}/complete")
def complete_reconciliation(reconciliation_id: int, body: dict, key: str = Depends(_key), conn=Depends(get_conn)):
    _check_body(body, set(), {"adjustment_equity_account_id", "fund_id"})
    return _call(accounting.complete_bank_reconciliation, conn, key, reconciliation_id,
                 adjustment_equity_account_id=body.get("adjustment_equity_account_id"),
                 fund_id=body.get("fund_id"))


@router.get("/reconciliations")
def list_reconciliations(cash_account_id: Optional[int] = None, conn=Depends(get_conn)):
    return _call(accounting.bank_reconciliations, conn, cash_account_id)


@router.post("/budgets", status_code=201)
def create_budget(body: dict, key: str = Depends(_key), conn=Depends(get_conn)):
    _check_body(body, {"name", "start_date", "end_date", "lines"})
    return _call(accounting.create_budget, conn, key, body["name"], body["start_date"], body["end_date"],
                 body["lines"])


@router.get("/budgets/{budget_id}")
def get_budget(budget_id: int, conn=Depends(get_conn)):
    return _call(accounting.budget, conn, budget_id)


@router.get("/budgets/{budget_id}/vs-actual")
def budget_vs_actual(budget_id: int, conn=Depends(get_conn)):
    return _call(accounting.budget_vs_actual, conn, budget_id)


@router.post("/fixed-assets", status_code=201)
def add_fixed_asset(body: dict, key: str = Depends(_key), conn=Depends(get_conn)):
    _check_body(body, {"name", "asset_account_id", "accumulated_depreciation_account_id",
                       "depreciation_expense_account_id", "cost_cents", "in_service_date"}, {"fund_id"})
    return _call(accounting.add_fixed_asset, conn, key, body["name"], body["asset_account_id"],
                 body["accumulated_depreciation_account_id"], body["depreciation_expense_account_id"],
                 body["cost_cents"], body["in_service_date"], fund_id=body.get("fund_id"))


@router.post("/fixed-assets/{asset_id}/depreciation", status_code=201)
def record_depreciation(asset_id: int, body: dict, key: str = Depends(_key), conn=Depends(get_conn)):
    _check_body(body, {"entry_date", "amount_cents"})
    return _call(accounting.record_depreciation, conn, key, asset_id, body["entry_date"], body["amount_cents"])


@router.post("/journal/auto-reverse", status_code=201)
def post_auto_reverse(body: dict, key: str = Depends(_key), conn=Depends(get_conn)):
    _check_body(body, {"entry_date", "memo", "lines", "auto_reverse_on"}, {"source", "source_ref"})
    return _call(accounting.post_journal_entry_with_auto_reverse, conn, key, body["entry_date"], body["memo"],
                 _lines(body["lines"]), body["auto_reverse_on"], source=body.get("source", "manual"),
                 source_ref=body.get("source_ref"))


@router.post("/journal/process-auto-reversals")
def process_auto_reversals(body: Optional[dict] = None, key: str = Depends(_key), conn=Depends(get_conn)):
    as_of = (body or {}).get("as_of")
    return _call(accounting.process_auto_reversals, conn, key, as_of=as_of)


@router.get("/reports/cash-flow")
def cash_flow(from_date: str = Query(..., max_length=10), to_date: str = Query(..., max_length=10),
              conn=Depends(get_conn)):
    return _call(accounting.cash_flow_statement, conn, from_date, to_date)


@router.get("/reports/expenses")
def expenses(from_date: str = Query(..., max_length=10), to_date: str = Query(..., max_length=10),
             fund_id: Optional[int] = None, conn=Depends(get_conn)):
    return _call(accounting.expense_report, conn, from_date, to_date, fund_id=fund_id)


@router.get("/reports/tax-summary")
def tax_summary(from_date: str = Query(..., max_length=10), to_date: str = Query(..., max_length=10),
                conn=Depends(get_conn)):
    return _call(accounting.tax_summary, conn, from_date, to_date)


@router.get("/reports/payment-reminders")
def payment_reminders(as_of: Optional[str] = Query(None, max_length=10), conn=Depends(get_conn)):
    return _call(accounting.payment_reminders, conn, as_of=as_of)


@router.get("/reports/subledger/ar")
def subledger_ar(as_of: Optional[str] = Query(None, max_length=10), conn=Depends(get_conn)):
    return _call(accounting.subledger_ar, conn, as_of=as_of)


@router.get("/reports/subledger/ap")
def subledger_ap(as_of: Optional[str] = Query(None, max_length=10), conn=Depends(get_conn)):
    return _call(accounting.subledger_ap, conn, as_of=as_of)


@router.get("/schema")
def schema(conn=Depends(get_conn)):
    return {"module": accounting.MODULE, "version": accounting.schema_version(conn)}
