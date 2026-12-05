"""Shared Playful Planet purchase/sale accounting scenario (HTTP adapter path)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any


OPEN_DATE = date(2026, 5, 1)
BILL_POST = OPEN_DATE
PAY_A = date(2026, 5, 5)
PAY_B = date(2026, 5, 12)
INVOICE_ISSUE = date(2026, 5, 15)
INVOICE_DUE = INVOICE_ISSUE + timedelta(days=14)
INV_PAY_A = date(2026, 5, 20)
INV_PAY_B = date(2026, 5, 28)
COGS_DATE = date(2026, 5, 30)
PERIOD_END = date(2026, 5, 31)

OPENING_MINOR = 50_000
BILL_TOTAL = 5_050
UNIT_COST = 505
QTY = 10
INVOICE_TOTAL = 9_000
UNIT_PRICE = 900
PAY_BILL_A = 2_000
PAY_BILL_B = 3_050
PAY_INV_A = 4_000
PAY_INV_B = 5_000


@dataclass
class StepSnapshot:
    name: str
    journal: list[dict]
    ap_total: int
    ar_total: int
    cash: int
    inventory: int
    cogs: int
    revenue: int
    extra: dict[str, Any] = field(default_factory=dict)


def _balance(report: dict, code: str) -> int:
    for row in report["accounts"]:
        if row["code"] == code:
            return row["balance_minor"]
    return 0


def snapshot(report: dict, name: str, **extra) -> StepSnapshot:
    return StepSnapshot(
        name=name,
        journal=list(report["journal"]),
        ap_total=report["ap_aging"]["total_minor"],
        ar_total=report["ar_aging"]["total_minor"],
        cash=_balance(report, "1000"),
        inventory=_balance(report, "1200"),
        cogs=_balance(report, "5100"),
        revenue=_balance(report, "4000"),
        extra=extra,
    )


def journal_lines_for_step(entries: list[dict], step_index: int) -> list[dict]:
    """Return lines for the entry added at step_index (0 = first posted entry)."""
    if step_index < 0 or step_index >= len(entries):
        return []
    entry = entries[step_index]
    return [
        {
            "source": entry["source"],
            "entry_date": entry["entry_date"],
            "code": line["code"],
            "debit_minor": line["debit_minor"],
            "credit_minor": line["credit_minor"],
        }
        for line in entry["lines"]
    ]


def run_accounting_scenario(accounting_fn, finance_fn, *, accounts: dict[str, int], supplier_id: int, customer_id: int,
                            map_cash) -> list[StepSnapshot]:
    map_cash()
    steps: list[StepSnapshot] = []
    accounting_fn(
        "post_journal_entry",
        {
            "entry_date": OPEN_DATE.isoformat(),
            "memo": "Opening owner capital",
            "currency": "USD",
            "lines": [
                {"account_id": accounts["1000"], "debit_minor": OPENING_MINOR},
                {"account_id": accounts["3000"], "credit_minor": OPENING_MINOR},
            ],
        },
        "opening-capital",
    )
    steps.append(snapshot(finance_fn(), "Opening capital"))
    draft = accounting_fn(
        "create_bill",
        {
            "number": "BILL-001",
            "party_record_id": supplier_id,
            "issue_date": BILL_POST.isoformat(),
            "due_date": (BILL_POST + timedelta(days=14)).isoformat(),
            "currency": "USD",
            "lines": [
                {
                    "description": "Toy stock",
                    "quantity": QTY,
                    "unit_price_minor": UNIT_COST,
                    "account_id": accounts["1200"],
                }
            ],
        },
        "bill-draft",
    )
    accounting_fn("post_bill", {"document_id": draft["id"]}, "bill-post")
    steps.append(snapshot(finance_fn(), "Post bill BILL-001"))
    accounting_fn(
        "record_bill_payment",
        {
            "document_id": draft["id"],
            "amount_minor": PAY_BILL_A,
            "cash_account_id": accounts["1000"],
            "payment_date": PAY_A.isoformat(),
            "reference": "Supplier payment 20.00",
        },
        "bill-pay-a",
    )
    steps.append(snapshot(finance_fn(), "Bill payment 20.00"))
    accounting_fn(
        "record_bill_payment",
        {
            "document_id": draft["id"],
            "amount_minor": PAY_BILL_B,
            "cash_account_id": accounts["1000"],
            "payment_date": PAY_B.isoformat(),
            "reference": "Supplier payment 30.50",
        },
        "bill-pay-b",
    )
    steps.append(snapshot(finance_fn(), "Bill payment 30.50"))
    inv = accounting_fn(
        "create_invoice",
        {
            "number": "INV-001",
            "party_record_id": customer_id,
            "issue_date": INVOICE_ISSUE.isoformat(),
            "due_date": INVOICE_DUE.isoformat(),
            "currency": "USD",
            "lines": [
                {
                    "description": "Toy order",
                    "quantity": QTY,
                    "unit_price_minor": UNIT_PRICE,
                    "account_id": accounts["4000"],
                }
            ],
        },
        "invoice-draft",
    )
    accounting_fn("post_invoice", {"document_id": inv["id"]}, "invoice-post")
    steps.append(snapshot(finance_fn(), "Post invoice INV-001"))
    accounting_fn(
        "record_invoice_payment",
        {
            "document_id": inv["id"],
            "amount_minor": PAY_INV_A,
            "cash_account_id": accounts["1000"],
            "payment_date": INV_PAY_A.isoformat(),
            "reference": "Customer payment 40.00",
        },
        "inv-pay-a",
    )
    steps.append(snapshot(finance_fn(), "Invoice payment 40.00"))
    accounting_fn(
        "record_invoice_payment",
        {
            "document_id": inv["id"],
            "amount_minor": PAY_INV_B,
            "cash_account_id": accounts["1000"],
            "payment_date": INV_PAY_B.isoformat(),
            "reference": "Customer payment 50.00",
        },
        "inv-pay-b",
    )
    steps.append(snapshot(finance_fn(), "Invoice payment 50.00"))
    accounting_fn(
        "post_journal_entry",
        {
            "entry_date": COGS_DATE.isoformat(),
            "memo": "Explicit COGS for sold toys",
            "currency": "USD",
            "lines": [
                {"account_id": accounts["5100"], "debit_minor": BILL_TOTAL},
                {"account_id": accounts["1200"], "credit_minor": BILL_TOTAL},
            ],
        },
        "cogs-manual",
    )
    steps.append(snapshot(finance_fn(), "Manual COGS journal"))
    return steps


def format_step_table(step: StepSnapshot) -> str:
    lines = [f"\n=== {step.name} ==="]
    if step.extra:
        for key, value in step.extra.items():
            lines.append(f"{key}: {value}")
    latest = step.journal[-1] if step.journal else None
    if latest:
        lines.append(f"Latest entry: {latest['source']} on {latest['entry_date']}")
        lines.append(f"{'Account':<8}{'Dr':>12}{'Cr':>12}")
        for line in latest["lines"]:
            dr = line["debit_minor"] or ""
            cr = line["credit_minor"] or ""
            lines.append(f"{line['code']:<8}{dr:>12}{cr:>12}")
    lines.append(
        f"AP {step.ap_total}  AR {step.ar_total}  Cash {step.cash}  Inv {step.inventory}  "
        f"Revenue {step.revenue}  COGS {step.cogs}"
    )
    return "\n".join(lines)