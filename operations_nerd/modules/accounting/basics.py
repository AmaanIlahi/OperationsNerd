"""Accounting basics on PostgreSQL (cash mapping, constraints, bank import, budgets, reports)."""
import csv
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import io
import xml.etree.ElementTree as ET

from psycopg.types.json import Jsonb

from . import admin, journal_export, ledger
from .errors import AccountingError, Conflict, Forbidden, NotFound


def basics_enabled(conn) -> bool:
    return conn.execute("SELECT to_regclass('accounting.constraint_rules')").fetchone()["to_regclass"] is not None


def constraint_enforced(conn, rule_name: str) -> bool:
    if not basics_enabled(conn):
        return rule_name != "cash_fund_mapping"
    row = conn.execute("SELECT is_active FROM accounting.constraint_rules WHERE name=%s", (rule_name,)).fetchone()
    if row is None or not row["is_active"]:
        return False
    last = conn.execute("""SELECT action FROM accounting.constraint_events WHERE rule_name=%s
        ORDER BY id DESC LIMIT 1""", (rule_name,)).fetchone()
    return not last or last["action"] != "suspend"


def constraint_rules(conn) -> list[dict]:
    if not basics_enabled(conn):
        return []
    out = []
    for row in conn.execute("SELECT * FROM accounting.constraint_rules ORDER BY name"):
        out.append({**dict(row), "enforced": constraint_enforced(conn, row["name"])})
    return out


def constraint_events(conn, rule_name: str | None = None) -> list[dict]:
    if not basics_enabled(conn):
        return []
    sql = "SELECT * FROM accounting.constraint_events"
    args = ()
    if rule_name:
        sql += " WHERE rule_name=%s"
        args = (rule_name,)
    return [dict(row) for row in conn.execute(sql + " ORDER BY id", args)]


def map_cash_account(conn, *, account_id: int, fund_id: int | None, actor_id: int) -> dict:
    admin.require_admin(conn, actor_id)
    account = ledger.one(conn, "SELECT * FROM accounting.accounts WHERE id=%s", (account_id,), "Account")
    if account["role"] != "cash" or account["is_capital"]:
        raise AccountingError("Only an active cash control account can be fund-mapped here")
    if fund_id is not None:
        ledger.one(conn, "SELECT 1 FROM accounting.funds WHERE id=%s AND is_active", (fund_id,), "Fund")
    row = dict(conn.execute("UPDATE accounting.accounts SET cash_fund_id=%s WHERE id=%s RETURNING *",
                            (fund_id, account_id)).fetchone())
    return row


def suspend_constraint(conn, *, rule_name: str, reason: str, actor_id: int, request_key: str) -> dict:
    admin.require_admin(conn, actor_id)
    if rule_name not in ("non_negative_cash", "restricted_fund_capacity", "cash_fund_mapping"):
        raise AccountingError("Unknown constraint rule")
    if not constraint_enforced(conn, rule_name):
        raise Conflict("Rule is already suspended")
    conn.execute("""INSERT INTO accounting.constraint_events(rule_name,action,actor_id,reason,request_key)
        VALUES(%s,'suspend',%s,%s,%s)""", (rule_name, actor_id, reason, request_key))
    return {"rule_name": rule_name, "suspended": True}


def reinstate_constraint(conn, *, rule_name: str, reason: str, actor_id: int, request_key: str) -> dict:
    admin.require_admin(conn, actor_id)
    if constraint_enforced(conn, rule_name):
        raise Conflict("Rule is not suspended")
    conn.execute("""INSERT INTO accounting.constraint_events(rule_name,action,actor_id,reason,request_key)
        VALUES(%s,'reinstate',%s,%s,%s)""", (rule_name, actor_id, reason, request_key))
    return {"rule_name": rule_name, "suspended": False}


def auto_approve_policy(conn) -> dict:
    if not basics_enabled(conn):
        return {"bill_payment_threshold_minor": 0, "invoice_payment_threshold_minor": 0}
    row = conn.execute("SELECT * FROM accounting.auto_approve_policy WHERE id=1").fetchone()
    return {"bill_payment_threshold_minor": row["bill_payment_threshold_minor"],
            "invoice_payment_threshold_minor": row["invoice_payment_threshold_minor"]}


def set_auto_approve_policy(conn, *, bill_payment_threshold_minor: int, invoice_payment_threshold_minor: int, actor_id: int) -> dict:
    admin.require_admin(conn, actor_id)
    ledger.amount(bill_payment_threshold_minor, zero=True)
    ledger.amount(invoice_payment_threshold_minor, zero=True)
    conn.execute("""UPDATE accounting.auto_approve_policy SET bill_payment_threshold_minor=%s,
        invoice_payment_threshold_minor=%s WHERE id=1""", (bill_payment_threshold_minor, invoice_payment_threshold_minor))
    return auto_approve_policy(conn)


def check_before_post(conn, lines, default_fund: int) -> None:
    if not basics_enabled(conn) or not constraint_enforced(conn, "cash_fund_mapping"):
        return
    for line in lines:
        acct = ledger.one(conn, "SELECT * FROM accounting.accounts WHERE id=%s", (line["account_id"],), "Account")
        if acct["role"] != "cash" or line.get("credit_minor", 0) <= 0:
            continue
        fund = line.get("fund_id") or default_fund
        fund_row = ledger.one(conn, "SELECT restriction_type FROM accounting.funds WHERE id=%s", (fund,), "Fund")
        if fund_row["restriction_type"] == "unrestricted":
            continue
        if acct["cash_fund_id"] is None or acct["cash_fund_id"] != fund:
            raise AccountingError("Cash account is not mapped to this restricted fund")


def create_bank_link(conn, *, display_name: str, link_kind: str, ledger_account_id: int, fund_id: int | None,
                     request_key: str) -> dict:
    acct = ledger.one(conn, "SELECT * FROM accounting.accounts WHERE id=%s", (ledger_account_id,), "Account")
    if link_kind == "bank":
        if acct["role"] != "cash":
            raise AccountingError("Bank link requires a cash account")
    elif link_kind != "card" or acct["account_type"] != "liability":
        raise AccountingError("Card link requires a liability account")
    return dict(conn.execute("""INSERT INTO accounting.bank_links(display_name,link_kind,ledger_account_id,fund_id,request_key)
        VALUES(%s,%s,%s,%s,%s) RETURNING *""", (display_name, link_kind, ledger_account_id, fund_id, request_key)).fetchone())


def _parse_csv(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.strip()))
    out = []
    for row in reader:
        d = row.get("date") or row.get("Date")
        amt = int(row.get("amount_cents") or row.get("amount") or row.get("Amount"))
        desc = (row.get("description") or row.get("Description") or "").strip()
        if not d or not desc or amt == 0:
            raise AccountingError("Each CSV row needs date, amount_cents and description")
        out.append({"transaction_date": ledger.day(d), "amount_minor": amt, "description": desc,
                    "dedupe_key": row.get("fitid") or row.get("FITID")})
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
    root = ET.fromstring(text)
    out = []
    for txn in root.iter():
        if not txn.tag.upper().endswith("STMTTRN"):
            continue
        fitid = amt = date = name = None
        for child in txn:
            tag = child.tag.split("}")[-1].upper()
            if tag == "FITID":
                fitid = (child.text or "").strip()
            elif tag == "TRNAMT":
                amt = _amount_cents(child.text or "0")
            elif tag == "DTPOSTED":
                date = (child.text or "")[:8]
                date = f"{date[:4]}-{date[4:6]}-{date[6:8]}" if len(date) >= 8 else None
            elif tag in ("NAME", "MEMO"):
                name = (child.text or "").strip() or name
        if date and amt and name:
            out.append({"transaction_date": ledger.day(date), "amount_minor": amt, "description": name, "dedupe_key": fitid})
    if not out:
        raise AccountingError("OFX had no STMTTRN transactions")
    return out


def import_bank_file(conn, *, cash_account_id: int, imported_on, file_text: str, format: str,
                     filename: str | None, request_key: str, bank_link_id: int | None) -> dict:
    cash = ledger.one(conn, "SELECT * FROM accounting.accounts WHERE id=%s", (cash_account_id,), "Cash account")
    if cash["role"] != "cash":
        raise AccountingError("Import targets a cash account")
    if format == "csv":
        lines = _parse_csv(file_text)
    elif format in ("ofx", "qfx"):
        lines = _parse_ofx(file_text)
    elif format == "qif":
        lines = _parse_qif(file_text)
    else:
        raise AccountingError("format must be csv, ofx, qfx or qif")
    import_id = conn.execute("""INSERT INTO accounting.bank_imports(cash_account_id,imported_on,filename,format,
        bank_link_id,request_key) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id""",
        (cash_account_id, ledger.day(imported_on), filename, format, bank_link_id, request_key)).fetchone()["id"]
    inserted = skipped = 0
    for number, line in enumerate(lines, 1):
        dedupe = line.get("dedupe_key")
        if dedupe:
            dedupe = f"{cash_account_id}:{dedupe}"
        else:
            payload = f"{cash_account_id}|{line['transaction_date']}|{line['amount_minor']}|{line['description']}"
            dedupe = f"{cash_account_id}:hash:{hashlib.sha256(payload.encode()).hexdigest()}"
        if conn.execute("SELECT 1 FROM accounting.bank_import_lines WHERE dedupe_key=%s", (dedupe,)).fetchone():
            skipped += 1
            continue
        conn.execute("""INSERT INTO accounting.bank_import_lines(import_id,line_no,transaction_date,amount_minor,
            description,dedupe_key) VALUES(%s,%s,%s,%s,%s,%s)""",
            (import_id, number, line["transaction_date"], line["amount_minor"], line["description"], dedupe))
        inserted += 1
    import_lines = conn.execute("SELECT * FROM accounting.bank_import_lines WHERE import_id=%s ORDER BY line_no",
                                (import_id,)).fetchall()
    return {"import_id": import_id, "lines": [dict(r) for r in import_lines],
            "inserted_lines": inserted, "skipped_duplicates": skipped}


def post_bank_import_line(conn, *, line_id: int, expense_account_id: int, fund_id: int | None,
                          actor_id: int, request_key: str) -> dict:
    line = ledger.one(conn, """SELECT l.*,i.cash_account_id FROM accounting.bank_import_lines l
        JOIN accounting.bank_imports i ON i.id=l.import_id WHERE l.id=%s FOR UPDATE""", (line_id,), "Import line")
    if line["status"] != "pending":
        raise Conflict("Import line is not pending")
    amount = line["amount_minor"]
    cash_id = line["cash_account_id"]
    general = ledger.default_fund(conn)["id"]
    fund = fund_id or general
    if amount < 0:
        lines = [{"account_id": expense_account_id, "fund_id": fund, "debit_minor": -amount},
                 {"account_id": cash_id, "fund_id": fund, "credit_minor": -amount}]
    else:
        lines = [{"account_id": cash_id, "fund_id": fund, "debit_minor": amount},
                 {"account_id": expense_account_id, "fund_id": fund, "credit_minor": amount}]
    posted = ledger.post(conn, actor_id=actor_id, request_key=request_key, entry_date=line["transaction_date"],
                         memo=line["description"], lines=lines, source="bank_import", source_ref=str(line_id))
    conn.execute("UPDATE accounting.bank_import_lines SET status='posted',entry_id=%s WHERE id=%s",
                 (posted["id"], line_id))
    return posted


def create_budget(conn, *, name: str, start_date, end_date, lines: list[dict], request_key: str) -> dict:
    start, end = ledger.day(start_date), ledger.day(end_date)
    if end < start:
        raise AccountingError("Budget end date cannot precede start date")
    budget_id = conn.execute("""INSERT INTO accounting.budgets(name,start_date,end_date,request_key)
        VALUES(%s,%s,%s,%s) RETURNING id""", (name, start, end, request_key)).fetchone()["id"]
    for number, line in enumerate(lines, 1):
        acct = ledger.one(conn, "SELECT account_type FROM accounting.accounts WHERE id=%s",
                          (line["account_id"],), "Account")
        if acct["account_type"] not in ("expense", "income"):
            raise AccountingError("Budget lines use income or expense accounts")
        conn.execute("""INSERT INTO accounting.budget_lines(budget_id,line_no,account_id,fund_id,amount_minor)
            VALUES(%s,%s,%s,%s,%s)""", (budget_id, number, line["account_id"], line.get("fund_id"),
            ledger.amount(line["amount_minor"], zero=True)))
    return budget(conn, budget_id)


def budget(conn, budget_id: int) -> dict:
    row = dict(ledger.one(conn, "SELECT * FROM accounting.budgets WHERE id=%s", (budget_id,), "Budget"))
    row["lines"] = [dict(r) for r in conn.execute("""SELECT line_no,account_id,fund_id,amount_minor
        FROM accounting.budget_lines WHERE budget_id=%s ORDER BY line_no""", (budget_id,))]
    return row


def budget_vs_actual(conn, budget_id: int) -> dict:
    header = budget(conn, budget_id)
    lines = []
    for line in header["lines"]:
        params = [header["start_date"], header["end_date"], line["account_id"]]
        fund_sql = ""
        if line["fund_id"]:
            fund_sql = " AND l.fund_id=%s"
            params.append(line["fund_id"])
        actual = conn.execute(f"""SELECT COALESCE(sum(l.debit_minor-l.credit_minor),0)::bigint AS actual
            FROM accounting.journal_lines l JOIN accounting.journal_entries e ON e.id=l.entry_id
            WHERE e.entry_date BETWEEN %s AND %s AND l.account_id=%s{fund_sql}""", params).fetchone()["actual"]
        lines.append({**line, "actual_minor": actual, "variance_minor": line["amount_minor"] - actual})
    return {**header, "lines": lines}


def cash_flow_statement(conn, start_date, end_date) -> dict:
    start, end = ledger.day(start_date), ledger.day(end_date)
    cash_accounts = [r["id"] for r in conn.execute("SELECT id FROM accounting.accounts WHERE role='cash'")]
    inflows = outflows = 0
    for row in conn.execute("""SELECT l.debit_minor,l.credit_minor FROM accounting.journal_lines l
        JOIN accounting.journal_entries e ON e.id=l.entry_id
        WHERE e.entry_date BETWEEN %s AND %s AND l.account_id = ANY(%s)""", (start, end, cash_accounts)):
        inflows += row["debit_minor"]
        outflows += row["credit_minor"]
    ending = sum(r["balance_minor"] for r in ledger.accounts(conn, end) if r["role"] == "cash")
    return {"start_date": start, "end_date": end, "cash_in_minor": inflows, "cash_out_minor": outflows,
            "net_cash_minor": inflows - outflows, "ending_cash_minor": ending}


def journal_csv(conn, start_date, end_date, account_id: int | None = None) -> dict:
    """General-ledger export: one row per journal line in the date range.

    Amounts stay exact integer minor units; the payload carries debit and
    credit totals so a caller can verify the export balances before use.
    """
    start, end = ledger.day(start_date), ledger.day(end_date)
    if end < start:
        raise AccountingError("Journal export end date cannot precede start date")
    params: list = [start, end]
    account_sql = ""
    if account_id is not None:
        ledger.one(conn, "SELECT id FROM accounting.accounts WHERE id=%s",
                   (account_id,), "Account")
        account_sql = " AND l.account_id=%s"
        params.append(account_id)
    rows = [dict(row) for row in conn.execute(f"""SELECT e.id AS entry_id,e.entry_date,
        e.memo,e.source,e.source_ref,l.line_no,a.code AS account_code,
        a.name AS account_name,f.code AS fund_code,l.debit_minor,l.credit_minor
        FROM accounting.journal_entries e
        JOIN accounting.journal_lines l ON l.entry_id=e.id
        JOIN accounting.accounts a ON a.id=l.account_id
        JOIN accounting.funds f ON f.id=l.fund_id
        WHERE e.entry_date BETWEEN %s AND %s{account_sql}
        ORDER BY e.entry_date,e.id,l.line_no""", params)]
    return {"start_date": start, "end_date": end, "account_id": account_id,
            "filename": f"journal-{start.isoformat()}-to-{end.isoformat()}.csv",
            "csv": journal_export.render_journal_csv(rows),
            **journal_export.summarise_journal_rows(rows)}


def expense_report(conn, start_date, end_date) -> dict:
    start, end = ledger.day(start_date), ledger.day(end_date)
    rows = conn.execute("""SELECT a.code,a.name,sum(l.debit_minor-l.credit_minor)::bigint AS amount_minor
        FROM accounting.journal_lines l JOIN accounting.journal_entries e ON e.id=l.entry_id
        JOIN accounting.accounts a ON a.id=l.account_id
        WHERE e.entry_date BETWEEN %s AND %s AND a.account_type='expense'
        GROUP BY a.id ORDER BY a.code""", (start, end)).fetchall()
    return {"start_date": start, "end_date": end, "lines": [dict(r) for r in rows],
            "total_minor": sum(r["amount_minor"] for r in rows)}


def tax_summary(conn, start_date, end_date) -> dict:
    start, end = ledger.day(start_date), ledger.day(end_date)
    categories = {}
    for row in conn.execute("""SELECT COALESCE(a.tax_category,'none') AS tax_category,
        sum(CASE WHEN a.account_type='income' THEN l.credit_minor-l.debit_minor
             WHEN a.account_type='expense' THEN l.debit_minor-l.credit_minor ELSE 0 END)::bigint AS amount_minor
        FROM accounting.journal_lines l JOIN accounting.journal_entries e ON e.id=l.entry_id
        JOIN accounting.accounts a ON a.id=l.account_id
        WHERE e.entry_date BETWEEN %s AND %s AND a.account_type IN('income','expense')
        GROUP BY 1""", (start, end)):
        categories[row["tax_category"]] = row["amount_minor"]
    return {"start_date": start, "end_date": end, "categories": [{"tax_category": k, "amount_minor": v}
                                                                 for k, v in sorted(categories.items())]}


def _parse_qif(text: str) -> list[dict]:
    out, fields = [], {}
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
        raise AccountingError("QIF has no records")
    return out


def _qif_record(fields: dict[str, str]) -> dict:
    d = fields.get("D", "")
    if len(d) == 8 and d.isdigit():
        d = f"{d[0:4]}-{d[4:6]}-{d[6:8]}"
    day(d)
    amt_raw = fields.get("T") or fields.get("U") or "0"
    cents = _amount_cents(amt_raw)
    desc = fields.get("P") or fields.get("M") or "QIF transaction"
    record = {"transaction_date": ledger.day(d), "amount_minor": cents, "description": desc}
    if fields.get("N"):
        record["dedupe_key"] = f"qif:{fields['N']}"
    return record


def cash_balance(conn, account_id: int, as_of) -> dict:
    cutoff = ledger.day(as_of)
    bal = conn.execute("""SELECT COALESCE(sum(debit_minor-credit_minor),0)::bigint AS balance
        FROM accounting.journal_lines l JOIN accounting.journal_entries e ON e.id=l.entry_id
        WHERE l.account_id=%s AND e.entry_date<=%s""", (account_id, cutoff)).fetchone()["balance"]
    return {"account_id": account_id, "as_of": cutoff, "balance_minor": bal}


def start_bank_reconciliation(conn, *, cash_account_id: int, statement_end_date, statement_ending_balance_minor: int,
                              request_key: str) -> dict:
    ledger.one(conn, "SELECT id FROM accounting.accounts WHERE id=%s AND role='cash'", (cash_account_id,), "Cash")
    end = ledger.day(statement_end_date)
    ledger.amount(statement_ending_balance_minor, zero=True)
    if conn.execute("SELECT 1 FROM accounting.bank_reconciliations WHERE cash_account_id=%s AND status='open'",
                    (cash_account_id,)).fetchone():
        raise Conflict("This cash account already has an open reconciliation")
    rid = conn.execute("""INSERT INTO accounting.bank_reconciliations
        (cash_account_id,statement_end_date,statement_ending_balance_minor,request_key)
        VALUES(%s,%s,%s,%s) RETURNING id""",
        (cash_account_id, end, statement_ending_balance_minor, request_key)).fetchone()["id"]
    return _reconciliation_dict(conn, rid)


def complete_bank_reconciliation(conn, *, reconciliation_id: int, actor_id: int, request_key: str,
                                 adjustment_equity_account_id: int | None = None, fund_id: int | None = None) -> dict:
    rec = dict(ledger.one(conn, "SELECT * FROM accounting.bank_reconciliations WHERE id=%s",
                          (reconciliation_id,), "Reconciliation"))
    if rec["status"] != "open":
        raise Conflict("Reconciliation is already completed")
    book = cash_balance(conn, rec["cash_account_id"], rec["statement_end_date"])["balance_minor"]
    diff = rec["statement_ending_balance_minor"] - book
    if diff != 0 and adjustment_equity_account_id is None:
        raise AccountingError("adjustment_equity_account_id required when book and statement differ")
    if diff != 0:
        general = ledger.default_fund(conn)["id"]
        fund = fund_id or general
        if diff > 0:
            lines = [{"account_id": rec["cash_account_id"], "fund_id": fund, "debit_minor": diff},
                     {"account_id": adjustment_equity_account_id, "fund_id": fund, "credit_minor": diff}]
        else:
            amt = -diff
            lines = [{"account_id": adjustment_equity_account_id, "fund_id": fund, "debit_minor": amt},
                     {"account_id": rec["cash_account_id"], "fund_id": fund, "credit_minor": amt}]
        ledger.post(conn, actor_id=actor_id, request_key=request_key + ":adj", entry_date=rec["statement_end_date"],
                    memo="Reconciliation adjustment", lines=lines, source="reconciliation_adjustment",
                    source_ref=str(reconciliation_id))
    conn.execute("UPDATE accounting.bank_reconciliations SET status='completed' WHERE id=%s", (reconciliation_id,))
    return _reconciliation_dict(conn, reconciliation_id)


def _reconciliation_dict(conn, reconciliation_id: int) -> dict:
    row = dict(ledger.one(conn, "SELECT * FROM accounting.bank_reconciliations WHERE id=%s",
                          (reconciliation_id,), "Reconciliation"))
    book = cash_balance(conn, row["cash_account_id"], row["statement_end_date"])["balance_minor"]
    return {**row, "book_balance_minor": book,
            "difference_minor": row["statement_ending_balance_minor"] - book}


def post_journal_entry_with_auto_reverse(conn, *, actor_id: int, request_key: str, entry_date, memo, lines,
                                         auto_reverse_on) -> dict:
    rev = ledger.day(auto_reverse_on)
    if rev < ledger.day(entry_date):
        raise AccountingError("auto_reverse_on must be on or after entry_date")
    return ledger.post(conn, actor_id=actor_id, request_key=request_key, entry_date=entry_date, memo=memo, lines=lines,
                       auto_reverse_on=rev)


def process_auto_reversals(conn, *, actor_id: int, request_key: str, as_of) -> dict:
    cutoff = ledger.day(as_of)
    due = conn.execute("""SELECT id FROM accounting.journal_entries
        WHERE auto_reverse_on IS NOT NULL AND auto_reverse_on<=%s
          AND NOT EXISTS (SELECT 1 FROM accounting.journal_entries r WHERE r.reverses_id=journal_entries.id)""",
                       (cutoff,)).fetchall()
    reversed_ids = []
    for row in due:
        rev_key = f"{request_key}:rev:{row['id']}"
        ledger.reverse(conn, entry_id=row["id"], entry_date=cutoff, reason=f"Automatic reversal on {cutoff}",
                       actor_id=actor_id, request_key=rev_key)
        conn.execute("UPDATE accounting.journal_entries SET auto_reverse_on=NULL WHERE id=%s", (row["id"],))
        reversed_ids.append(row["id"])
    return {"as_of": cutoff, "reversed_entry_ids": reversed_ids}


def add_fixed_asset(conn, *, name: str, asset_account_id: int, accumulated_depreciation_account_id: int,
                    depreciation_expense_account_id: int, cost_minor: int, in_service_date, fund_id: int | None,
                    request_key: str) -> dict:
    ledger.amount(cost_minor)
    ins = ledger.day(in_service_date)
    aid = conn.execute("""INSERT INTO accounting.fixed_assets
        (name,asset_account_id,accumulated_depreciation_account_id,depreciation_expense_account_id,
         cost_minor,in_service_date,fund_id,request_key)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (name, asset_account_id, accumulated_depreciation_account_id, depreciation_expense_account_id,
         cost_minor, ins, fund_id, request_key)).fetchone()["id"]
    return dict(conn.execute("SELECT * FROM accounting.fixed_assets WHERE id=%s", (aid,)).fetchone())


def record_depreciation(conn, *, fixed_asset_id: int, entry_date, amount_minor: int, actor_id: int,
                        request_key: str) -> dict:
    fa = dict(ledger.one(conn, "SELECT * FROM accounting.fixed_assets WHERE id=%s AND is_active",
                         (fixed_asset_id,), "Fixed asset"))
    fund = fa["fund_id"] or ledger.default_fund(conn)["id"]
    lines = [{"account_id": fa["depreciation_expense_account_id"], "fund_id": fund, "debit_minor": amount_minor},
             {"account_id": fa["accumulated_depreciation_account_id"], "fund_id": fund, "credit_minor": amount_minor}]
    return ledger.post(conn, actor_id=actor_id, request_key=request_key, entry_date=entry_date,
                       memo=f"Depreciation: {fa['name']}", lines=lines, source="depreciation",
                       source_ref=str(fixed_asset_id))


def auto_record_bill_payment(conn, *, document_id: int, amount_minor: int, cash_account_id: int, payment_date,
                             actor_id: int, request_key: str, reference: str | None = None) -> dict:
    policy = auto_approve_policy(conn)
    if amount_minor > policy["bill_payment_threshold_minor"]:
        raise Conflict(f"Bill payment {amount_minor} exceeds auto-approve threshold "
                       f"{policy['bill_payment_threshold_minor']}")
    return ledger.pay_document(conn, kind="bill", actor_id=actor_id, request_key=request_key,
                               document_id=document_id, amount_minor=amount_minor, cash_account_id=cash_account_id,
                               payment_date=payment_date, reference=reference or request_key)


def auto_record_invoice_payment(conn, *, document_id: int, amount_minor: int, cash_account_id: int, payment_date,
                                actor_id: int, request_key: str, reference: str | None = None) -> dict:
    policy = auto_approve_policy(conn)
    if amount_minor > policy["invoice_payment_threshold_minor"]:
        raise Conflict(f"Invoice payment {amount_minor} exceeds auto-approve threshold "
                       f"{policy['invoice_payment_threshold_minor']}")
    return ledger.pay_document(conn, kind="invoice", actor_id=actor_id, request_key=request_key,
                               document_id=document_id, amount_minor=amount_minor, cash_account_id=cash_account_id,
                               payment_date=payment_date, reference=reference or request_key)


def payment_reminders(conn, as_of=None) -> dict:
    from datetime import datetime, timezone
    cutoff = ledger.day(as_of) if as_of else datetime.now(timezone.utc).date()
    invoices = [dict(d) for d in conn.execute("""SELECT * FROM accounting.documents WHERE kind='invoice'
        AND status='posted' AND due_date<%s""", (cutoff,))]
    bills = [dict(d) for d in conn.execute("""SELECT * FROM accounting.documents WHERE kind='bill'
        AND status='posted' AND due_date<%s""", (cutoff,))]
    return {"as_of": cutoff, "overdue_invoices": invoices, "overdue_bills": bills}


def _report_as_of(as_of):
    from datetime import datetime, timezone
    return ledger.day(as_of) if as_of else datetime.now(timezone.utc).date()


def subledger_ar(conn, as_of=None) -> dict:
    cutoff = _report_as_of(as_of)
    control = ledger.account_role(conn, "accounts_receivable")
    bal = cash_balance(conn, control["id"], cutoff)["balance_minor"]
    return {"as_of": cutoff, "control_account": control, "control_balance_minor": bal}


def subledger_ap(conn, as_of=None) -> dict:
    cutoff = _report_as_of(as_of)
    control = ledger.account_role(conn, "accounts_payable")
    bal = cash_balance(conn, control["id"], cutoff)["balance_minor"]
    return {"as_of": cutoff, "control_account": control, "control_balance_minor": bal}


def workspace_extras(conn) -> dict:
    if not basics_enabled(conn):
        return {}
    return {
        "constraint_rules": constraint_rules(conn),
        "constraint_events": constraint_events(conn),
        "bank_links": [dict(r) for r in conn.execute("SELECT * FROM accounting.bank_links WHERE is_active ORDER BY id")],
        "bank_import_lines": [dict(r) for r in conn.execute("""SELECT l.* FROM accounting.bank_import_lines l
            WHERE l.status='pending' ORDER BY l.id""")],
        "budgets": [dict(r) for r in conn.execute("SELECT id,name,start_date,end_date FROM accounting.budgets ORDER BY id")],
        "fixed_assets": [dict(r) for r in conn.execute("SELECT * FROM accounting.fixed_assets WHERE is_active ORDER BY id")],
        "auto_approve_policy": auto_approve_policy(conn),
    }