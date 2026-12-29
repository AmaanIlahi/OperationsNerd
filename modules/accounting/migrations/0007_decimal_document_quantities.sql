-- Fractional invoice and bill line quantities (up to four decimal places).
-- amount_cents from scaled quantity * unit_price_cents with half-up to cents (exact for 4-decimal REAL quantities).

DROP TRIGGER IF EXISTS acct_invoice_lines_no_update;
DROP TRIGGER IF EXISTS acct_invoice_lines_no_delete;
DROP TRIGGER IF EXISTS acct_invoice_lines_before_their_invoice;
DROP TRIGGER IF EXISTS acct_invoice_lines_income_account;
DROP TRIGGER IF EXISTS acct_bill_lines_no_update;
DROP TRIGGER IF EXISTS acct_bill_lines_no_delete;
DROP TRIGGER IF EXISTS acct_bill_lines_before_their_bill;
DROP TRIGGER IF EXISTS acct_bill_lines_expense_account;
DROP TRIGGER IF EXISTS acct_bill_lines_not_a_control_account;

ALTER TABLE acct_invoice_lines RENAME TO _acct_invoice_lines_old;
ALTER TABLE acct_bill_lines RENAME TO _acct_bill_lines_old;

CREATE TABLE acct_invoice_lines (
    id              INTEGER PRIMARY KEY,
    invoice_id      INTEGER NOT NULL REFERENCES acct_invoices (id) DEFERRABLE INITIALLY DEFERRED,
    line_no         INTEGER NOT NULL CHECK (line_no >= 1),
    description     TEXT    NOT NULL CHECK (description <> ''),
    quantity        REAL    NOT NULL CHECK (quantity > 0 AND quantity <= 1000000 AND quantity = ROUND(quantity, 4)),
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0 AND unit_price_cents <= 10000000000000),
    amount_cents    INTEGER NOT NULL CHECK (amount_cents >= 0 AND amount_cents <= 10000000000000),
    account_id      INTEGER NOT NULL REFERENCES acct_accounts (id),
    UNIQUE (invoice_id, line_no),
    CHECK (amount_cents = (CAST(ROUND(quantity * 10000) AS INTEGER) * unit_price_cents + 5000) / 10000)
);

CREATE TABLE acct_bill_lines (
    id              INTEGER PRIMARY KEY,
    bill_id         INTEGER NOT NULL REFERENCES acct_bills (id) DEFERRABLE INITIALLY DEFERRED,
    line_no         INTEGER NOT NULL CHECK (line_no >= 1),
    description     TEXT    NOT NULL CHECK (description <> ''),
    quantity        REAL    NOT NULL CHECK (quantity > 0 AND quantity <= 1000000 AND quantity = ROUND(quantity, 4)),
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0 AND unit_price_cents <= 10000000000000),
    amount_cents    INTEGER NOT NULL CHECK (amount_cents >= 0 AND amount_cents <= 10000000000000),
    account_id      INTEGER NOT NULL REFERENCES acct_accounts (id),
    UNIQUE (bill_id, line_no),
    CHECK (amount_cents = (CAST(ROUND(quantity * 10000) AS INTEGER) * unit_price_cents + 5000) / 10000)
);

INSERT INTO acct_invoice_lines (id, invoice_id, line_no, description, quantity, unit_price_cents, amount_cents, account_id)
SELECT id, invoice_id, line_no, description, quantity, unit_price_cents, amount_cents, account_id
FROM _acct_invoice_lines_old;

INSERT INTO acct_bill_lines (id, bill_id, line_no, description, quantity, unit_price_cents, amount_cents, account_id)
SELECT id, bill_id, line_no, description, quantity, unit_price_cents, amount_cents, account_id
FROM _acct_bill_lines_old;

DROP TABLE _acct_invoice_lines_old;
DROP TABLE _acct_bill_lines_old;

CREATE INDEX acct_invoice_lines_account ON acct_invoice_lines (account_id);
CREATE INDEX acct_bill_lines_account ON acct_bill_lines (account_id);

CREATE TRIGGER acct_invoice_lines_no_update BEFORE UPDATE ON acct_invoice_lines
BEGIN SELECT RAISE(ABORT, 'invoice lines are fixed: void the invoice and raise it again'); END;

CREATE TRIGGER acct_invoice_lines_no_delete BEFORE DELETE ON acct_invoice_lines
BEGIN SELECT RAISE(ABORT, 'invoice lines are fixed: void the invoice and raise it again'); END;

CREATE TRIGGER acct_bill_lines_no_update BEFORE UPDATE ON acct_bill_lines
BEGIN SELECT RAISE(ABORT, 'bill lines are fixed: void the bill and enter it again'); END;

CREATE TRIGGER acct_bill_lines_no_delete BEFORE DELETE ON acct_bill_lines
BEGIN SELECT RAISE(ABORT, 'bill lines are fixed: void the bill and enter it again'); END;

CREATE TRIGGER acct_invoice_lines_before_their_invoice BEFORE INSERT ON acct_invoice_lines
WHEN EXISTS (SELECT 1 FROM acct_invoices WHERE id = NEW.invoice_id)
BEGIN SELECT RAISE(ABORT, 'an invoice''s lines are written before the invoice itself, and never added to after'); END;

CREATE TRIGGER acct_bill_lines_before_their_bill BEFORE INSERT ON acct_bill_lines
WHEN EXISTS (SELECT 1 FROM acct_bills WHERE id = NEW.bill_id)
BEGIN SELECT RAISE(ABORT, 'a bill''s lines are written before the bill itself, and never added to after'); END;

CREATE TRIGGER acct_invoice_lines_income_account BEFORE INSERT ON acct_invoice_lines
WHEN NOT EXISTS (SELECT 1 FROM acct_accounts
                  WHERE id = NEW.account_id AND is_active = 1 AND account_type = 'income')
BEGIN SELECT RAISE(ABORT, 'an invoice line posts to an active income account'); END;

CREATE TRIGGER acct_bill_lines_expense_account BEFORE INSERT ON acct_bill_lines
WHEN NOT EXISTS (SELECT 1 FROM acct_accounts
                  WHERE id = NEW.account_id AND is_active = 1 AND account_type IN ('expense', 'asset'))
BEGIN SELECT RAISE(ABORT, 'a bill line posts to an active expense or asset account'); END;

CREATE TRIGGER acct_bill_lines_not_a_control_account BEFORE INSERT ON acct_bill_lines
WHEN EXISTS (SELECT 1 FROM acct_accounts WHERE id = NEW.account_id AND role IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'a bill line can''t post to the receivable or payable account'); END;

-- Recreate document total triggers so sqlite_master matches this migration (table rebuild rewrites them).
DROP TRIGGER IF EXISTS acct_invoices_total_matches_lines;
DROP TRIGGER IF EXISTS acct_bills_total_matches_lines;

CREATE TRIGGER acct_invoices_total_matches_lines BEFORE INSERT ON acct_invoices
WHEN (SELECT COALESCE(SUM(amount_cents), 0) FROM acct_invoice_lines WHERE invoice_id = NEW.id) <> NEW.total_cents
  OR (SELECT COUNT(*) FROM acct_invoice_lines WHERE invoice_id = NEW.id) = 0
BEGIN SELECT RAISE(ABORT, 'an invoice''s total must equal its lines, and it needs at least one'); END;

CREATE TRIGGER acct_bills_total_matches_lines BEFORE INSERT ON acct_bills
WHEN (SELECT COALESCE(SUM(amount_cents), 0) FROM acct_bill_lines WHERE bill_id = NEW.id) <> NEW.total_cents
  OR (SELECT COUNT(*) FROM acct_bill_lines WHERE bill_id = NEW.id) = 0
BEGIN SELECT RAISE(ABORT, 'a bill''s total must equal its lines, and it needs at least one'); END;