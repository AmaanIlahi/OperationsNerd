"""Authenticated, same-business core-party adapter and typed owner commands."""
from contextlib import contextmanager
from datetime import date
import json
from typing import Annotated, Literal

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError, field_serializer, field_validator
from psycopg.rows import dict_row

from db import db as core_db
from db.postgres import CORE_WRITE_LOCK
from umbrella.bindings import validate_bindings

from . import basics, db, ledger
from .errors import AccountingError, Conflict, Forbidden, NotFound

Positive = Annotated[StrictInt, Field(gt=0, le=9223372036854775807)]
Money = Annotated[StrictInt, Field(ge=0, le=ledger.MAX_MINOR)]
Text = Annotated[str, Field(min_length=1, max_length=500)]
Key = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^\S+$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    idempotency_key: Key

    @field_validator("entry_date", "issue_date", "due_date", "payment_date", mode="before", check_fields=False)
    @classmethod
    def calendar_dates(cls, value):
        # Pydantic's default date conversion also accepts epoch timestamps.
        # Financial dates are explicit calendar dates, never inferred epochs.
        return ledger.day(value)


class Account(Input):
    code: Text
    name: Text
    account_type: Literal["asset", "liability", "equity", "income", "expense"]
    role: Text | None = None
    is_capital: StrictBool | None = None


class AccountUpdate(Input):
    account_id: Positive
    name: Text | None = None
    is_active: StrictBool | None = None


class Fund(Input):
    code: Text
    name: Text
    restriction_type: Literal["temporarily_restricted", "permanently_restricted"]
    purpose: Annotated[str, Field(max_length=2000)] | None = None


class FundUpdate(Input):
    fund_id: Positive
    name: Text | None = None
    purpose: Annotated[str, Field(max_length=2000)] | None = None
    is_active: StrictBool | None = None


class JournalLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: Positive
    debit_minor: Money = 0
    credit_minor: Money = 0
    fund_id: Positive | None = None


class Journal(Input):
    entry_date: date
    memo: Text
    currency: Literal["USD"] = "USD"
    lines: Annotated[list[JournalLine], Field(min_length=2, max_length=500)]
    # Link a hand-entered cost of goods journal to its invoice; the entry is stamped manual_cogs:<id>.
    invoice_id: Positive | None = None


class Reversal(Input):
    entry_id: Positive
    entry_date: date
    reason: Text


class DocumentLine(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    description: Text
    quantity: Decimal = Field(gt=0, le=Decimal(ledger.MAX_QUANTITY))
    unit_price_minor: Money
    account_id: Positive

    @field_validator("quantity", mode="before")
    @classmethod
    def document_quantity(cls, value):
        try:
            return ledger.parse_quantity(value)
        except AccountingError as error:
            raise ValueError(str(error)) from error

    @field_serializer("quantity", when_used="json")
    def document_quantity_json(self, value: Decimal):
        return ledger.quantity_json(value)


class Document(Input):
    number: Text
    party_record_id: Positive
    issue_date: date
    due_date: date
    currency: Literal["USD"] = "USD"
    fund_id: Positive | None = None
    lines: Annotated[list[DocumentLine], Field(min_length=1, max_length=500)]


class DocumentPost(Input):
    document_id: Positive


class CogsLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line_no: Positive
    unit_cost_minor: Money | None = None


class InvoiceCogs(DocumentPost):
    lines: Annotated[list[CogsLine], Field(min_length=1, max_length=500)]
    entry_date: date | None = None
    confirm_existing_manual_cogs: StrictBool = False


class Payment(DocumentPost):
    amount_minor: Annotated[StrictInt, Field(gt=0, le=ledger.MAX_MINOR)]
    cash_account_id: Positive
    payment_date: date
    reference: Text | None = None


class Void(DocumentPost):
    entry_date: date
    reason: Text


class Grant(Input):
    fund_id: Positive
    amount_minor: Annotated[StrictInt, Field(gt=0, le=ledger.MAX_MINOR)]
    cash_account_id: Positive
    revenue_account_id: Positive
    entry_date: date
    memo: Text


class Release(Input):
    fund_id: Positive
    amount_minor: Annotated[StrictInt, Field(gt=0, le=ledger.MAX_MINOR)]
    entry_date: date
    memo: Text


class MapCash(Input):
    account_id: Positive
    fund_id: Positive | None = None


class ConstraintAction(Input):
    rule_name: Text
    reason: Text


class AutoApprove(Input):
    bill_payment_threshold_minor: Money
    invoice_payment_threshold_minor: Money


class BankLink(Input):
    display_name: Text
    link_kind: Literal["bank", "card"]
    ledger_account_id: Positive
    fund_id: Positive | None = None


class BankImport(Input):
    cash_account_id: Positive
    imported_on: date
    file_text: Text
    format: Literal["csv", "ofx", "qfx", "qif"] = "csv"
    filename: Text | None = None
    bank_link_id: Positive | None = None


class PostImportLine(Input):
    line_id: Positive
    expense_account_id: Positive
    fund_id: Positive | None = None


class BudgetLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: Positive
    fund_id: Positive | None = None
    amount_minor: Money


class Budget(Input):
    name: Text
    start_date: date
    end_date: date
    lines: Annotated[list[BudgetLine], Field(min_length=1, max_length=500)]


class ReconciliationStart(Input):
    cash_account_id: Positive
    statement_end_date: date
    statement_ending_balance_minor: Money


class ReconciliationComplete(Input):
    reconciliation_id: Positive
    adjustment_equity_account_id: Positive | None = None
    fund_id: Positive | None = None


class AutoReverseJournal(Journal):
    auto_reverse_on: date


class ProcessAutoReversals(Input):
    as_of: date | None = None


class FixedAsset(Input):
    name: Text
    asset_account_id: Positive
    accumulated_depreciation_account_id: Positive
    depreciation_expense_account_id: Positive
    cost_minor: Annotated[StrictInt, Field(gt=0, le=ledger.MAX_MINOR)]
    in_service_date: date
    fund_id: Positive | None = None


class Depreciation(Input):
    fixed_asset_id: Positive
    entry_date: date
    amount_minor: Annotated[StrictInt, Field(gt=0, le=ledger.MAX_MINOR)]


@contextmanager
def _connection(account_id, business_id, bindings, *, lock=False, enabling=False):
    with core_db.control_conn() as control:
        if control.execute("SELECT 1 FROM accounts WHERE id=?", (account_id,)).fetchone() is None:
            raise Forbidden("Authenticated owner account is unavailable")
    with core_db.raw_postgres_conn(autocommit=True) as conn:
        conn.row_factory = dict_row
        conn.execute("SET search_path TO accounting, core, public")
        conn.execute("SET statement_timeout TO '30s'")
        conn.execute("SET lock_timeout TO '10s'")
        if lock:
            conn.execute("SELECT pg_advisory_lock(%s)", (CORE_WRITE_LOCK,))
        try:
            business = conn.execute("""SELECT s.spec_json FROM core.businesses b JOIN core.spec_versions s
                ON s.business_id=b.id AND s.version=b.current_version WHERE b.id=%s AND b.owner_key=%s""",
                (business_id, str(account_id))).fetchone()
            if business is None:
                raise NotFound("Business not found")
            clean = validate_bindings(json.loads(business["spec_json"]), bindings, nerd_id="accounting")
            installation = conn.execute("SELECT status,bindings_json FROM core.nerd_installations WHERE nerd_id='accounting'").fetchone()
            if installation is None or installation["status"] not in (("enabled", "enabling") if enabling else ("enabled",)):
                raise Conflict("Enable Accounting before using its records")
            approved = validate_bindings(json.loads(business["spec_json"]), json.loads(installation["bindings_json"]), nerd_id="accounting")
            if approved != clean:
                raise Conflict("The approved Accounting mappings changed; refresh them")
            identity = conn.execute("SELECT business_key,currency FROM accounting.settings WHERE singleton").fetchone()
            if not identity or identity["business_key"] != f"business:{business_id}" or identity["currency"] != "USD":
                raise Forbidden("Accounting database identity or currency does not match this business")
            yield conn, clean
        finally:
            if lock:
                conn.execute("SELECT pg_advisory_unlock(%s)", (CORE_WRITE_LOCK,))


def _party(conn, business_id, mapping, record_id):
    if conn.execute("SELECT 1 FROM core.entities WHERE business_id=%s AND entity_type=%s AND id=%s",
                    (business_id, mapping["entity"], record_id)).fetchone() is None:
        raise NotFound("Choose a mapped party record in this business")
    rows = conn.execute("SELECT attribute_name,value FROM core.entity_attributes WHERE entity_type=%s AND entity_id=%s",
                        (mapping["entity"], record_id)).fetchall()
    attributes = {row["attribute_name"]: json.loads(row["value"]) for row in rows}
    name = attributes.get(mapping["fields"]["name"])
    if not isinstance(name, str) or not name.strip():
        raise AccountingError("The core party needs a nonblank name")
    result = {"record_id": record_id, "entity": mapping["entity"], "name": name}
    address_key = mapping["fields"].get("address")
    if address_key:
        result["address"] = attributes.get(address_key)
    return result


def _references(conn, business_id, bindings):
    result = {}
    for role, plural in (("customer", "customers"), ("supplier", "suppliers")):
        mapping = bindings[role]
        identifiers = [row["id"] for row in conn.execute("SELECT id FROM core.entities WHERE business_id=%s AND entity_type=%s ORDER BY id",
                                                        (business_id, mapping["entity"])).fetchall()]
        result[plural] = [_party(conn, business_id, mapping, identifier) for identifier in identifiers]
    return result


def sync_records(account_id, business_id, bindings, idempotency_key):
    Input(idempotency_key=idempotency_key)
    with _connection(account_id, business_id, bindings, enabling=True) as (conn, clean):
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            references = _references(conn, business_id, clean)
            return {"synced": sum(len(rows) for rows in references.values()), "references": references}


def workspace(account_id, business_id, bindings):
    with _connection(account_id, business_id, bindings) as (conn, clean):
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            return {"currency": "USD", **ledger.financial_reports(conn), **basics.workspace_extras(conn),
                    "references": _references(conn, business_id, clean),
                    "payment_mode": "recorded_only", "limitations": [
                        "Bills, journal postings and payments are explicit owner actions; no bank transfer is executed.",
                        "Restricted capacity is income and net equity credits less expenses and designated capital net debits; permanent releases are blocked.",
                        "Tax, foreign exchange, payroll calculation and refunds are not implemented. Cost of goods sold is recorded per invoice on request, at a given or average purchase cost; stock quantities are not tracked in the ledger."]}


def _read_reports(account_id, business_id, bindings, fn, *args, **kwargs):
    with _connection(account_id, business_id, bindings) as (conn, _clean):
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            return db.json_value(fn(conn, *args, **kwargs))


def report_cash_flow(account_id, business_id, bindings, from_date, to_date):
    return _read_reports(account_id, business_id, bindings, basics.cash_flow_statement, from_date, to_date)


def report_expenses(account_id, business_id, bindings, from_date, to_date):
    return _read_reports(account_id, business_id, bindings, basics.expense_report, from_date, to_date)


def report_tax_summary(account_id, business_id, bindings, from_date, to_date):
    return _read_reports(account_id, business_id, bindings, basics.tax_summary, from_date, to_date)


def report_payment_reminders(account_id, business_id, bindings, as_of=None):
    return _read_reports(account_id, business_id, bindings, basics.payment_reminders, as_of=as_of)


def report_subledger_ar(account_id, business_id, bindings, as_of=None):
    return _read_reports(account_id, business_id, bindings, basics.subledger_ar, as_of=as_of)


def report_subledger_ap(account_id, business_id, bindings, as_of=None):
    return _read_reports(account_id, business_id, bindings, basics.subledger_ap, as_of=as_of)


def report_budget_vs_actual(account_id, business_id, bindings, budget_id):
    return _read_reports(account_id, business_id, bindings, basics.budget_vs_actual, budget_id)


MODELS = {"create_account": Account, "update_account": AccountUpdate, "create_fund": Fund, "update_fund": FundUpdate,
    "post_journal_entry": Journal, "reverse_entry": Reversal, "create_invoice": Document, "create_bill": Document,
    "post_invoice": DocumentPost, "post_invoice_cogs": InvoiceCogs, "post_bill": DocumentPost, "record_invoice_payment": Payment, "record_bill_payment": Payment,
    "void_invoice": Void, "void_bill": Void, "grant_receipt": Grant, "release_fund": Release,
    "map_cash_account": MapCash, "suspend_constraint": ConstraintAction, "reinstate_constraint": ConstraintAction,
    "set_auto_approve_policy": AutoApprove, "create_bank_link": BankLink, "import_bank_file": BankImport,
    "post_bank_import_line": PostImportLine, "create_budget": Budget,
    "start_bank_reconciliation": ReconciliationStart, "complete_bank_reconciliation": ReconciliationComplete,
    "post_journal_entry_with_auto_reverse": AutoReverseJournal, "process_auto_reversals": ProcessAutoReversals,
    "add_fixed_asset": FixedAsset, "record_depreciation": Depreciation,
    "auto_record_bill_payment": Payment, "auto_record_invoice_payment": Payment}


def invoke(account_id, business_id, bindings, operation, payload):
    if operation not in MODELS:
        raise AccountingError("Unknown Accounting operation")
    if payload.get("actor_id") is not None or payload.get("actor") is not None:
        raise AccountingError("The authenticated session supplies the actor; do not send actor or actor_id in the body")
    try:
        values = MODELS[operation].model_validate(payload).model_dump(mode="json")
    except ValidationError as error:
        raise AccountingError("; ".join(".".join(map(str, item["loc"])) + ": " + item["msg"]
                                        for item in error.errors(include_input=False, include_url=False)[:5])) from None
    key = values.pop("idempotency_key")
    with _connection(account_id, business_id, bindings, lock=True) as (conn, clean):
        def work(tx):
            if operation == "create_account":
                capital = values["is_capital"]
                if values["account_type"] == "asset" and capital is None:
                    raise AccountingError("Asset accounts require an explicit is_capital true/false designation")
                if capital and values["account_type"] != "asset":
                    raise AccountingError("Only an asset account can be designated capital")
                return dict(tx.execute("""INSERT INTO accounting.accounts(code,name,account_type,role,is_capital)
                    VALUES(%s,%s,%s,%s,%s) RETURNING *""", (values["code"], values["name"], values["account_type"], values["role"], bool(capital))).fetchone())
            if operation in ("update_account", "update_fund"):
                is_account = operation == "update_account"
                table = "accounts" if is_account else "funds"
                identifier = values["account_id" if is_account else "fund_id"]
                updates = {name: value for name, value in values.items() if name not in ("account_id", "fund_id") and value is not None}
                if not updates:
                    raise AccountingError("Choose at least one field to update")
                ledger.one(tx, f"SELECT id FROM accounting.{table} WHERE id=%s", (identifier,))
                assignments = ",".join(name + "=%s" for name in updates)
                return dict(tx.execute(f"UPDATE accounting.{table} SET {assignments} WHERE id=%s RETURNING *", [*updates.values(), identifier]).fetchone())
            if operation == "create_fund":
                return dict(tx.execute("INSERT INTO accounting.funds(code,name,restriction_type,purpose) VALUES(%s,%s,%s,%s) RETURNING *",
                    (values["code"], values["name"], values["restriction_type"], values["purpose"])).fetchone())
            if operation == "post_journal_entry":
                invoice_id = values.pop("invoice_id", None)
                if invoice_id is not None:
                    return ledger.post_manual_cogs(tx, actor_id=account_id, request_key=key, invoice_id=invoice_id, **values)
                return ledger.post(tx, actor_id=account_id, request_key=key, **values)
            if operation == "reverse_entry":
                return ledger.reverse(tx, actor_id=account_id, request_key=key, **values)
            if operation in ("create_invoice", "create_bill"):
                kind = "invoice" if operation == "create_invoice" else "bill"
                mapping = clean["customer" if kind == "invoice" else "supplier"]
                party = _party(tx, business_id, mapping, values["party_record_id"])
                return ledger.create_document(tx, kind=kind, actor_id=account_id, request_key=key,
                    party_entity_key=mapping["entity"], party_snapshot=party, **values)
            if operation in ("post_invoice", "post_bill"):
                kind = "invoice" if operation == "post_invoice" else "bill"
                doc = ledger.one(tx, "SELECT party_record_id FROM accounting.documents WHERE id=%s AND kind=%s",
                                 (values["document_id"], kind), "Document")
                party = _party(tx, business_id, clean["customer" if kind == "invoice" else "supplier"], doc["party_record_id"])
                return ledger.post_document(tx, kind=kind, actor_id=account_id, request_key=key, party_snapshot=party, **values)
            if operation == "post_invoice_cogs":
                return ledger.post_invoice_cogs(tx, actor_id=account_id, request_key=key, **values)
            if operation in ("record_invoice_payment", "record_bill_payment"):
                ref = values.get("reference") or key
                return ledger.pay_document(tx, kind="invoice" if operation == "record_invoice_payment" else "bill",
                    actor_id=account_id, request_key=key, **{**values, "reference": ref})
            if operation == "auto_record_bill_payment":
                return basics.auto_record_bill_payment(tx, actor_id=account_id, request_key=key, **values)
            if operation == "auto_record_invoice_payment":
                return basics.auto_record_invoice_payment(tx, actor_id=account_id, request_key=key, **values)
            if operation in ("void_invoice", "void_bill"):
                return ledger.void_document(tx, kind="invoice" if operation == "void_invoice" else "bill",
                    actor_id=account_id, request_key=key, **values)
            if operation == "grant_receipt":
                cash = ledger.one(tx, "SELECT * FROM accounting.accounts WHERE id=%s", (values["cash_account_id"],), "Cash account")
                revenue = ledger.one(tx, "SELECT * FROM accounting.accounts WHERE id=%s", (values["revenue_account_id"],), "Revenue account")
                if cash["role"] != "cash" or revenue["account_type"] != "income":
                    raise AccountingError("Grant receipt needs a cash account and an income account")
                return ledger.post(tx, actor_id=account_id, request_key=key, entry_date=values["entry_date"], memo=values["memo"],
                    source="grant_receipt", source_ref=key, lines=[
                        {"account_id": cash["id"], "fund_id": values["fund_id"], "debit_minor": values["amount_minor"]},
                        {"account_id": revenue["id"], "fund_id": values["fund_id"], "credit_minor": values["amount_minor"]}])
            if operation == "release_fund":
                fund = ledger.one(tx, "SELECT * FROM accounting.funds WHERE id=%s", (values["fund_id"],), "Fund")
                if fund["restriction_type"] != "temporarily_restricted" or not fund["is_active"]:
                    raise Conflict("Only an active temporary restriction can be released; permanent funds remain restricted")
                general = ledger.default_fund(tx)["id"]
                restricted = ledger.account_role(tx, "donor_restricted")["id"]
                unrestricted = ledger.account_role(tx, "unrestricted_net_assets")["id"]
                clearing = ledger.account_role(tx, "interfund_clearing")["id"]
                amount = values["amount_minor"]
                return ledger.post(tx, actor_id=account_id, request_key=key, entry_date=values["entry_date"], memo=values["memo"],
                    source="fund_release", source_ref=key, lines=[
                        {"account_id": restricted, "fund_id": fund["id"], "debit_minor": amount},
                        {"account_id": clearing, "fund_id": fund["id"], "credit_minor": amount},
                        {"account_id": clearing, "fund_id": general, "debit_minor": amount},
                        {"account_id": unrestricted, "fund_id": general, "credit_minor": amount}])
            if operation == "map_cash_account":
                return basics.map_cash_account(tx, account_id=values["account_id"], fund_id=values.get("fund_id"),
                                               actor_id=account_id)
            if operation == "suspend_constraint":
                return basics.suspend_constraint(tx, rule_name=values["rule_name"], reason=values["reason"],
                                                 actor_id=account_id, request_key=key)
            if operation == "reinstate_constraint":
                return basics.reinstate_constraint(tx, rule_name=values["rule_name"], reason=values["reason"],
                                                   actor_id=account_id, request_key=key)
            if operation == "set_auto_approve_policy":
                return basics.set_auto_approve_policy(tx, bill_payment_threshold_minor=values["bill_payment_threshold_minor"],
                    invoice_payment_threshold_minor=values["invoice_payment_threshold_minor"], actor_id=account_id)
            if operation == "create_bank_link":
                return basics.create_bank_link(tx, display_name=values["display_name"], link_kind=values["link_kind"],
                    ledger_account_id=values["ledger_account_id"], fund_id=values.get("fund_id"), request_key=key)
            if operation == "import_bank_file":
                return basics.import_bank_file(tx, cash_account_id=values["cash_account_id"],
                    imported_on=values["imported_on"], file_text=values["file_text"], format=values.get("format", "csv"),
                    filename=values.get("filename"), request_key=key, bank_link_id=values.get("bank_link_id"))
            if operation == "post_bank_import_line":
                return basics.post_bank_import_line(tx, line_id=values["line_id"],
                    expense_account_id=values["expense_account_id"], fund_id=values.get("fund_id"),
                    actor_id=account_id, request_key=key)
            if operation == "create_budget":
                return basics.create_budget(tx, name=values["name"], start_date=values["start_date"],
                    end_date=values["end_date"], lines=values["lines"], request_key=key)
            if operation == "start_bank_reconciliation":
                return basics.start_bank_reconciliation(tx, cash_account_id=values["cash_account_id"],
                    statement_end_date=values["statement_end_date"],
                    statement_ending_balance_minor=values["statement_ending_balance_minor"], request_key=key)
            if operation == "complete_bank_reconciliation":
                return basics.complete_bank_reconciliation(tx, reconciliation_id=values["reconciliation_id"],
                    actor_id=account_id, request_key=key,
                    adjustment_equity_account_id=values.get("adjustment_equity_account_id"),
                    fund_id=values.get("fund_id"))
            if operation == "post_journal_entry_with_auto_reverse":
                if values.get("invoice_id") is not None:
                    raise AccountingError("An auto-reversing journal cannot be linked to an invoice")
                return basics.post_journal_entry_with_auto_reverse(tx, actor_id=account_id, request_key=key,
                    entry_date=values["entry_date"], memo=values["memo"], lines=values["lines"],
                    auto_reverse_on=values["auto_reverse_on"])
            if operation == "process_auto_reversals":
                return basics.process_auto_reversals(tx, actor_id=account_id, request_key=key,
                    as_of=values.get("as_of"))
            if operation == "add_fixed_asset":
                return basics.add_fixed_asset(tx, name=values["name"], asset_account_id=values["asset_account_id"],
                    accumulated_depreciation_account_id=values["accumulated_depreciation_account_id"],
                    depreciation_expense_account_id=values["depreciation_expense_account_id"],
                    cost_minor=values["cost_minor"], in_service_date=values["in_service_date"],
                    fund_id=values.get("fund_id"), request_key=key)
            if operation == "record_depreciation":
                return basics.record_depreciation(tx, fixed_asset_id=values["fixed_asset_id"],
                    entry_date=values["entry_date"], amount_minor=values["amount_minor"],
                    actor_id=account_id, request_key=key)
            raise AccountingError("Unsupported Accounting operation")
        return db.run_command(conn, operation, key, {"business_id": business_id, **values}, work)
