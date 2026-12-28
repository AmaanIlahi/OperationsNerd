"""Migration 0005 features, bound into accounting.py at import time (see _bind_accounting_basics)."""

import contextvars
import csv
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import functools
import hashlib
import io
import xml.etree.ElementTree as ET
from typing import Any, Callable

_acct_globals: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "accounting_basics_globals", default=None)


class _Globals:
    """Resolve accounting.py symbols from whichever module instance is active."""

    def __getitem__(self, key: str) -> Any:
        g = _acct_globals.get()
        if g is None:
            raise RuntimeError("accounting basics used without a bound parent module")
        return g[key]


_g = _Globals()


def _bind(globals_dict: dict) -> None:
    def wrap(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapped(*args, **kwargs):
            token = _acct_globals.set(globals_dict)
            try:
                return fn(*args, **kwargs)
            finally:
                _acct_globals.reset(token)

        return wrapped

    for name in __all__:
        globals_dict[name] = wrap(globals()[name])


__all__ = (
    "map_cash_account", "constraint_rules", "constraint_events", "suspend_constraint", "reinstate_constraint",
    "auto_approve_policy", "set_auto_approve_policy", "auto_record_bill_payment", "auto_record_invoice_payment",
    "import_bank_csv", "import_bank_file", "post_bank_import_line", "bank_import", "bank_imports",
    "create_bank_link", "bank_links",
    "start_bank_reconciliation", "complete_bank_reconciliation", "bank_reconciliations",
    "create_budget", "budget", "budgets", "budget_vs_actual",
    "add_fixed_asset", "fixed_assets", "record_depreciation",
    "post_journal_entry_with_auto_reverse", "process_auto_reversals",
    "cash_flow_statement", "expense_report", "tax_summary", "payment_reminders",
    "subledger_ar", "subledger_ap", "cash_balance",
    "basics_enabled", "constraint_enforced", "check_entry_controls",
    "register_admin_user", "auth_login", "auth_logout", "auth_me", "require_admin_actor",
)


def basics_enabled(conn) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'acct_constraint_rules'"
                        ).fetchone() is not None


def constraint_enforced(conn, rule_name: str) -> bool:
    if not basics_enabled(conn):
        return rule_name != "cash_fund_mapping"
    row = conn.execute("SELECT is_active FROM acct_constraint_rules WHERE name = ?", (rule_name,)).fetchone()
    if row is None or not row["is_active"]:
        return False
    last = conn.execute("""SELECT action FROM acct_constraint_events WHERE rule_name = ?
                           ORDER BY id DESC LIMIT 1""", (rule_name,)).fetchone()
    return not last or last["action"] != "suspend"


def _cash_account_ids(conn) -> set[int]:
    if not basics_enabled(conn):
        row = conn.execute("SELECT id FROM acct_accounts WHERE code = '1000'").fetchone()
        return {row["id"]} if row else set()
    return {r["id"] for r in conn.execute("SELECT id FROM acct_accounts WHERE is_cash = 1")}


def cash_balance(conn, account_id: int, as_of: str | None = None, fund_id: int | None = None) -> dict:
    _g["_lookup_id"]("account", account_id)
    as_of = _g["_as_of"](as_of)
    sql = """SELECT COALESCE(SUM(l.debit_cents), 0) - COALESCE(SUM(l.credit_cents), 0) AS balance
             FROM acct_journal_lines l
             JOIN acct_journal_entries e ON e.id = l.entry_id
             WHERE l.account_id = ? AND e.entry_date <= ?"""
    args = [account_id, as_of]
    if fund_id is not None:
        sql += " AND l.fund_id = ?"
        args.append(fund_id)
    bal = conn.execute(sql, args).fetchone()["balance"]
    return {"account_id": account_id, "as_of": as_of, "fund_id": fund_id, "balance_cents": bal}


def _cash_pairs_from_lines(conn, lines) -> set[tuple[int, int]]:
    """(cash_account_id, fund_id) touched by lines."""
    default = _g["default_fund_id"](conn) if _g["_funds_enabled"](conn) else 1
    cash_ids = _cash_account_ids(conn)
    out = set()
    for line in lines:
        if line["account_id"] not in cash_ids:
            continue
        fid = line.get("fund_id", default)
        out.add((line["account_id"], fid))
    return out


def check_entry_controls(conn, lines, entry_date, source=None, *, skip_restricted_check=False,
                         after_insert: bool = False) -> None:
    """Fund-capacity, non-negative cash and cash-fund mapping. Used by _insert_entry."""
    funds_on = _g["_funds_enabled"](conn)
    default_fund = _g["default_fund_id"](conn) if funds_on else None
    if not after_insert and funds_on and constraint_enforced(conn, "restricted_fund_capacity") and not skip_restricted_check:
        _g["_check_restricted_fund_spending"](conn, lines, entry_date, source)
    if not basics_enabled(conn):
        return
    if not after_insert and constraint_enforced(conn, "cash_fund_mapping"):
        _check_cash_fund_mapping(conn, lines, default_fund)
    if constraint_enforced(conn, "non_negative_cash") and after_insert:
        _check_intraday_cash_balances(conn, lines, entry_date, default_fund)


def _check_cash_fund_mapping(conn, lines, default_fund) -> None:
    cash_ids = _cash_account_ids(conn)
    for line in lines:
        if line["account_id"] not in cash_ids:
            continue
        if not line.get("credit_cents"):
            continue
        fid = line.get("fund_id", default_fund)
        fund_row = _g["_fund_row"](conn, fid)
        if fund_row["restriction_type"] == "unrestricted":
            continue
        acct = _g["_account_row"](conn, line["account_id"])
        if not acct["is_cash"]:
            raise _g["UnmappedCash"](f"account {acct['code']} is not marked as cash")
        if acct["cash_fund_id"] is None:
            raise _g["UnmappedCash"](f"cash account {acct['code']} is not mapped to a fund; "
                                     f"restricted spending is blocked")
        if acct["cash_fund_id"] != fid:
            raise _g["UnmappedCash"](f"cash account {acct['code']} is mapped to fund {acct['cash_fund_id']}, "
                                     f"not fund {fid}")


def _cash_postings_ordered(conn, account_id: int, fund_id: int):
    return conn.execute("""SELECT e.entry_date, e.id AS entry_id, l.line_no,
                                  l.debit_cents, l.credit_cents
                           FROM acct_journal_lines l
                           JOIN acct_journal_entries e ON e.id = l.entry_id
                           WHERE l.account_id = ? AND l.fund_id = ?
                           ORDER BY e.entry_date, e.id, l.line_no""",
                        (account_id, fund_id))


def _check_intraday_cash_balances(conn, lines, entry_date, default_fund) -> None:
    """Running balance after every cash line in (entry_date, entry_id, line_no) order."""
    pairs = _cash_pairs_from_lines(conn, lines)
    if not pairs:
        return
    for acct_id, fund_id in pairs:
        running = 0
        for row in _cash_postings_ordered(conn, acct_id, fund_id):
            running += row["debit_cents"] - row["credit_cents"]
            if running < 0:
                code = _g["_account_row"](conn, acct_id)["code"]
                raise _g["NegativeCash"](
                    f"cash account {code} would be {running} cents in fund {fund_id} "
                    f"after entry {row['entry_id']} line {row['line_no']} on {row['entry_date']}")


def require_admin_actor(conn, actor: str) -> None:
    try:
        _g["_auth"].require_admin_actor(conn, actor)
    except _g["_auth"].AdminRequired as exc:
        raise _g["AdminRequired"](str(exc)) from exc


def register_admin_user(conn, username: str, password: str) -> dict:
    try:
        return _g["_auth"].register_admin_user(conn, username, password)
    except _g["_auth"].AdminRequired as exc:
        raise _g["AdminRequired"](str(exc)) from exc


def auth_login(conn, username: str, password: str) -> dict:
    token = _g["_auth"].login(conn, username, password)
    return {"username": username.strip(), "session_token": token}


def auth_logout(conn, token: str) -> dict:
    _g["_auth"].logout(conn, token)
    return {"logged_out": True}


def auth_me(conn, token: str | None) -> dict:
    user = _g["_auth"].session_username(conn, token)
    if user is None:
        raise _g["AuthRequired"]("login required")
    return {"username": user, "is_admin": True}


def map_cash_account(conn, idempotency_key: str, account_id: int, fund_id: int | None, *,
                     actor: str | None = None, is_cash: bool = True) -> dict:
    if _g["_auth"].auth_enabled(conn):
        require_admin_actor(conn, actor or "")
    _g["_positive_int"]("account_id", account_id)
    if fund_id is not None:
        _g["_positive_int"]("fund_id", fund_id)

    def work():
        row = _g["_account_row"](conn, account_id)
        if row["account_type"] != "asset" or row["role"] is not None:
            raise _g["InvalidState"]("only a non-control asset account can be cash")
        if fund_id is not None:
            _g["_fund_row"](conn, fund_id)
        conn.execute("UPDATE acct_accounts SET is_cash = ?, cash_fund_id = ? WHERE id = ?",
                     (int(is_cash), fund_id, account_id))
        return _g["account"](conn, account_id)

    payload = {"account_id": account_id, "fund_id": fund_id, "is_cash": is_cash}
    return _g["_run"](conn, idempotency_key, "map_cash_account", payload, work)


def constraint_rules(conn) -> list[dict]:
    if not basics_enabled(conn):
        return []
    out = []
    for row in conn.execute("SELECT * FROM acct_constraint_rules ORDER BY name"):
        enforced = constraint_enforced(conn, row["name"])
        out.append({"name": row["name"], "description": row["description"],
                    "is_active": bool(row["is_active"]), "enforced": enforced})
    return out


def constraint_events(conn, rule_name: str | None = None) -> list[dict]:
    if not basics_enabled(conn):
        return []
    sql = "SELECT * FROM acct_constraint_events"
    args = []
    if rule_name is not None:
        rule_name = _g["_clean_text"]("rule_name", rule_name)
        sql += " WHERE rule_name = ?"
        args.append(rule_name)
    return [{"event_id": r["id"], "rule_name": r["rule_name"], "action": r["action"], "actor": r["actor"],
             "reason": r["reason"], "created_at": r["created_at"]}
            for r in conn.execute(sql + " ORDER BY id", args)]


def suspend_constraint(conn, idempotency_key: str, rule_name: str, actor: str, reason: str) -> dict:
    rule_name = _g["_clean_text"]("rule_name", rule_name)
    actor = _g["_clean_text"]("actor", actor)
    reason = _g["_clean_text"]("reason", reason, _g["MAX_LONG_TEXT"])
    require_admin_actor(conn, actor)
    if rule_name not in _g["CONSTRAINT_RULES"]:
        raise ValueError(f"rule_name must be one of {', '.join(_g['CONSTRAINT_RULES'])}")

    def work():
        if not conn.execute("SELECT 1 FROM acct_constraint_rules WHERE name = ?", (rule_name,)).fetchone():
            raise _g["NotFound"](f"no constraint rule {rule_name!r}")
        if not constraint_enforced(conn, rule_name):
            raise _g["InvalidState"](f"rule {rule_name!r} is already suspended")
        conn.execute("""INSERT INTO acct_constraint_events (rule_name, action, actor, reason, idempotency_key)
                        VALUES (?, 'suspend', ?, ?, ?)""",
                     (rule_name, actor, reason, idempotency_key))
        return {"rule_name": rule_name, "suspended": True}

    return _g["_run"](conn, idempotency_key, "suspend_constraint",
                     {"rule_name": rule_name, "actor": actor, "reason": reason}, work)


def reinstate_constraint(conn, idempotency_key: str, rule_name: str, actor: str, reason: str) -> dict:
    rule_name = _g["_clean_text"]("rule_name", rule_name)
    actor = _g["_clean_text"]("actor", actor)
    reason = _g["_clean_text"]("reason", reason, _g["MAX_LONG_TEXT"])
    require_admin_actor(conn, actor)

    def work():
        if constraint_enforced(conn, rule_name):
            raise _g["InvalidState"](f"rule {rule_name!r} is not suspended")
        conn.execute("""INSERT INTO acct_constraint_events (rule_name, action, actor, reason, idempotency_key)
                        VALUES (?, 'reinstate', ?, ?, ?)""",
                     (rule_name, actor, reason, idempotency_key))
        return {"rule_name": rule_name, "suspended": False}

    return _g["_run"](conn, idempotency_key, "reinstate_constraint",
                     {"rule_name": rule_name, "actor": actor, "reason": reason}, work)


def auto_approve_policy(conn) -> dict:
    if not basics_enabled(conn):
        return {"bill_payment_threshold_cents": 0, "invoice_payment_threshold_cents": 0}
    row = conn.execute("SELECT * FROM acct_auto_approve_policy WHERE id = 1").fetchone()
    return {"bill_payment_threshold_cents": row["bill_payment_threshold_cents"],
            "invoice_payment_threshold_cents": row["invoice_payment_threshold_cents"]}


def set_auto_approve_policy(conn, idempotency_key: str, *, bill_payment_threshold_cents: int,
                            invoice_payment_threshold_cents: int, actor: str | None = None) -> dict:
    if actor is not None:
        require_admin_actor(conn, actor)
    elif _g["_auth"].auth_enabled(conn):
        require_admin_actor(conn, "")
    bill_payment_threshold_cents = _g["_cents"]("bill_payment_threshold_cents", bill_payment_threshold_cents,
                                                allow_zero=True)
    invoice_payment_threshold_cents = _g["_cents"]("invoice_payment_threshold_cents",
                                                    invoice_payment_threshold_cents, allow_zero=True)

    def work():
        conn.execute("""UPDATE acct_auto_approve_policy SET bill_payment_threshold_cents = ?,
                        invoice_payment_threshold_cents = ? WHERE id = 1""",
                     (bill_payment_threshold_cents, invoice_payment_threshold_cents))
        return auto_approve_policy(conn)

    payload = {"bill_payment_threshold_cents": bill_payment_threshold_cents,
               "invoice_payment_threshold_cents": invoice_payment_threshold_cents}
    return _g["_run"](conn, idempotency_key, "set_auto_approve_policy", payload, work)


def auto_record_bill_payment(conn, bill_id: int, amount_cents: int, payment_date: str,
                             paid_from_account_id: int, idempotency_key: str, reference=None):
    policy = auto_approve_policy(conn)
    if amount_cents > policy["bill_payment_threshold_cents"]:
        raise _g["ApprovalRequired"](f"bill payment {amount_cents} cents exceeds auto-approve threshold "
                                     f"{policy['bill_payment_threshold_cents']}")
    return _g["record_bill_payment"](conn, bill_id, amount_cents, payment_date, paid_from_account_id,
                                     idempotency_key, reference)


def auto_record_invoice_payment(conn, invoice_id: int, amount_cents: int, payment_date: str,
                                deposit_account_id: int, idempotency_key: str, reference=None):
    policy = auto_approve_policy(conn)
    if amount_cents > policy["invoice_payment_threshold_cents"]:
        raise _g["ApprovalRequired"](f"invoice payment {amount_cents} cents exceeds auto-approve threshold "
                                     f"{policy['invoice_payment_threshold_cents']}")
    return _g["record_invoice_payment"](conn, invoice_id, amount_cents, payment_date, deposit_account_id,
                                        idempotency_key, reference)


def _scoped_dedupe_key(cash_account_id: int, fitid: str) -> str:
    return f"{cash_account_id}:{fitid}"


def _line_dedupe_hash(cash_account_id: int, transaction_date: str, amount_cents: int, description: str) -> str:
    payload = f"{cash_account_id}|{transaction_date}|{amount_cents}|{description}"
    return _scoped_dedupe_key(cash_account_id, "hash:" + hashlib.sha256(payload.encode()).hexdigest())


def create_bank_link(conn, idempotency_key: str, display_name: str, link_kind: str, ledger_account_id: int,
                     fund_id: int | None = None) -> dict:
    display_name = _g["_clean_text"]("display_name", display_name)
    if link_kind not in ("bank", "card"):
        raise ValueError("link_kind must be bank or card")
    _g["_positive_int"]("ledger_account_id", ledger_account_id)
    if fund_id is not None:
        _g["_positive_int"]("fund_id", fund_id)

    def work():
        acct = _g["_account_row"](conn, ledger_account_id)
        if link_kind == "bank":
            if not acct["is_cash"]:
                raise _g["InvalidState"]("bank link needs a cash asset account")
        else:
            if acct["account_type"] != "liability":
                raise _g["InvalidState"]("card link needs a liability account")
        if fund_id is not None:
            _g["_fund_row"](conn, fund_id)
        link_id = conn.execute("""INSERT INTO acct_bank_links
            (display_name, link_kind, ledger_account_id, fund_id, idempotency_key)
            VALUES (?, ?, ?, ?, ?)""",
                               (display_name, link_kind, ledger_account_id, fund_id, idempotency_key)).lastrowid
        return _bank_link_dict(conn, link_id)

    return _g["_run"](conn, idempotency_key, "create_bank_link",
                     {"display_name": display_name, "link_kind": link_kind, "ledger_account_id": ledger_account_id},
                     work)


def _bank_link_dict(conn, link_id: int) -> dict:
    row = conn.execute("SELECT * FROM acct_bank_links WHERE id = ?", (link_id,)).fetchone()
    if row is None:
        raise _g["NotFound"](f"no bank link {link_id}")
    return dict(row)


def bank_links(conn, active_only: bool = True) -> list[dict]:
    sql = "SELECT id FROM acct_bank_links"
    if active_only:
        sql += " WHERE is_active = 1"
    return [_bank_link_dict(conn, r["id"]) for r in conn.execute(sql + " ORDER BY id")]


def import_bank_file(conn, idempotency_key: str, cash_account_id: int, imported_on: str, file_text: str, *,
                     format: str = "csv", filename: str | None = None, bank_link_id: int | None = None) -> dict:
    if format == "csv":
        return import_bank_csv(conn, idempotency_key, cash_account_id, imported_on, file_text, filename=filename,
                               bank_link_id=bank_link_id)
    if format in ("ofx", "qfx"):
        lines = _parse_ofx(file_text)
        return _import_bank_lines(conn, idempotency_key, cash_account_id, imported_on, lines, format=format,
                                  filename=filename, bank_link_id=bank_link_id)
    if format == "qif":
        lines = _parse_qif(file_text)
        return _import_bank_lines(conn, idempotency_key, cash_account_id, imported_on, lines, format=format,
                                  filename=filename, bank_link_id=bank_link_id)
    raise ValueError("format must be csv, ofx, qfx or qif")


def import_bank_csv(conn, idempotency_key: str, cash_account_id: int, imported_on: str, csv_text: str,
                    filename: str | None = None, bank_link_id: int | None = None) -> dict:
    _g["_positive_int"]("cash_account_id", cash_account_id)
    _g["_date"]("imported_on", imported_on)
    if filename is not None:
        filename = _g["_clean_text"]("filename", filename)
    lines = _parse_bank_csv(csv_text)
    return _import_bank_lines(conn, idempotency_key, cash_account_id, imported_on, lines, format="csv",
                              filename=filename, bank_link_id=bank_link_id)


def _import_bank_lines(conn, idempotency_key, cash_account_id, imported_on, lines, *, format, filename, bank_link_id):
    if not lines:
        raise ValueError("import file has no transactions")
    if bank_link_id is not None:
        _bank_link_dict(conn, bank_link_id)

    def work():
        import_id = conn.execute("""INSERT INTO acct_bank_imports (cash_account_id, imported_on, filename,
                                                                   idempotency_key, format, bank_link_id)
                                    VALUES (?, ?, ?, ?, ?, ?)""",
                                 (cash_account_id, imported_on, filename, idempotency_key, format,
                                  bank_link_id)).lastrowid
        inserted = 0
        for i, line in enumerate(lines, start=1):
            raw_dedupe = line.get("dedupe_key")
            dedupe = (_scoped_dedupe_key(cash_account_id, raw_dedupe) if raw_dedupe
                      else _line_dedupe_hash(cash_account_id, line["transaction_date"], line["amount_cents"],
                                            line["description"]))
            if conn.execute("SELECT 1 FROM acct_bank_import_lines WHERE dedupe_key = ?", (dedupe,)).fetchone():
                continue
            conn.execute("""INSERT INTO acct_bank_import_lines (import_id, line_no, transaction_date,
                                                                amount_cents, description, dedupe_key)
                            VALUES (?, ?, ?, ?, ?, ?)""",
                         (import_id, i, line["transaction_date"], line["amount_cents"], line["description"], dedupe))
            inserted += 1
        out = bank_import(conn, import_id)
        out["inserted_lines"] = inserted
        out["skipped_duplicates"] = len(lines) - inserted
        return out

    command = "import_bank_csv" if format == "csv" else "import_bank_file"
    return _g["_run"](conn, idempotency_key, command,
                     {"cash_account_id": cash_account_id, "imported_on": imported_on, "format": format,
                      "line_count": len(lines)}, work)


def _parse_bank_csv(csv_text: str) -> list[dict]:
    """Expects header: date,amount_cents,description (amount negative = debit from bank)."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    if not reader.fieldnames:
        raise ValueError("CSV needs a header row")
    fields = {f.lower().strip() for f in reader.fieldnames}
    for need in ("date", "amount_cents", "description"):
        if need not in fields and need.replace("_", "") not in {x.replace("_", "") for x in fields}:
            raise ValueError(f"CSV header must include date, amount_cents and description; got {reader.fieldnames}")
    out = []
    for row in reader:
        d = row.get("date") or row.get("Date")
        amt = row.get("amount_cents") or row.get("amount") or row.get("Amount")
        desc = row.get("description") or row.get("Description")
        _g["_date"]("date", d)
        out.append({"transaction_date": d,
                    "amount_cents": int(amt),
                    "description": _g["_clean_text"]("description", desc)})
    return out


def _amount_cents(raw) -> int:
    """Decimal amount text to integer cents, rounded half up on the digits as
    written. Float multiplication misrounds e.g. 1.005 (100.49999... in
    binary) down to 100 cents."""
    try:
        value = Decimal(str(raw).strip().replace(",", ""))
    except InvalidOperation:
        raise ValueError(f"invalid amount {raw!r}") from None
    if not value.is_finite():
        raise ValueError(f"invalid amount {raw!r}")
    return int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

def _parse_ofx(text: str) -> list[dict]:
    """Minimal OFX 1.x STMTTRN parser (educational; no live bank API)."""
    start = text.find("<STMTTRN>")
    if start < 0:
        raise ValueError("OFX/QFX has no STMTTRN transactions")
    chunk = text[start:]
    out = []
    pos = 0
    while True:
        txn_start = chunk.find("<STMTTRN>", pos)
        if txn_start < 0:
            break
        txn_end = chunk.find("</STMTTRN>", txn_start)
        if txn_end < 0:
            break
        block = chunk[txn_start:txn_end]
        pos = txn_end + 9

        def _tag(name: str) -> str | None:
            open_tag = f"<{name}>"
            close_tag = f"</{name}>"
            i = block.find(open_tag)
            if i < 0:
                return None
            j = block.find(close_tag, i)
            if j < 0:
                j = block.find("<", i + len(open_tag))
                return block[i + len(open_tag): j].strip() if j > i else None
            return block[i + len(open_tag): j].strip()

        dt = _tag("DTPOSTED") or _tag("DTUSER")
        if not dt:
            continue
        date_part = dt[:8]
        d = f"{date_part[0:4]}-{date_part[4:6]}-{date_part[6:8]}"
        _g["_date"]("date", d)
        amt_raw = _tag("TRNAMT") or "0"
        try:
            cents = _amount_cents(amt_raw)
        except ValueError:
            raise ValueError(f"invalid TRNAMT {amt_raw!r}")
        desc = _tag("NAME") or _tag("MEMO") or "OFX transaction"
        fitid = _tag("FITID")
        line = {"transaction_date": d, "amount_cents": cents,
                "description": _g["_clean_text"]("description", desc)}
        if fitid:
            line["dedupe_key"] = f"fitid:{fitid}"
        out.append(line)
    if not out:
        raise ValueError("OFX/QFX has no parsable transactions")
    return out


def _parse_qif(text: str) -> list[dict]:
    """Minimal QIF (^-terminated records)."""
    out = []
    fields: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line == "^":
            if fields:
                out.append(_qif_record(fields))
            fields = {}
            continue
        if len(line) >= 2:
            fields[line[0]] = line[1:]
    if fields:
        out.append(_qif_record(fields))
    if not out:
        raise ValueError("QIF has no records")
    return out


def _qif_record(fields: dict[str, str]) -> dict:
    d = fields.get("D", "")
    if len(d) >= 8 and "/" in d:
        parts = d.replace("'", "").split("/")
        if len(parts) == 3:
            d = f"{parts[2]}-{int(parts[0]):02d}-{int(parts[1]):02d}"
    elif len(d) >= 8 and d[4] == "-":
        pass
    elif len(d) == 8 and d.isdigit():
        d = f"{d[0:4]}-{d[4:6]}-{d[6:8]}"
    _g["_date"]("date", d)
    amt_raw = fields.get("T") or fields.get("U") or "0"
    cents = _amount_cents(amt_raw)
    desc = fields.get("P") or fields.get("M") or "QIF transaction"
    record = {"transaction_date": d, "amount_cents": cents,
              "description": _g["_clean_text"]("description", desc)}
    if fields.get("N"):
        record["dedupe_key"] = f"qif:{fields['N']}"
    return record


def bank_import(conn, import_id: int) -> dict:
    _g["_lookup_id"]("import", import_id)
    row = conn.execute("SELECT * FROM acct_bank_imports WHERE id = ?", (import_id,)).fetchone()
    if row is None:
        raise _g["NotFound"](f"no bank import {import_id}")
    lines = [dict(r) for r in conn.execute("""SELECT id, line_no, transaction_date, amount_cents, description,
                                                     status, entry_id
                                              FROM acct_bank_import_lines WHERE import_id = ? ORDER BY line_no""",
                                          (import_id,))]
    return {"import_id": row["id"], "cash_account_id": row["cash_account_id"], "imported_on": row["imported_on"],
            "filename": row["filename"], "lines": lines}


def bank_imports(conn, cash_account_id: int | None = None) -> list[dict]:
    sql = "SELECT id FROM acct_bank_imports"
    args = []
    if cash_account_id is not None:
        sql += " WHERE cash_account_id = ?"
        args.append(cash_account_id)
    return [bank_import(conn, r["id"]) for r in conn.execute(sql + " ORDER BY id", args)]


def post_bank_import_line(conn, idempotency_key: str, line_id: int, offset_account_id: int,
                          fund_id: int | None = None, memo: str | None = None) -> dict:
    _g["_positive_int"]("line_id", line_id)
    _g["_positive_int"]("offset_account_id", offset_account_id)

    def work():
        line = conn.execute("""SELECT l.*, i.cash_account_id FROM acct_bank_import_lines l
                               JOIN acct_bank_imports i ON i.id = l.import_id WHERE l.id = ?""", (line_id,)).fetchone()
        if line is None:
            raise _g["NotFound"](f"no import line {line_id}")
        if line["status"] != "pending":
            raise _g["InvalidState"](f"import line {line_id} is {line['status']}")
        cash_account_id = line["cash_account_id"]
        amount = line["amount_cents"]
        if amount == 0:
            raise ValueError("import line amount is zero")
        if fund_id is not None:
            _g["_fund_row"](conn, fund_id)
        default_fund = _g["default_fund_id"](conn) if _g["_funds_enabled"](conn) else None
        fid = fund_id or default_fund
        memo_text = memo or line["description"]
        memo_text = _g["_clean_text"]("memo", memo_text, _g["MAX_LONG_TEXT"])
        if amount > 0:
            journal_lines = [
                {"account_id": cash_account_id, "debit_cents": amount, "fund_id": fid},
                {"account_id": offset_account_id, "credit_cents": amount, "fund_id": fid},
            ]
        else:
            amt = -amount
            journal_lines = [
                {"account_id": offset_account_id, "debit_cents": amt, "fund_id": fid},
                {"account_id": cash_account_id, "credit_cents": amt, "fund_id": fid},
            ]
        resolved = [_g["_resolve_line"](conn, ln) for ln in journal_lines]
        for i, ln in enumerate(resolved):
            ln["fund_id"] = journal_lines[i].get("fund_id")
        entry_id = _g["_insert_entry"](conn, line["transaction_date"], memo_text, "bank_import",
                                      f"import_line:{line_id}", resolved, idempotency_key)
        conn.execute("UPDATE acct_bank_import_lines SET status = 'posted', entry_id = ? WHERE id = ?",
                     (entry_id, line_id))
        return {"line_id": line_id, "entry_id": entry_id, "entry": _g["journal_entry"](conn, entry_id)}

    return _g["_run"](conn, idempotency_key, "post_bank_import_line",
                     {"line_id": line_id, "offset_account_id": offset_account_id, "fund_id": fund_id}, work)


def start_bank_reconciliation(conn, idempotency_key: str, cash_account_id: int, statement_end_date: str,
                            statement_ending_balance_cents: int) -> dict:
    _g["_positive_int"]("cash_account_id", cash_account_id)
    _g["_date"]("statement_end_date", statement_end_date)
    statement_ending_balance_cents = _g["_cents"]("statement_ending_balance_cents",
                                                    statement_ending_balance_cents, allow_zero=True)

    def work():
        if conn.execute("SELECT 1 FROM acct_bank_reconciliations WHERE cash_account_id = ? AND status = 'open'",
                        (cash_account_id,)).fetchone():
            raise _g["InvalidState"]("this cash account already has an open reconciliation")
        rid = conn.execute("""INSERT INTO acct_bank_reconciliations
                              (cash_account_id, statement_end_date, statement_ending_balance_cents,
                               idempotency_key) VALUES (?, ?, ?, ?)""",
                           (cash_account_id, statement_end_date, statement_ending_balance_cents,
                            idempotency_key)).lastrowid
        return _reconciliation_dict(conn, rid)

    payload = {"cash_account_id": cash_account_id, "statement_end_date": statement_end_date,
               "statement_ending_balance_cents": statement_ending_balance_cents}
    return _g["_run"](conn, idempotency_key, "start_bank_reconciliation", payload, work)


def complete_bank_reconciliation(conn, idempotency_key: str, reconciliation_id: int,
                                 adjustment_equity_account_id: int | None = None,
                                 fund_id: int | None = None) -> dict:
    _g["_positive_int"]("reconciliation_id", reconciliation_id)

    def work():
        rec = conn.execute("SELECT * FROM acct_bank_reconciliations WHERE id = ?", (reconciliation_id,)).fetchone()
        if rec is None:
            raise _g["NotFound"](f"no reconciliation {reconciliation_id}")
        if rec["status"] != "open":
            raise _g["InvalidState"]("reconciliation is already completed")
        book = cash_balance(conn, rec["cash_account_id"], rec["statement_end_date"])
        diff = rec["statement_ending_balance_cents"] - book["balance_cents"]
        adj_entry = None
        if diff != 0:
            if adjustment_equity_account_id is None:
                raise ValueError("adjustment_equity_account_id required when book and statement differ")
            default_fund = _g["default_fund_id"](conn) if _g["_funds_enabled"](conn) else None
            fid = fund_id or default_fund
            if diff > 0:
                lines = [{"account_id": rec["cash_account_id"], "debit_cents": diff, "fund_id": fid},
                         {"account_id": adjustment_equity_account_id, "credit_cents": diff, "fund_id": fid}]
            else:
                amt = -diff
                lines = [{"account_id": adjustment_equity_account_id, "debit_cents": amt, "fund_id": fid},
                         {"account_id": rec["cash_account_id"], "credit_cents": amt, "fund_id": fid}]
            resolved = [_g["_resolve_line"](conn, ln) for ln in lines]
            for i, ln in enumerate(resolved):
                ln["fund_id"] = lines[i].get("fund_id")
            adj_entry = _g["_insert_entry"](conn, rec["statement_end_date"], "Reconciliation adjustment",
                                            "reconciliation_adjustment", f"recon:{reconciliation_id}", resolved,
                                            idempotency_key + ":adj")
        conn.execute("""UPDATE acct_bank_reconciliations SET status = 'completed', adjustment_entry_id = ?
                        WHERE id = ?""", (adj_entry, reconciliation_id))
        return _reconciliation_dict(conn, reconciliation_id)

    return _g["_run"](conn, idempotency_key, "complete_bank_reconciliation",
                     {"reconciliation_id": reconciliation_id}, work)


def _reconciliation_dict(conn, reconciliation_id: int) -> dict:
    row = conn.execute("SELECT * FROM acct_bank_reconciliations WHERE id = ?", (reconciliation_id,)).fetchone()
    book = cash_balance(conn, row["cash_account_id"], row["statement_end_date"])
    return {"reconciliation_id": row["id"], "cash_account_id": row["cash_account_id"],
            "statement_end_date": row["statement_end_date"],
            "statement_ending_balance_cents": row["statement_ending_balance_cents"],
            "book_balance_cents": book["balance_cents"], "status": row["status"],
            "adjustment_entry_id": row["adjustment_entry_id"]}


def bank_reconciliations(conn, cash_account_id: int | None = None) -> list[dict]:
    sql = "SELECT id FROM acct_bank_reconciliations"
    args = []
    if cash_account_id is not None:
        sql += " WHERE cash_account_id = ?"
        args.append(cash_account_id)
    return [_reconciliation_dict(conn, r["id"]) for r in conn.execute(sql + " ORDER BY id", args)]


def create_budget(conn, idempotency_key: str, name: str, start_date: str, end_date: str,
                  lines: list[dict]) -> dict:
    name = _g["_clean_text"]("name", name)
    _g["_date"]("start_date", start_date)
    _g["_date"]("end_date", end_date)
    if to_date := end_date:
        if to_date < start_date:
            raise ValueError("end_date is before start_date")
    prepared = _check_budget_lines(conn, lines)

    def work():
        bid = conn.execute("""INSERT INTO acct_budgets (name, start_date, end_date, idempotency_key)
                              VALUES (?, ?, ?, ?)""", (name, start_date, end_date, idempotency_key)).lastrowid
        for line_no, line in enumerate(prepared, start=1):
            conn.execute("""INSERT INTO acct_budget_lines (budget_id, line_no, account_id, fund_id, amount_cents)
                            VALUES (?, ?, ?, ?, ?)""",
                         (bid, line_no, line["account_id"], line.get("fund_id"), line["amount_cents"]))
        return budget(conn, bid)

    return _g["_run"](conn, idempotency_key, "create_budget",
                     {"name": name, "start_date": start_date, "end_date": end_date, "lines": prepared}, work)


def _check_budget_lines(conn, lines):
    if not lines:
        raise ValueError("a budget needs at least one line")
    out = []
    for line in lines:
        aid = line.get("account_id")
        if aid is None and line.get("account_code"):
            aid = _g["_resolve_line"](conn, line)["account_id"]
        _g["_positive_int"]("account_id", aid)
        out.append({"account_id": aid, "fund_id": line.get("fund_id"),
                    "amount_cents": _g["_cents"]("amount_cents", line["amount_cents"], allow_zero=True)})
    return out


def budget(conn, budget_id: int) -> dict:
    _g["_lookup_id"]("budget", budget_id)
    row = conn.execute("SELECT * FROM acct_budgets WHERE id = ?", (budget_id,)).fetchone()
    if row is None:
        raise _g["NotFound"](f"no budget {budget_id}")
    lines = [dict(r) for r in conn.execute("""SELECT line_no, account_id, fund_id, amount_cents
                                               FROM acct_budget_lines WHERE budget_id = ? ORDER BY line_no""",
                                          (budget_id,))]
    return {"budget_id": row["id"], "name": row["name"], "start_date": row["start_date"], "end_date": row["end_date"],
            "lines": lines}


def budgets(conn) -> list[dict]:
    return [budget(conn, r["id"]) for r in conn.execute("SELECT id FROM acct_budgets ORDER BY id")]


def budget_vs_actual(conn, budget_id: int) -> dict:
    b = budget(conn, budget_id)
    rows = []
    for line in b["lines"]:
        actual = _g["_balances"](conn, b["end_date"], from_date=b["start_date"], fund_id=line["fund_id"])
        acct = actual.get(line["account_id"]) or {"balance_cents": 0}
        rows.append({"line_no": line["line_no"], "account_id": line["account_id"], "fund_id": line["fund_id"],
                     "budget_cents": line["amount_cents"], "actual_cents": acct["balance_cents"],
                     "variance_cents": line["amount_cents"] - acct["balance_cents"]})
    return {"budget_id": budget_id, "name": b["name"], "start_date": b["start_date"], "end_date": b["end_date"],
            "lines": rows}


def add_fixed_asset(conn, idempotency_key: str, name: str, asset_account_id: int,
                    accumulated_depreciation_account_id: int, depreciation_expense_account_id: int,
                    cost_cents: int, in_service_date: str, fund_id: int | None = None) -> dict:
    name = _g["_clean_text"]("name", name)
    _g["_positive_int"]("asset_account_id", asset_account_id)
    _g["_cents"]("cost_cents", cost_cents)
    _g["_date"]("in_service_date", in_service_date)

    def work():
        aid = conn.execute("""INSERT INTO acct_fixed_assets
            (name, asset_account_id, accumulated_depreciation_account_id, depreciation_expense_account_id,
             cost_cents, in_service_date, fund_id, idempotency_key)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                           (name, asset_account_id, accumulated_depreciation_account_id,
                            depreciation_expense_account_id, cost_cents, in_service_date, fund_id,
                            idempotency_key)).lastrowid
        return _fixed_asset_dict(conn, aid)

    payload = {"name": name, "cost_cents": cost_cents, "in_service_date": in_service_date}
    return _g["_run"](conn, idempotency_key, "add_fixed_asset", payload, work)


def _fixed_asset_dict(conn, asset_id: int) -> dict:
    row = conn.execute("SELECT * FROM acct_fixed_assets WHERE id = ?", (asset_id,)).fetchone()
    return dict(row)


def fixed_assets(conn, active_only: bool = False) -> list[dict]:
    sql = "SELECT id FROM acct_fixed_assets"
    if active_only:
        sql += " WHERE is_active = 1"
    return [_fixed_asset_dict(conn, r["id"]) for r in conn.execute(sql + " ORDER BY id")]


def record_depreciation(conn, idempotency_key: str, fixed_asset_id: int, entry_date: str,
                        amount_cents: int) -> dict:
    _g["_positive_int"]("fixed_asset_id", fixed_asset_id)
    _g["_cents"]("amount_cents", amount_cents)
    _g["_date"]("entry_date", entry_date)

    def work():
        fa = conn.execute("SELECT * FROM acct_fixed_assets WHERE id = ?", (fixed_asset_id,)).fetchone()
        if fa is None or not fa["is_active"]:
            raise _g["NotFound"](f"no active fixed asset {fixed_asset_id}")
        fid = fa["fund_id"] or (_g["default_fund_id"](conn) if _g["_funds_enabled"](conn) else None)
        lines = [
            {"account_id": fa["depreciation_expense_account_id"], "debit_cents": amount_cents, "fund_id": fid},
            {"account_id": fa["accumulated_depreciation_account_id"], "credit_cents": amount_cents, "fund_id": fid},
        ]
        resolved = [_g["_resolve_line"](conn, ln) for ln in lines]
        for i, ln in enumerate(resolved):
            ln["fund_id"] = lines[i].get("fund_id")
        entry_id = _g["_insert_entry"](conn, entry_date, f"Depreciation: {fa['name']}", "depreciation",
                                      f"asset:{fixed_asset_id}", resolved, idempotency_key)
        return _g["journal_entry"](conn, entry_id)

    return _g["_run"](conn, idempotency_key, "record_depreciation",
                     {"fixed_asset_id": fixed_asset_id, "entry_date": entry_date, "amount_cents": amount_cents}, work)


def post_journal_entry_with_auto_reverse(conn, idempotency_key: str, entry_date: str, memo: str, lines: list[dict],
                                         auto_reverse_on: str, source: str = "manual",
                                         source_ref: str | None = None) -> dict:
    _g["_date"]("auto_reverse_on", auto_reverse_on)
    if auto_reverse_on < entry_date:
        raise ValueError("auto_reverse_on must be on or after entry_date")
    prepared = _g["_check_lines"](lines)

    def work():
        resolved = []
        funds_on = _g["_funds_enabled"](conn)
        default_fund = _g["default_fund_id"](conn) if funds_on else None
        for line in prepared:
            merged = _g["_resolve_line"](conn, line)
            if funds_on:
                merged["fund_id"] = line.get("fund_id", default_fund)
            resolved.append(merged)
        entry_id = _g["_insert_entry"](conn, entry_date, _g["_clean_text"]("memo", memo, _g["MAX_LONG_TEXT"]),
                                       source, source_ref, resolved, idempotency_key,
                                       auto_reverse_on=auto_reverse_on)
        out = _g["journal_entry"](conn, entry_id)
        out["auto_reverse_on"] = auto_reverse_on
        return out

    payload = {"entry_date": entry_date, "memo": memo, "auto_reverse_on": auto_reverse_on, "lines": prepared,
               "source": source}
    return _g["_run"](conn, idempotency_key, "post_journal_entry_with_auto_reverse", payload, work)


def process_auto_reversals(conn, idempotency_key: str, as_of: str | None = None) -> dict:
    as_of = _g["_as_of"](as_of)

    def work():
        due = conn.execute("""SELECT e.id FROM acct_journal_entries e
                              WHERE e.auto_reverse_on IS NOT NULL AND e.auto_reverse_on <= ?
                                AND NOT EXISTS (SELECT 1 FROM acct_journal_entries r WHERE r.reverses_id = e.id)""",
                           (as_of,)).fetchall()
        reversed_ids = []
        for row in due:
            rev_key = f"{idempotency_key}:rev:{row['id']}"
            _g["_insert_reversal"](conn, row["id"], rev_key, entry_date=as_of,
                                   memo=f"Automatic reversal on {as_of}")
            conn.execute("UPDATE acct_journal_entries SET auto_reverse_on = NULL WHERE id = ?", (row["id"],))
            reversed_ids.append(row["id"])
        return {"as_of": as_of, "reversed_entry_ids": reversed_ids}

    return _g["_run"](conn, idempotency_key, "process_auto_reversals", {"as_of": as_of}, work)


def cash_flow_statement(conn, from_date: str, to_date: str) -> dict:
    _g["_date"]("from_date", from_date)
    _g["_date"]("to_date", to_date)
    pnl = _g["profit_and_loss"](conn, from_date, to_date)
    net_income = pnl["net_income_cents"]
    cash_ids = _cash_account_ids(conn)
    if not cash_ids:
        return {"from_date": from_date, "to_date": to_date, "operating_net_income_cents": net_income,
                "change_in_cash_cents": 0, "beginning_cash_cents": 0, "ending_cash_cents": 0}
    marks = ",".join("?" * len(cash_ids))
    start = _g["_add_days"](from_date, -1)
    def _cash_total(d):
        return sum(cash_balance(conn, cid, d)["balance_cents"] for cid in cash_ids)
    beginning = _cash_total(start)
    ending = _cash_total(to_date)
    return {"from_date": from_date, "to_date": to_date, "operating_net_income_cents": net_income,
            "change_in_cash_cents": ending - beginning, "beginning_cash_cents": beginning,
            "ending_cash_cents": ending}


def expense_report(conn, from_date: str, to_date: str, fund_id: int | None = None) -> dict:
    _g["_date"]("from_date", from_date)
    _g["_date"]("to_date", to_date)
    balances = _g["_balances"](conn, to_date, from_date=from_date, fund_id=fund_id)
    rows = sorted((v for v in balances.values() if v["account_type"] == "expense" and v["balance_cents"]),
                  key=lambda x: x["code"])
    return {"from_date": from_date, "to_date": to_date, "fund_id": fund_id,
            "expenses": rows, "total_cents": sum(r["balance_cents"] for r in rows)}


def tax_summary(conn, from_date: str, to_date: str) -> dict:
    if not basics_enabled(conn):
        cats = ["uncategorized"]
    else:
        cats = list(_g["TAX_CATEGORIES"]) + ["uncategorized"]
    buckets = {c: {"income_cents": 0, "expense_cents": 0} for c in cats}
    sql = """SELECT a.account_type, a.tax_category,
                    COALESCE(SUM(l.debit_cents), 0) AS debits, COALESCE(SUM(l.credit_cents), 0) AS credits
             FROM acct_accounts a
             JOIN acct_journal_lines l ON l.account_id = a.id
             JOIN acct_journal_entries e ON e.id = l.entry_id
             WHERE a.account_type IN ('income', 'expense') AND e.entry_date BETWEEN ? AND ?
             GROUP BY a.id"""
    for row in conn.execute(sql, (from_date, to_date)):
        cat = row["tax_category"] if row["tax_category"] else "uncategorized"
        if cat not in buckets:
            cat = "uncategorized"
        if row["account_type"] == "income":
            buckets[cat]["income_cents"] += row["credits"] - row["debits"]
        else:
            buckets[cat]["expense_cents"] += row["debits"] - row["credits"]
    return {"from_date": from_date, "to_date": to_date,
            "categories": [{"tax_category": k, **v} for k, v in sorted(buckets.items())]}


def payment_reminders(conn, as_of: str | None = None) -> dict:
    as_of = _g["_as_of"](as_of)
    inv = [d for d in _g["invoices"](conn, as_of=as_of, open_only=True) if d.get("effective_status") == "overdue"]
    bills = [d for d in _g["bills"](conn, as_of=as_of, open_only=True) if d.get("effective_status") == "overdue"]
    return {"as_of": as_of, "overdue_invoices": inv, "overdue_bills": bills}


def subledger_ar(conn, as_of: str | None = None) -> dict:
    as_of = _g["_as_of"](as_of)
    control = _g["_control_account"](conn, "accounts_receivable")
    bal = _g["account_balance"](conn, control["id"], as_of)
    return {"as_of": as_of, "control_account": control, "control_balance_cents": bal["balance_cents"],
            "open_invoices": _g["invoices"](conn, as_of=as_of, open_only=True)}


def subledger_ap(conn, as_of: str | None = None) -> dict:
    as_of = _g["_as_of"](as_of)
    control = _g["_control_account"](conn, "accounts_payable")
    bal = _g["account_balance"](conn, control["id"], as_of)
    return {"as_of": as_of, "control_account": control, "control_balance_cents": bal["balance_cents"],
            "open_bills": _g["bills"](conn, as_of=as_of, open_only=True)}