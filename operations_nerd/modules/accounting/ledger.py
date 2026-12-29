"""Exact ledger/document rules for a single USD business database."""
import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from psycopg.types.json import Jsonb

from .db import json_value
from .errors import AccountingError, Conflict, NotFound

MAX_MINOR = 10_000_000_000_000
MAX_QUANTITY = 1_000_000
# Fractional units (e.g. 1.5 hours) are stored exactly to four decimal places; amounts still round to whole minor units.
QUANTITY_DECIMAL_PLACES = 4
_QUANTITY_QUANTUM = Decimal("0.0001")


def parse_quantity(value):
    """Accept JSON numbers only (int or float): positive, capped, at most four decimal places."""
    if type(value) is bool:
        raise AccountingError("Document quantities must be numbers, not booleans")
    if type(value) is int:
        amount = Decimal(value)
    elif type(value) is float:
        if not math.isfinite(value):
            raise AccountingError("Document quantities must be finite numbers")
        try:
            amount = Decimal(str(value))
        except InvalidOperation:
            raise AccountingError("Document quantities must be finite numbers") from None
    else:
        raise AccountingError("Document quantities must be JSON numbers (not strings)")
    if amount <= 0 or amount > MAX_QUANTITY:
        raise AccountingError(f"Document quantities must be from 0 (exclusive) to {MAX_QUANTITY}")
    if amount != amount.quantize(_QUANTITY_QUANTUM):
        raise AccountingError(f"Document quantities support at most {QUANTITY_DECIMAL_PLACES} decimal places")
    return amount


def line_amount_minor(quantity: Decimal, unit_price_minor: int) -> int:
    """Line total in minor units: quantity * unit price, rounded half up to the nearest cent."""
    total = (quantity * Decimal(unit_price_minor)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    if total < 0 or total > MAX_MINOR:
        raise AccountingError("Money must be exact integer minor units within the supported bound")
    return int(total)


def quantity_json(value):
    """How a stored quantity is returned on the wire: whole numbers stay integers."""
    if type(value) is int:
        return value
    if isinstance(value, Decimal):
        amount = value
    elif type(value) is float:
        amount = Decimal(str(value))
    else:
        amount = Decimal(str(value))
    amount = amount.quantize(_QUANTITY_QUANTUM)
    if amount == amount.to_integral_value():
        return int(amount)
    return float(amount)


def one(conn, statement, parameters=(), label="Accounting record"):
    row = conn.execute(statement, parameters).fetchone()
    if row is None:
        raise NotFound(label + " was not found")
    return row


def day(value):
    if type(value) is date:
        return value
    try:
        result = date.fromisoformat(value)
        if result.isoformat() != value:
            raise ValueError()
        return result
    except (ValueError, TypeError):
        raise AccountingError("Use a real date in YYYY-MM-DD format") from None


def amount(value, *, zero=False):
    if type(value) is not int or not (0 if zero else 1) <= value <= MAX_MINOR:
        raise AccountingError("Money must be exact integer minor units within the supported bound")
    return value


def default_fund(conn):
    return one(conn, "SELECT * FROM accounting.funds WHERE is_default", label="General fund")


def account_role(conn, role):
    return one(conn, "SELECT * FROM accounting.accounts WHERE role=%s AND is_active ORDER BY id LIMIT 1", (role,), "Required account role")


def entry(conn, identifier):
    row = dict(one(conn, "SELECT * FROM accounting.journal_entries WHERE id=%s", (identifier,), "Journal entry"))
    row.pop("created_txid", None)
    row["lines"] = [dict(line) for line in conn.execute("""SELECT l.line_no,l.account_id,a.code,a.name,
        l.fund_id,f.code AS fund_code,l.debit_minor,l.credit_minor FROM accounting.journal_lines l
        JOIN accounting.accounts a ON a.id=l.account_id JOIN accounting.funds f ON f.id=l.fund_id
        WHERE l.entry_id=%s ORDER BY l.line_no""", (identifier,)).fetchall()]
    return json_value(row)


def post(conn, *, actor_id, request_key, entry_date, memo, lines, source="manual", source_ref=None,
         reverses_id=None, currency="USD", auto_reverse_on=None):
    if currency != "USD":
        raise AccountingError("This accounting version supports explicit USD only")
    if not isinstance(lines, list) or not 2 <= len(lines) <= 500:
        raise AccountingError("A journal entry needs 2 to 500 lines")
    general = default_fund(conn)["id"]
    normalized, debit, credit, funds = [], 0, 0, {}
    for line in lines:
        d, c = amount(line.get("debit_minor", 0), zero=True), amount(line.get("credit_minor", 0), zero=True)
        if (d > 0) == (c > 0):
            raise AccountingError("Each journal line is one debit or one credit")
        fund = line.get("fund_id") or general
        normalized.append({"account_id": line["account_id"], "fund_id": fund, "debit_minor": d, "credit_minor": c})
        debit += d
        credit += c
        funds[fund] = funds.get(fund, 0) + d - c
    if debit != credit or debit == 0 or debit > MAX_MINOR or any(funds.values()):
        raise AccountingError("Debits and credits must balance overall and within every fund")
    from . import basics as _basics
    if _basics.basics_enabled(conn):
        _basics.check_before_post(conn, normalized, general)
    rev_on = day(auto_reverse_on) if auto_reverse_on is not None else None
    identifier = conn.execute("""INSERT INTO accounting.journal_entries
        (entry_date,memo,source,source_ref,currency,total_minor,reverses_id,actor_id,request_key,auto_reverse_on)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (day(entry_date), memo, source, source_ref, currency, debit, reverses_id, actor_id, request_key,
         rev_on)).fetchone()["id"]
    for number, line in enumerate(normalized, 1):
        conn.execute("""INSERT INTO accounting.journal_lines(entry_id,line_no,account_id,fund_id,debit_minor,credit_minor)
            VALUES(%s,%s,%s,%s,%s,%s)""", (identifier, number, line["account_id"], line["fund_id"], line["debit_minor"], line["credit_minor"]))
    return entry(conn, identifier)


def reverse(conn, *, entry_id, entry_date, reason, actor_id, request_key, from_document=False):
    original = entry(conn, entry_id)
    if original["source"] in ("invoice", "bill", "invoice_payment", "bill_payment") and not from_document:
        raise Conflict("Document and payment entries need the corresponding void or refund workflow")
    if conn.execute("SELECT 1 FROM accounting.journal_entries WHERE reverses_id=%s", (entry_id,)).fetchone():
        raise Conflict("This entry already has a reversal")
    if day(entry_date) < day(original["entry_date"]):
        raise AccountingError("A reversal cannot predate its original entry")
    lines = [{"account_id": line["account_id"], "fund_id": line["fund_id"],
              "debit_minor": line["credit_minor"], "credit_minor": line["debit_minor"]} for line in original["lines"]]
    return post(conn, actor_id=actor_id, request_key=request_key, entry_date=entry_date, memo=reason,
                lines=lines, source="reversal", source_ref=str(entry_id), reverses_id=entry_id)


def document(conn, identifier, *, as_of=None):
    row = dict(one(conn, "SELECT * FROM accounting.documents WHERE id=%s", (identifier,), "Invoice or bill"))
    row.pop("created_txid", None)
    cutoff = day(as_of) if as_of else datetime.now(timezone.utc).date()
    row["lines"] = []
    for line in conn.execute("""SELECT l.*,a.code AS account_code,a.name AS account_name
        FROM accounting.document_lines l JOIN accounting.accounts a ON a.id=l.account_id
        WHERE l.document_id=%s ORDER BY l.line_no""", (identifier,)).fetchall():
        item = dict(line)
        item["quantity"] = quantity_json(item["quantity"])
        row["lines"].append(item)
    row["payments"] = [dict(payment) for payment in conn.execute("SELECT * FROM accounting.payments WHERE document_id=%s ORDER BY payment_date,id", (identifier,)).fetchall()]
    row["paid_minor"] = sum(payment["amount_minor"] for payment in row["payments"] if payment["payment_date"] <= cutoff)
    # A later void must not erase the document from an earlier dated report.
    if row["status"] == "void" and row["posted_entry_id"] is not None:
        void_date = one(conn, "SELECT entry_date FROM accounting.journal_entries WHERE id=%s", (row["void_entry_id"],))["entry_date"]
        if cutoff < void_date:
            row["status"] = "posted"
    row["remaining_minor"] = row["total_minor"] - row["paid_minor"] if row["status"] == "posted" else 0
    if row["status"] == "posted" and row["remaining_minor"] == 0:
        row["status"] = "paid"
    row["party_name"] = row["party_snapshot"].get("name")
    return json_value(row)


def create_document(conn, *, kind, actor_id, request_key, party_entity_key, party_snapshot,
                    number, party_record_id, issue_date, due_date, currency, lines, fund_id=None):
    if currency != "USD":
        raise AccountingError("This accounting version supports explicit USD only")
    issue, due = day(issue_date), day(due_date)
    if due < issue:
        raise AccountingError("A document due date cannot precede its issue date")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 500:
        raise AccountingError("A document needs 1 to 500 lines")
    total = 0
    normalized = []
    for line in lines:
        quantity = line["quantity"] if isinstance(line["quantity"], Decimal) else parse_quantity(line["quantity"])
        unit = amount(line["unit_price_minor"], zero=True)
        line_amount = line_amount_minor(quantity, unit)
        normalized.append({**line, "quantity": quantity, "unit_price_minor": unit, "amount_minor": line_amount})
        total += line_amount
    amount(total)
    fund = fund_id or default_fund(conn)["id"]
    if not one(conn, "SELECT is_active FROM accounting.funds WHERE id=%s", (fund,), "Fund")["is_active"]:
        raise AccountingError("Use an active fund")
    identifier = conn.execute("""INSERT INTO accounting.documents(kind,number,party_entity_key,party_record_id,
        party_snapshot,issue_date,due_date,currency,fund_id,total_minor,actor_id,request_key)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (kind, number, party_entity_key, party_record_id, Jsonb(party_snapshot), issue, due, currency, fund, total, actor_id, request_key)).fetchone()["id"]
    for number, line in enumerate(normalized, 1):
        conn.execute("""INSERT INTO accounting.document_lines(document_id,line_no,description,quantity,unit_price_minor,amount_minor,account_id)
            VALUES(%s,%s,%s,%s,%s,%s,%s)""", (identifier, number, line["description"], line["quantity"], line["unit_price_minor"],
            line["amount_minor"], line["account_id"]))
    return document(conn, identifier)


def post_document(conn, *, kind, document_id, actor_id, request_key, party_snapshot):
    row = one(conn, "SELECT * FROM accounting.documents WHERE id=%s AND kind=%s FOR UPDATE", (document_id, kind), "Document")
    if row["status"] != "draft":
        raise Conflict("Only a draft document can be posted")
    control = account_role(conn, "accounts_receivable" if kind == "invoice" else "accounts_payable")
    lines = [dict(line) for line in conn.execute("SELECT * FROM accounting.document_lines WHERE document_id=%s ORDER BY line_no", (document_id,)).fetchall()]
    debit_control = kind == "invoice"
    journal = [{"account_id": control["id"], "fund_id": row["fund_id"],
                "debit_minor": row["total_minor"] if debit_control else 0,
                "credit_minor": 0 if debit_control else row["total_minor"]}]
    journal += [{"account_id": line["account_id"], "fund_id": row["fund_id"],
                 "debit_minor": 0 if debit_control else line["amount_minor"],
                 "credit_minor": line["amount_minor"] if debit_control else 0} for line in lines if line["amount_minor"]]
    posted = post(conn, actor_id=actor_id, request_key=request_key, entry_date=row["issue_date"],
                  memo=f"{kind.title()} {row['number']}", lines=journal, source=kind, source_ref=str(document_id))
    conn.execute("UPDATE accounting.documents SET status='posted',posted_entry_id=%s,party_snapshot=%s WHERE id=%s",
                 (posted["id"], Jsonb(party_snapshot), document_id))
    return document(conn, document_id)


def average_purchase_cost(conn, inventory_account_id):
    """Average unit cost in minor units of every posted, non-void bill line booked to the inventory account."""
    row = conn.execute("""SELECT COALESCE(sum(l.amount_minor),0) AS total, COALESCE(sum(l.quantity),0) AS units
        FROM accounting.document_lines l JOIN accounting.documents d ON d.id=l.document_id
        WHERE d.kind='bill' AND d.status NOT IN('draft','void') AND l.account_id=%s""", (inventory_account_id,)).fetchone()
    units = Decimal(str(row["units"]))
    total = int(row["total"])
    if units == 0 or total == 0:
        return None
    average = (Decimal(total) / units).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(average)


def post_invoice_cogs(conn, *, document_id, lines, entry_date, actor_id, request_key, confirm_existing_manual_cogs=False):
    """Record cost of goods sold for the goods on a posted invoice: debit COGS, credit Inventory.

    Each requested invoice line is costed at its own unit cost, or at the average purchase cost when none is given.
    One COGS entry per invoice (the ledger enforces it). Nothing is costed silently: the caller names the lines."""
    doc = one(conn, "SELECT * FROM accounting.documents WHERE id=%s AND kind='invoice' FOR UPDATE", (document_id,), "Invoice")
    if doc["status"] not in ("posted", "paid"):
        raise Conflict("Cost of goods sold needs a posted invoice")
    when = day(entry_date) if entry_date else doc["issue_date"]
    if when < doc["issue_date"]:
        raise AccountingError("Cost of goods sold cannot predate the invoice")
    if not isinstance(lines, list) or not lines:
        raise AccountingError("Name the invoice lines that are goods")
    numbers = [line["line_no"] for line in lines]
    if len(set(numbers)) != len(numbers):
        raise AccountingError("Each invoice line can be costed once")
    # An explicit manual_cogs link blocks even with confirm_existing_manual_cogs: the caller linked that
    # journal to this invoice, so it is for this sale, not another one.
    # A reversed journal no longer records the cost: the sale can be costed again after the correction.
    if conn.execute("""SELECT 1 FROM accounting.journal_entries e WHERE e.source='manual' AND e.source_ref IN (%s,%s)
            AND NOT EXISTS (SELECT 1 FROM accounting.journal_entries r WHERE r.reverses_id=e.id)""",
                    (f"cogs:{document_id}", f"manual_cogs:{document_id}")).fetchone():
        raise Conflict("Cost of goods sold is already recorded for this invoice")
    cogs = account_role(conn, "cost_of_goods")
    inventory = account_role(conn, "inventory")
    if not confirm_existing_manual_cogs:
        # A hand-posted journal (debit COGS, credit Inventory) may already cost this sale. Posting this entry too would count it twice.
        # An earlier-dated entry counts only when its memo names the invoice number; otherwise date is the only link.
        manual = conn.execute("""SELECT e.id FROM accounting.journal_entries e
            WHERE e.source='manual' AND e.source_ref IS NULL AND e.reverses_id IS NULL
              AND (e.entry_date>=%s OR COALESCE(e.memo,'') ~* %s)
              AND NOT EXISTS(SELECT 1 FROM accounting.journal_entries r WHERE r.reverses_id=e.id)
              AND EXISTS(SELECT 1 FROM accounting.journal_lines l WHERE l.entry_id=e.id AND l.account_id=%s AND l.debit_minor>0)
              AND EXISTS(SELECT 1 FROM accounting.journal_lines l WHERE l.entry_id=e.id AND l.account_id=%s AND l.credit_minor>0)
            ORDER BY e.id""", (doc["issue_date"], r"(^|[^A-Za-z0-9-])" + re.escape(doc["number"]) + r"($|[^A-Za-z0-9.-]|\.(?![0-9]))", cogs["id"], inventory["id"])).fetchall()
        if manual:
            ids = ", ".join(str(row["id"]) for row in manual)
            raise Conflict(f"A manual cost of goods sold journal (entry {ids}) is already posted on or after this invoice date, or names this invoice in its memo; "
                           "posting this entry too could count the cost twice. Reverse it, or pass confirm_existing_manual_cogs=true if it is for another sale")
    invoice_lines = {row["line_no"]: row for row in conn.execute(
        "SELECT line_no,quantity FROM accounting.document_lines WHERE document_id=%s", (document_id,)).fetchall()}
    average = None
    total = 0
    for line in lines:
        if line["line_no"] not in invoice_lines:
            raise AccountingError(f"Invoice has no line {line['line_no']}")
        unit_cost = line.get("unit_cost_minor")
        if unit_cost is None:
            if average is None:
                average = average_purchase_cost(conn, inventory["id"])
            if average is None:
                raise AccountingError("No posted bill for inventory yet, so there is no average cost; give unit_cost_minor")
            unit_cost = average
        qty = Decimal(str(invoice_lines[line["line_no"]]["quantity"]))
        total += line_amount_minor(qty, amount(unit_cost, zero=True))
    amount(total)
    on_hand = conn.execute("""SELECT COALESCE(sum(l.debit_minor-l.credit_minor),0) AS balance FROM accounting.journal_lines l
        JOIN accounting.journal_entries e ON e.id=l.entry_id WHERE l.account_id=%s""", (inventory["id"],)).fetchone()["balance"]
    on_hand = int(on_hand)
    if total > on_hand:
        # Rounding an average cost to whole cents can overshoot by up to half a cent per unit when all stock is sold.
        slack_units = sum((Decimal(str(invoice_lines[line["line_no"]]["quantity"]))
                           for line in lines if line.get("unit_cost_minor") is None), Decimal("0"))
        slack = int((slack_units / 2).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) + 1
        if all(line.get("unit_cost_minor") is None for line in lines) and total - on_hand <= slack and on_hand > 0:
            total = on_hand
        else:
            raise Conflict("Cost of goods sold would take Inventory below zero; record the purchase first")
    return post(conn, actor_id=actor_id, request_key=request_key, entry_date=when,
                memo=f"Cost of goods sold for invoice {doc['number']}", source="manual", source_ref=f"cogs:{document_id}",
                lines=[{"account_id": cogs["id"], "fund_id": doc["fund_id"], "debit_minor": total},
                       {"account_id": inventory["id"], "fund_id": doc["fund_id"], "credit_minor": total}])


def post_manual_cogs(conn, *, invoice_id, actor_id, request_key, entry_date, memo, lines, currency="USD"):
    """Post a hand-entered cost of goods journal explicitly linked to an invoice, stamped manual_cogs:<id>.

    The link replaces the memo-and-date heuristic with an exact marker: automatic COGS refuses the invoice
    afterwards, and a second linked journal is refused here."""
    doc = one(conn, "SELECT * FROM accounting.documents WHERE id=%s AND kind='invoice'", (invoice_id,), "Invoice")
    if doc["status"] not in ("posted", "paid"):
        raise Conflict("A linked cost of goods journal needs a posted invoice")
    when = day(entry_date)
    if when < doc["issue_date"]:
        raise AccountingError("Cost of goods sold cannot predate the invoice")
    cogs = account_role(conn, "cost_of_goods")
    inventory = account_role(conn, "inventory")
    debits_cogs = any(line["account_id"] == cogs["id"] and amount(line.get("debit_minor", 0), zero=True) > 0 for line in lines)
    credits_inventory = any(line["account_id"] == inventory["id"] and amount(line.get("credit_minor", 0), zero=True) > 0 for line in lines)
    if not (debits_cogs and credits_inventory):
        raise AccountingError("A journal linked to an invoice must debit cost of goods sold and credit inventory")
    if conn.execute("""SELECT 1 FROM accounting.journal_entries e WHERE e.source='manual' AND e.source_ref IN (%s,%s)
            AND NOT EXISTS (SELECT 1 FROM accounting.journal_entries r WHERE r.reverses_id=e.id)""",
                    (f"cogs:{invoice_id}", f"manual_cogs:{invoice_id}")).fetchone():
        raise Conflict("Cost of goods sold is already recorded for this invoice")
    return post(conn, actor_id=actor_id, request_key=request_key, entry_date=when, memo=memo, lines=lines,
                source="manual", source_ref=f"manual_cogs:{invoice_id}", currency=currency)


def pay_document(conn, *, kind, document_id, amount_minor, cash_account_id, payment_date, reference, actor_id, request_key):
    row = one(conn, "SELECT * FROM accounting.documents WHERE id=%s AND kind=%s FOR UPDATE", (document_id, kind), "Document")
    paid = conn.execute("SELECT COALESCE(sum(amount_minor),0) AS paid FROM accounting.payments WHERE document_id=%s", (document_id,)).fetchone()["paid"]
    amount(amount_minor)
    if row["status"] != "posted" or amount_minor > row["total_minor"] - paid:
        raise Conflict("Payment requires a posted document and cannot exceed its remaining amount")
    if day(payment_date) < row["issue_date"]:
        raise AccountingError("Payment cannot predate the document")
    cash = one(conn, "SELECT * FROM accounting.accounts WHERE id=%s", (cash_account_id,), "Cash account")
    if cash["role"] != "cash" or not cash["is_active"]:
        raise AccountingError("Choose an active cash or bank account")
    control = account_role(conn, "accounts_receivable" if kind == "invoice" else "accounts_payable")
    payment_id = conn.execute("SELECT nextval(pg_get_serial_sequence('accounting.payments','id')) AS id").fetchone()["id"]
    receive = kind == "invoice"
    lines = [{"account_id": cash_account_id, "fund_id": row["fund_id"],
              "debit_minor": amount_minor if receive else 0, "credit_minor": 0 if receive else amount_minor},
             {"account_id": control["id"], "fund_id": row["fund_id"],
              "debit_minor": 0 if receive else amount_minor, "credit_minor": amount_minor if receive else 0}]
    posted = post(conn, actor_id=actor_id, request_key=request_key, entry_date=payment_date,
                  memo=f"Payment for {kind} {row['number']}: {reference}", lines=lines,
                  source=kind + "_payment", source_ref=str(payment_id))
    conn.execute("""INSERT INTO accounting.payments(id,document_id,amount_minor,cash_account_id,payment_date,reference,entry_id,actor_id,request_key)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""", (payment_id, document_id, amount_minor, cash_account_id,
        day(payment_date), reference, posted["id"], actor_id, request_key))
    return document(conn, document_id)


def void_document(conn, *, kind, document_id, entry_date, reason, actor_id, request_key):
    row = one(conn, "SELECT * FROM accounting.documents WHERE id=%s AND kind=%s FOR UPDATE", (document_id, kind), "Document")
    if row["status"] == "void":
        raise Conflict("Document is already void")
    if conn.execute("SELECT 1 FROM accounting.payments WHERE document_id=%s", (document_id,)).fetchone():
        raise Conflict("A paid document needs a refund or credit workflow; voiding is unavailable")
    # Voiding an invoice reverses its cost of goods either way it was recorded: the automatic entry (cogs:<id>)
    # or a journal linked to the invoice by hand (manual_cogs:<id>).
    cogs_entries = conn.execute("""SELECT e.id,e.entry_date FROM accounting.journal_entries e
            WHERE e.source='manual' AND e.source_ref IN (%s,%s)
              AND NOT EXISTS (SELECT 1 FROM accounting.journal_entries r WHERE r.reverses_id=e.id)
            ORDER BY e.id""", (f"cogs:{document_id}", f"manual_cogs:{document_id}")).fetchall() if kind == "invoice" else []
    for cogs_entry in cogs_entries:
        reverse(conn, entry_id=cogs_entry["id"], entry_date=max(day(entry_date), cogs_entry["entry_date"]), reason=f"Void invoice {row['number']}: {reason}",
                actor_id=actor_id, request_key=request_key)
    if kind == "bill" and row["posted_entry_id"] is not None:
        # Voiding a bill takes its stock out of Inventory. If that stock was already sold or costed, Inventory would go negative.
        inventory = conn.execute("SELECT id FROM accounting.accounts WHERE role='inventory' AND is_active ORDER BY id LIMIT 1").fetchone()
        if inventory is not None:
            bought = int(conn.execute("""SELECT COALESCE(sum(debit_minor-credit_minor),0) AS amount FROM accounting.journal_lines
                WHERE entry_id=%s AND account_id=%s""", (row["posted_entry_id"], inventory["id"])).fetchone()["amount"])
            on_hand = int(conn.execute("""SELECT COALESCE(sum(l.debit_minor-l.credit_minor),0) AS amount FROM accounting.journal_lines l
                JOIN accounting.journal_entries e ON e.id=l.entry_id WHERE l.account_id=%s""", (inventory["id"],)).fetchone()["amount"])
            if bought > 0 and on_hand - bought < 0:
                raise Conflict("Voiding this bill would take Inventory below zero because its stock was already sold or costed")
    reversal = None
    if row["posted_entry_id"] is not None:
        reversal = reverse(conn, entry_id=row["posted_entry_id"], entry_date=entry_date, reason=reason,
                           actor_id=actor_id, request_key=request_key, from_document=True)["id"]
    conn.execute("UPDATE accounting.documents SET status='void',void_entry_id=%s WHERE id=%s", (reversal, document_id))
    return document(conn, document_id)


def accounts(conn, cutoff):
    return [dict(row) for row in conn.execute("""SELECT a.*,COALESCE(t.debits,0)::bigint AS debit_minor,
        COALESCE(t.credits,0)::bigint AS credit_minor,
        (CASE WHEN a.account_type IN('asset','expense') THEN COALESCE(t.debits,0)-COALESCE(t.credits,0)
         ELSE COALESCE(t.credits,0)-COALESCE(t.debits,0) END)::bigint AS balance_minor
        FROM accounting.accounts a LEFT JOIN(SELECT l.account_id,sum(l.debit_minor) AS debits,sum(l.credit_minor) AS credits
        FROM accounting.journal_lines l JOIN accounting.journal_entries e ON e.id=l.entry_id WHERE e.entry_date<=%s GROUP BY l.account_id)t
        ON t.account_id=a.id ORDER BY a.code""", (cutoff,)).fetchall()]


def funds(conn, cutoff):
    result = []
    for fund in conn.execute("SELECT * FROM accounting.funds ORDER BY code").fetchall():
        values = conn.execute("""SELECT COALESCE(sum(CASE WHEN a.account_type='asset' THEN l.debit_minor-l.credit_minor ELSE 0 END),0)::bigint AS assets,
            COALESCE(sum(CASE WHEN a.account_type='liability' THEN l.credit_minor-l.debit_minor ELSE 0 END),0)::bigint AS liabilities,
            COALESCE(sum(CASE WHEN a.account_type IN('income','equity') OR a.account_type='expense' OR a.is_capital
                              THEN l.credit_minor-l.debit_minor ELSE 0 END),0)::bigint AS capacity
            FROM accounting.journal_lines l JOIN accounting.journal_entries e ON e.id=l.entry_id
            JOIN accounting.accounts a ON a.id=l.account_id WHERE l.fund_id=%s AND e.entry_date<=%s""", (fund["id"], cutoff)).fetchone()
        result.append({**dict(fund), "assets_minor": values["assets"], "liabilities_minor": values["liabilities"],
                       "net_assets_minor": values["assets"] - values["liabilities"],
                       "available_minor": None if fund["restriction_type"] == "unrestricted" else values["capacity"]})
    return result


def payment_timeliness(invoices, cutoff):
    """Amount-weighted reliability of recorded invoice payment portions.

    Overdue unpaid balances remain separate from the paid denominator. Required
    dates are also exposed as coverage, rather than silently assuming that
    undated payments arrived on time if a future migration imports legacy data.
    """
    totals = dict(invoice_count=0, invoice_total_minor=0, paid_minor=0, eligible_paid_minor=0,
        on_time_paid_minor=0, late_paid_minor=0, unknown_date_paid_minor=0,
        payment_portions_count=0, dated_payment_portions_count=0, unknown_date_portions_count=0,
        unpaid_minor=0, overdue_unpaid_minor=0)
    result = {"as_of": cutoff, "currency": "USD", "basis": "invoice_payment_portions",
              **totals, "rows": [], "customers": [], "overdue_unpaid": [],
              "quality": {"due_dates_required": True, "payment_dates_required": True,
                  "missing_due_date_invoice_count": 0, "missing_payment_date_portions_count": 0}}
    customers = {}
    for invoice in invoices:
        if invoice["status"] not in ("posted", "paid") or day(invoice["issue_date"]) > cutoff:
            continue
        party = invoice["party_record_id"]
        customer = customers.setdefault(party, {"party_record_id": party,
            "party_name": invoice["party_name"], **totals})
        due = day(invoice["due_date"]) if invoice.get("due_date") else None
        if due is None:
            result["quality"]["missing_due_date_invoice_count"] += 1
        paid = 0
        for payment in invoice["payments"]:
            actual = day(payment["payment_date"]) if payment.get("payment_date") else None
            if actual is not None and actual > cutoff:
                continue
            value = payment["amount_minor"]
            known = actual is not None and due is not None
            on_time = actual <= due if known else None
            days_late = max(0, (actual - due).days) if known else None
            paid += value
            result["rows"].append({"payment_id": payment["id"], "document_id": invoice["id"],
                "number": invoice["number"], "party_record_id": party, "party_name": invoice["party_name"],
                "due_date": due, "payment_date": actual, "amount_minor": value,
                "days_late": days_late, "on_time": on_time})
            if actual is None:
                result["quality"]["missing_payment_date_portions_count"] += 1
            for summary in (result, customer):
                summary["paid_minor"] += value
                summary["payment_portions_count"] += 1
                summary["eligible_paid_minor"] += value if known else 0
                summary["on_time_paid_minor"] += value if on_time is True else 0
                summary["late_paid_minor"] += value if on_time is False else 0
                summary["unknown_date_paid_minor"] += 0 if known else value
                summary["dated_payment_portions_count"] += int(known)
                summary["unknown_date_portions_count"] += int(not known)
        remaining = invoice["total_minor"] - paid
        overdue = remaining > 0 and due is not None and due < cutoff
        for summary in (result, customer):
            summary["invoice_count"] += 1
            summary["invoice_total_minor"] += invoice["total_minor"]
            summary["unpaid_minor"] += remaining
            summary["overdue_unpaid_minor"] += remaining if overdue else 0
        if overdue:
            result["overdue_unpaid"].append({"document_id": invoice["id"], "number": invoice["number"],
                "party_record_id": party, "party_name": invoice["party_name"], "due_date": due,
                "days_overdue": (cutoff - due).days, "remaining_minor": remaining})
    result["customers"] = list(customers.values())
    for summary in [result, *result["customers"]]:
        denominator = summary["eligible_paid_minor"]
        summary["on_time_basis_points"] = summary["on_time_paid_minor"] * 10000 // denominator if denominator else None
    return json_value(result)


def financial_reports(conn, as_of=None):
    cutoff = day(as_of) if as_of else datetime.now(timezone.utc).date()
    chart = accounts(conn, cutoff)
    totals = {kind: sum(row["balance_minor"] for row in chart if row["account_type"] == kind)
              for kind in ("asset", "liability", "equity", "income", "expense")}
    for row in chart:
        row["trial_debit_minor"] = max(0, row["debit_minor"] - row["credit_minor"])
        row["trial_credit_minor"] = max(0, row["credit_minor"] - row["debit_minor"])
    trial = {"accounts": chart, "total_debits_minor": sum(row["trial_debit_minor"] for row in chart),
             "total_credits_minor": sum(row["trial_credit_minor"] for row in chart)}
    reports = {"as_of": cutoff, "accounts": chart, "funds": funds(conn, cutoff), "trial_balance": trial,
        "balance_sheet": {"assets_minor": totals["asset"], "liabilities_minor": totals["liability"],
                          "net_assets_minor": totals["asset"] - totals["liability"],
                          "equity_and_current_profit_minor": totals["equity"] + totals["income"] - totals["expense"]},
        "income_statement": {"income_minor": totals["income"], "expense_minor": totals["expense"],
                             "profit_minor": totals["income"] - totals["expense"]}}
    documents = {"invoice": [], "bill": []}
    for row in conn.execute("SELECT id,kind FROM accounting.documents ORDER BY id").fetchall():
        documents[row["kind"]].append(document(conn, row["id"], as_of=cutoff))
    reports["invoices"], reports["bills"] = documents["invoice"], documents["bill"]
    reports["payment_timeliness"] = payment_timeliness(documents["invoice"], cutoff)
    for kind, name, control_role in (("invoice", "ar_aging", "accounts_receivable"), ("bill", "ap_aging", "accounts_payable")):
        rows = []
        for doc in documents[kind]:
            if doc["status"] not in ("posted", "paid") or day(doc["issue_date"]) > cutoff or doc["remaining_minor"] <= 0:
                continue
            late = max(0, (cutoff - day(doc["due_date"])).days)
            bucket = "current" if late == 0 else "1_30" if late <= 30 else "31_60" if late <= 60 else "61_90" if late <= 90 else "over_90"
            rows.append({"document_id": doc["id"], "number": doc["number"], "party_record_id": doc["party_record_id"],
                         "party_name": doc["party_name"], "due_date": doc["due_date"], "days_overdue": late,
                         "bucket": bucket, "remaining_minor": doc["remaining_minor"]})
        total = sum(row["remaining_minor"] for row in rows)
        control = sum(row["balance_minor"] for row in chart if row["role"] == control_role)
        reports[name] = {"rows": rows, "total_minor": total, "control_balance_minor": control, "difference_minor": control - total}
    reports["journal"] = [entry(conn, row["id"]) for row in conn.execute("SELECT id FROM accounting.journal_entries ORDER BY entry_date,id").fetchall()]
    return json_value(reports)
