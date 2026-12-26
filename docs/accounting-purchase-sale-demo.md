# Playful Planet Toys: purchase and sale in Accounting (explicit actions)

This note shows what the **host PostgreSQL Accounting module** records for the
educational video story in `documentation/demo_scripts.md`: buy stock from a
supplier, pay the bill, sell to a customer, record payments, and post **explicit**
cost of goods sold. Figures below are taken from `scripts/accounting_purchase_sale_demo.py`
output (fixed dates May 2026, USD, integer minor units).

## What is wired (and what is not)

| Area | Behaviour |
|---|---|
| **Logistics ↔ Accounting** | Separate workspaces on the same business database. They share **Records** (customer/supplier masters) only. |
| **Purchases / receipts / shipments** | Update stock and operational tables only. **Do not** create bills, invoices, journals, or payments (`operations_nerd/umbrella/support.py`, Logistics guide). |
| **Inventory costing / COGS** | **One command per invoice.** `post_invoice_cogs` posts Dr COGS / Cr Inventory for the invoice lines you name, at a given unit cost or the average posted-bill cost. Logistics still never posts to Accounting; stock quantities are not tracked in the ledger. A manual journal still works. |
| **Payments** | Explicit owner commands; they record ledger entries only (no bank transfer). |
| **Out of scope** | Tax, FX, refunds, live bank feeds, payroll posting into Accounting. |

### Alignment with `demo_scripts.md`

| Logistics step (video) | Accounting entry |
|---|---|
| Approve purchase order | **None** |
| Receive 4 units, then 6 units | **None** |
| Owner posts supplier bill BILL-001 (10 × $5.05) | Dr Inventory / Cr AP |
| Record payments $20.00 and $30.50 | Dr AP / Cr Cash (each payment dated) |
| Dispatch shipments | **None** |
| Post customer invoice INV-001 (10 × $9.00, net 14) | Dr AR / Cr Sales revenue |
| Record customer payments $40.00 and $50.00 | Dr Cash / Cr AR |
| Recognise COGS at purchase cost | **Manual** Dr COGS / Cr Inventory ($50.50) |

## Scenario (minor units)

- **Opening (2026-05-01):** Dr Cash 1000 **50 000** / Cr Owner capital 3000 **50 000**
- **Bill BILL-001:** Dr Inventory 1200 **5 050** / Cr AP 2000 **5 050**
- **Bill payment 1 (2026-05-05):** Dr AP **2 000** / Cr Cash **2 000**
- **Bill payment 2 (2026-05-12):** Dr AP **3 050** / Cr Cash **3 050**
- **Invoice INV-001 (2026-05-15):** Dr AR 1100 **9 000** / Cr Sales revenue 4000 **9 000**
- **Invoice payment 1 (2026-05-20):** Dr Cash **4 000** / Cr AR **4 000**
- **Invoice payment 2 (2026-05-28):** Dr Cash **5 000** / Cr AR **5 000**
- **Manual COGS (2026-05-30):** Dr COGS 5100 **5 050** / Cr Inventory 1200 **5 050**

### After each step (demo output)

| Step | AP | AR | Cash | Inventory | Revenue | COGS |
|---|---|---|---|---|---|---|
| Opening | 0 | 0 | 50 000 | 0 | 0 | 0 |
| Post BILL-001 | 5 050 | 0 | 50 000 | 5 050 | 0 | 0 |
| Pay $20.00 | 3 050 | 0 | 48 000 | 5 050 | 0 | 0 |
| Pay $30.50 | 0 | 0 | 44 950 | 5 050 | 0 | 0 |
| Post INV-001 | 0 | 9 000 | 44 950 | 5 050 | 9 000 | 0 |
| Pay $40.00 | 0 | 5 000 | 48 950 | 5 050 | 9 000 | 0 |
| Pay $50.00 | 0 | 0 | 53 950 | 5 050 | 9 000 | 0 |
| COGS journal | 0 | 0 | 53 950 | 0 | 9 000 | 5 050 |

### Resulting reports (period 2026-05-01 … 2026-05-31)

- **Income statement:** revenue **9 000**, expenses **5 050**, profit **3 950**
- **Balance sheet:** assets **53 950**, liabilities **0**, equity + current profit **53 950**
- **Cash flow (module `cash_flow_statement`):** cash in **59 000**, cash out **5 050**, net **53 950**, ending cash **53 950**  
  (Cash in includes opening cash debit **50 000** plus customer collections **9 000**; out is supplier payments **5 050**.)

### Refusals (verified in integration tests)

- **Bill overpayment:** `record_bill_payment` with more than the remaining bill amount → **409 Conflict** (`operations_nerd/modules/accounting/ledger.py`).
- **Cash below zero:** with cash mapping enabled, a payment larger than on-hand cash → **422** (database `non_negative_cash` guard in `0004_intraday_cash_guards.sql`).
- **Unpaid posted invoice:** revenue and AR recognised; cash unchanged until payment.
- **Void draft bill:** no ledger effect; draft removed from AP aging.

## How to run

**Demo (disposable pgserver, no `.env`):**

```text
.\.venv\Scripts\python.exe scripts\accounting_purchase_sale_demo.py
```

**PostgreSQL integration** (from an LF worktree so pinned Logistics migrations match):

```text
.\.venv\Scripts\python.exe scripts\test_integration.py
```

**Module SQLite tests** (unchanged):

```text
.\.venv\Scripts\python.exe -m pytest modules/accounting -q -p no:cacheprovider
```

**Accounting purchase/sale tests only:**

```text
.\.venv\Scripts\python.exe -m unittest tests_integration.test_accounting_purchase_sale -v
```

(Requires `OPERATIONS_TEST_DATABASE_URL` or the integration runner’s environment.)

## Proof that Logistics does not auto-post

- Integration: `tests_integration/test_accounting_purchase_sale.py` (empty ledger until explicit commands; AST scan of Logistics sources; combined HTTP flow when Logistics can be enabled).
- Umbrella workflow without Accounting: `tests_integration/test_umbrella_workflow.py` (`test_complete_purchase_delivery_shipping_and_isolation`).
- Product copy: `documentation/demo_scripts.md` and `operations_nerd/umbrella/support.py` (Logistics guide string above).

## Automatic cost of goods sold (`post_invoice_cogs`)

After an invoice is posted, send `post_invoice_cogs` with the invoice `document_id` and the goods lines,
for example `{"document_id": 7, "lines": [{"line_no": 1}]}`. Optional `unit_cost_minor` per line, and optional `entry_date`
(defaults to the invoice date, never earlier).

- With no `unit_cost_minor`, the cost is the average unit cost of all posted, non-void bills booked to Inventory
  (here $50.50 / 10 = $5.05 a unit, so $50.50 for the 10 sold).
- One COGS entry per invoice. A second call is a conflict.
- Refused when the invoice is a draft, when no bill has been posted and no cost is given, or when the entry would take Inventory below zero.
- Refused when a manual COGS journal dated on or after the invoice date already exists for the same sale, so the sale is not costed twice. Pass confirm_existing_manual_cogs=true to post anyway.
- Linking a manual COGS journal to its invoice: pass `invoice_id` on `post_journal_entry` and the entry is stamped `manual_cogs:<id>`, which blocks automatic COGS for that invoice regardless of memo or date, and refuses a second linked journal. Voiding the invoice reverses the linked journal, and reversing the linked journal frees the invoice to be costed again. Known limit: a manual COGS journal posted without `invoice_id` is still matched only by memo and date, so one that neither names the invoice nor is posted on or after its date can still cost the same sale twice (a 1,000 cost shows as 1,500 in the ledger).
- Voiding an unpaid invoice also reverses its COGS entry.
- Service lines are not costed unless named.
