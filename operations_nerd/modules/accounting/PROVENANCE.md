# Accounting PostgreSQL adaptation

Reference: Daksh Agarwal's accounting PR 28, commit
`3bd40ccf56b0a827a5f53e84a0a3f248e07037f6` (November 9, 2026).
That source is a standalone SQLite ledger, document/payment system and fund
accounting implementation. Its migrations and HTTP API were not copied into
the PostgreSQL runtime. No upstream PR was merged.

Reused concepts: immutable balanced journal, reversals, draft/posted/void
documents, exact minor-unit money, derived AR/AP balances, fund-level balance,
explicit payments and idempotent commands. Parties remain authoritative core
records; document snapshots preserve financial history without another party
master. Owner IDs come from the authenticated host, never request bodies.

Corrections required by the supplied project context: net assets are assets
minus liabilities, once; designated capital-asset net debits consume restricted
capacity; releases reduce capacity and permanent releases are blocked; all
later posted dates are checked when an entry is backdated. These are enforced
by PostgreSQL deferred constraint triggers, not only Python checks.

Payment timeliness uses each recorded invoice-payment portion's actual date
against the document due date. Reports expose amount/count denominators, date
coverage and overdue unpaid balances separately; future-dated payments are
excluded from today's paid denominator. These are recorded transactions, not
verified bank receipts. Trial-balance rows expose their net debit/credit sides
in addition to gross ledger movement totals.

The initial chart is a visible prototype chart, not a jurisdiction-specific
accounting policy. One explicit currency (USD) is supported. No tax engine,
foreign exchange, payroll calculation, or live bank feeds (Plaid/TrueLayer).
Forward migration `migrations/0002_intraday_capacity.sql` aligns restricted-fund
capacity checks with SQLite migration 0006 intraday posting order. Standalone
PostgreSQL adds forward migrations `0003_accounting_basics.sql` and `0004_intraday_cash_guards.sql`:
cash-fund mapping, constraint suspend/reinstate with `actor_id`, intraday non-negative cash,
bank links and CSV/OFX/QIF import, reconciliation, budgets, auto-reverse, fixed assets,
depreciation, auto-approve payments, and reports via `basics.py` and `adapter.py` commands.
Admins are host owner
account ids in `accounting.admin_accounts` (env `ACCOUNTING_ADMIN_ACCOUNT_IDS`, default none).
SQLite also adds installer-selected admin login, bank/card links and CSV/OFX/QFX/QIF import.
for the host remain via authenticated `actor_id`, not the prototype cookie login.
refund/credit-note workflow or automatic Logistics posting is claimed. Bills
and payments are explicit owner actions. The module does not call other Nerds.
