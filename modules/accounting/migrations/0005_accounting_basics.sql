-- Accounting module, migration 0005: educational features from accounting-software basics
-- (bank import/reconciliation, budgets, cash controls, audit trail for rule suspension, tax tags,
-- fixed assets, auto-approve thresholds, auto-reversing entries).

INSERT INTO acct_command_names (name) VALUES
    ('map_cash_account'),
    ('suspend_constraint'),
    ('reinstate_constraint'),
    ('set_auto_approve_policy'),
    ('import_bank_csv'),
    ('post_bank_import_line'),
    ('start_bank_reconciliation'),
    ('complete_bank_reconciliation'),
    ('create_budget'),
    ('add_fixed_asset'),
    ('record_depreciation'),
    ('post_journal_entry_with_auto_reverse'),
    ('process_auto_reversals'),
    ('auto_record_bill_payment'),
    ('auto_record_invoice_payment');

INSERT INTO acct_entry_sources (name) VALUES
    ('bank_import'),
    ('auto_payment'),
    ('reconciliation_adjustment'),
    ('depreciation'),
    ('auto_reversal');

-- Cash accounts can be mapped to a fund; unmapped cash blocks restricted-fund spending.
ALTER TABLE acct_accounts ADD COLUMN is_cash INTEGER NOT NULL DEFAULT 0 CHECK (is_cash IN (0, 1));
ALTER TABLE acct_accounts ADD COLUMN cash_fund_id INTEGER REFERENCES acct_funds (id);
ALTER TABLE acct_accounts ADD COLUMN tax_category TEXT CHECK (tax_category IS NULL
    OR tax_category IN ('taxable', 'exempt', 'sales_tax', 'none'));

CREATE TRIGGER acct_accounts_cash_mapping BEFORE UPDATE OF cash_fund_id, is_cash ON acct_accounts
WHEN NEW.is_cash = 1 AND NEW.account_type <> 'asset'
BEGIN SELECT RAISE(ABORT, 'only an asset account can be marked as cash'); END;

CREATE TRIGGER acct_accounts_cash_fund_restricted BEFORE UPDATE OF cash_fund_id ON acct_accounts
WHEN NEW.cash_fund_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM acct_funds WHERE id = NEW.cash_fund_id AND is_active = 1)
BEGIN SELECT RAISE(ABORT, 'cash_fund_id must be an active fund'); END;

CREATE TRIGGER acct_accounts_cash_not_ar BEFORE UPDATE OF is_cash ON acct_accounts
WHEN NEW.is_cash = 1 AND NEW.role IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'a control account cannot be a cash account'); END;

-- Fund rules the educational prototype enforces (suspendable with an audit trail).
CREATE TABLE acct_constraint_rules (
    name            TEXT    PRIMARY KEY CHECK (name <> ''),
    description     TEXT    NOT NULL CHECK (description <> ''),
    is_active       INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

INSERT INTO acct_constraint_rules (name, description) VALUES
    ('non_negative_cash', 'Cash in each fund must not go negative'),
    ('restricted_fund_capacity', 'Restricted funds cannot overspend available balance'),
    ('cash_fund_mapping', 'Restricted spending from cash requires a mapped cash account');

CREATE TABLE acct_constraint_events (
    id              INTEGER PRIMARY KEY,
    rule_name       TEXT    NOT NULL REFERENCES acct_constraint_rules (name),
    action          TEXT    NOT NULL CHECK (action IN ('suspend', 'reinstate')),
    actor           TEXT    NOT NULL CHECK (actor <> ''),
    reason          TEXT    NOT NULL CHECK (reason <> ''),
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    idempotency_key TEXT    NOT NULL CHECK (idempotency_key <> ''),
    UNIQUE (idempotency_key)
);

CREATE TRIGGER acct_constraint_events_no_update BEFORE UPDATE ON acct_constraint_events
BEGIN SELECT RAISE(ABORT, 'acct_constraint_events rows are immutable'); END;

CREATE TRIGGER acct_constraint_events_no_delete BEFORE DELETE ON acct_constraint_events
BEGIN SELECT RAISE(ABORT, 'acct_constraint_events rows are immutable'); END;

-- Singleton policy row (id = 1): payments at or below threshold auto-post; above needs manual approval.
CREATE TABLE acct_auto_approve_policy (
    id                              INTEGER PRIMARY KEY CHECK (id = 1),
    bill_payment_threshold_cents    INTEGER NOT NULL DEFAULT 0
        CHECK (bill_payment_threshold_cents >= 0 AND bill_payment_threshold_cents <= 10000000000000),
    invoice_payment_threshold_cents INTEGER NOT NULL DEFAULT 0
        CHECK (invoice_payment_threshold_cents >= 0 AND invoice_payment_threshold_cents <= 10000000000000)
);

INSERT INTO acct_auto_approve_policy (id) VALUES (1);

CREATE TRIGGER acct_auto_approve_policy_no_delete BEFORE DELETE ON acct_auto_approve_policy
BEGIN SELECT RAISE(ABORT, 'the auto-approve policy row stays'); END;

-- Bank CSV import batches and lines (educational, no live bank APIs).
CREATE TABLE acct_bank_imports (
    id              INTEGER PRIMARY KEY,
    cash_account_id INTEGER NOT NULL REFERENCES acct_accounts (id),
    imported_on     TEXT    NOT NULL CHECK (imported_on IS date(imported_on)
        AND substr(imported_on, 9, 2) <= substr(
            date(substr(imported_on, 1, 8) || '01', '+1 month', '-1 day'), 9, 2)),
    filename        TEXT    CHECK (filename <> ''),
    idempotency_key TEXT    NOT NULL CHECK (idempotency_key <> ''),
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (idempotency_key)
);

CREATE TRIGGER acct_bank_imports_cash_only BEFORE INSERT ON acct_bank_imports
WHEN NOT EXISTS (SELECT 1 FROM acct_accounts WHERE id = NEW.cash_account_id
                     AND is_cash = 1 AND is_active = 1)
BEGIN SELECT RAISE(ABORT, 'bank import must target an active cash account'); END;

CREATE TABLE acct_bank_import_lines (
    id              INTEGER PRIMARY KEY,
    import_id       INTEGER NOT NULL REFERENCES acct_bank_imports (id),
    line_no         INTEGER NOT NULL CHECK (line_no >= 1),
    transaction_date TEXT   NOT NULL CHECK (transaction_date IS date(transaction_date)
        AND substr(transaction_date, 9, 2) <= substr(
            date(substr(transaction_date, 1, 8) || '01', '+1 month', '-1 day'), 9, 2)),
    amount_cents    INTEGER NOT NULL CHECK (amount_cents <> 0
        AND amount_cents >= -10000000000000 AND amount_cents <= 10000000000000),
    description     TEXT    NOT NULL CHECK (description <> ''),
    status          TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending', 'posted', 'ignored')),
    entry_id        INTEGER REFERENCES acct_journal_entries (id),
    UNIQUE (import_id, line_no)
);

CREATE TRIGGER acct_bank_import_lines_no_update AFTER UPDATE ON acct_bank_import_lines
WHEN OLD.status = 'posted' AND (NEW.status <> OLD.status OR NEW.entry_id IS NOT OLD.entry_id)
BEGIN SELECT RAISE(ABORT, 'a posted import line is immutable'); END;

-- Bank reconciliation sessions (one open per cash account at a time).
CREATE TABLE acct_bank_reconciliations (
    id                          INTEGER PRIMARY KEY,
    cash_account_id             INTEGER NOT NULL REFERENCES acct_accounts (id),
    statement_end_date          TEXT    NOT NULL CHECK (statement_end_date IS date(statement_end_date)
        AND substr(statement_end_date, 9, 2) <= substr(
            date(substr(statement_end_date, 1, 8) || '01', '+1 month', '-1 day'), 9, 2)),
    statement_ending_balance_cents INTEGER NOT NULL
        CHECK (statement_ending_balance_cents >= -10000000000000
               AND statement_ending_balance_cents <= 10000000000000),
    status                      TEXT    NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'completed')),
    adjustment_entry_id         INTEGER REFERENCES acct_journal_entries (id),
    idempotency_key             TEXT    NOT NULL CHECK (idempotency_key <> ''),
    created_at                  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (idempotency_key)
);

CREATE UNIQUE INDEX acct_bank_reconciliations_open ON acct_bank_reconciliations (cash_account_id)
    WHERE status = 'open';

CREATE TRIGGER acct_bank_reconciliations_cash_only BEFORE INSERT ON acct_bank_reconciliations
WHEN NOT EXISTS (SELECT 1 FROM acct_accounts WHERE id = NEW.cash_account_id
                     AND is_cash = 1 AND is_active = 1)
BEGIN SELECT RAISE(ABORT, 'reconciliation targets an active cash account'); END;

-- Budget header and lines (compare to actual via application code).
CREATE TABLE acct_budgets (
    id              INTEGER PRIMARY KEY,
    name            TEXT    NOT NULL CHECK (name <> ''),
    start_date      TEXT    NOT NULL CHECK (start_date IS date(start_date)
        AND substr(start_date, 9, 2) <= substr(
            date(substr(start_date, 1, 8) || '01', '+1 month', '-1 day'), 9, 2)),
    end_date        TEXT    NOT NULL CHECK (end_date IS date(end_date)
        AND substr(end_date, 9, 2) <= substr(
            date(substr(end_date, 1, 8) || '01', '+1 month', '-1 day'), 9, 2)
        AND end_date >= start_date),
    idempotency_key TEXT    NOT NULL CHECK (idempotency_key <> ''),
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (idempotency_key)
);

CREATE TABLE acct_budget_lines (
    budget_id       INTEGER NOT NULL REFERENCES acct_budgets (id),
    line_no         INTEGER NOT NULL CHECK (line_no >= 1),
    account_id      INTEGER NOT NULL REFERENCES acct_accounts (id),
    fund_id         INTEGER REFERENCES acct_funds (id),
    amount_cents    INTEGER NOT NULL CHECK (amount_cents >= 0 AND amount_cents <= 10000000000000),
    PRIMARY KEY (budget_id, line_no)
);

CREATE TRIGGER acct_budget_lines_expense_income BEFORE INSERT ON acct_budget_lines
WHEN NOT EXISTS (SELECT 1 FROM acct_accounts WHERE id = NEW.account_id
                     AND account_type IN ('expense', 'income') AND is_active = 1)
BEGIN SELECT RAISE(ABORT, 'budget lines post to active income or expense accounts'); END;

CREATE TRIGGER acct_budgets_no_delete BEFORE DELETE ON acct_budgets
BEGIN SELECT RAISE(ABORT, 'budgets are kept for comparison history'); END;

CREATE TRIGGER acct_budget_lines_no_update BEFORE UPDATE ON acct_budget_lines
BEGIN SELECT RAISE(ABORT, 'budget lines are immutable; create a new budget instead'); END;

-- Fixed assets (cost and simple depreciation journal hook).
CREATE TABLE acct_fixed_assets (
    id                                  INTEGER PRIMARY KEY,
    name                                TEXT    NOT NULL CHECK (name <> ''),
    asset_account_id                    INTEGER NOT NULL REFERENCES acct_accounts (id),
    accumulated_depreciation_account_id INTEGER NOT NULL REFERENCES acct_accounts (id),
    depreciation_expense_account_id       INTEGER NOT NULL REFERENCES acct_accounts (id),
    cost_cents                          INTEGER NOT NULL CHECK (cost_cents > 0 AND cost_cents <= 10000000000000),
    in_service_date                     TEXT    NOT NULL CHECK (in_service_date IS date(in_service_date)
        AND substr(in_service_date, 9, 2) <= substr(
            date(substr(in_service_date, 1, 8) || '01', '+1 month', '-1 day'), 9, 2)),
    fund_id                             INTEGER REFERENCES acct_funds (id),
    is_active                           INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    idempotency_key                     TEXT    NOT NULL CHECK (idempotency_key <> ''),
    created_at                          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (idempotency_key)
);

CREATE TRIGGER acct_fixed_assets_no_delete BEFORE DELETE ON acct_fixed_assets
BEGIN SELECT RAISE(ABORT, 'fixed assets are kept for the audit trail'); END;

-- Optional automatic reversing date on manual entries (processed by process_auto_reversals).
ALTER TABLE acct_journal_entries ADD COLUMN auto_reverse_on TEXT CHECK (auto_reverse_on IS NULL
    OR (auto_reverse_on IS date(auto_reverse_on)
        AND substr(auto_reverse_on, 9, 2) <= substr(
            date(substr(auto_reverse_on, 1, 8) || '01', '+1 month', '-1 day'), 9, 2)));

-- Allow only auto_reverse_on to change on an otherwise immutable journal entry.
DROP TRIGGER acct_journal_entries_no_update;
CREATE TRIGGER acct_journal_entries_no_update BEFORE UPDATE ON acct_journal_entries
WHEN NEW.id IS NOT OLD.id OR NEW.entry_date IS NOT OLD.entry_date OR NEW.memo IS NOT OLD.memo
  OR NEW.source IS NOT OLD.source OR (NEW.source_ref IS NOT OLD.source_ref)
  OR NEW.total_cents IS NOT OLD.total_cents OR (NEW.reverses_id IS NOT OLD.reverses_id)
  OR NEW.idempotency_key IS NOT OLD.idempotency_key OR NEW.created_at IS NOT OLD.created_at
BEGIN SELECT RAISE(ABORT, 'journal entries are immutable except auto_reverse_on'); END;

-- Mark the default bank account from typical charts as cash (only if code 1000 exists).
UPDATE acct_accounts SET is_cash = 1 WHERE code = '1000' AND role IS NULL AND account_type = 'asset';