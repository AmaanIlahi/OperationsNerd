-- Accounting module, migration 0006: admin login, bank/card links, import dedupe, OFX/QFX support.

INSERT INTO acct_command_names (name) VALUES
    ('register_admin_user'),
    ('create_bank_link'),
    ('import_bank_file');

-- Installer-selected accounting administrators (empty = nobody may suspend/override).
CREATE TABLE acct_admin_users (
    username        TEXT    PRIMARY KEY CHECK (username <> ''),
    password_hash   TEXT    NOT NULL CHECK (password_hash <> ''),
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TRIGGER acct_admin_users_no_delete BEFORE DELETE ON acct_admin_users
BEGIN SELECT RAISE(ABORT, 'admin users are retained; deactivate via password change policy in the host'); END;

CREATE TABLE acct_sessions (
    token_hash      TEXT    PRIMARY KEY CHECK (token_hash <> ''),
    username        TEXT    NOT NULL REFERENCES acct_admin_users (username),
    expires_at      TEXT    NOT NULL CHECK (expires_at <> ''),
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX acct_sessions_username ON acct_sessions (username);
CREATE INDEX acct_sessions_expires ON acct_sessions (expires_at);

CREATE TRIGGER acct_sessions_no_update BEFORE UPDATE ON acct_sessions
BEGIN SELECT RAISE(ABORT, 'acct_sessions rows are immutable'); END;

-- Links an external bank or card account to a ledger cash/liability account and fund.
CREATE TABLE acct_bank_links (
    id                  INTEGER PRIMARY KEY,
    display_name        TEXT    NOT NULL CHECK (display_name <> ''),
    link_kind           TEXT    NOT NULL CHECK (link_kind IN ('bank', 'card')),
    ledger_account_id   INTEGER NOT NULL REFERENCES acct_accounts (id),
    fund_id             INTEGER REFERENCES acct_funds (id),
    is_active           INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    idempotency_key     TEXT    NOT NULL CHECK (idempotency_key <> ''),
    created_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (idempotency_key)
);

CREATE TRIGGER acct_bank_links_card_liability BEFORE INSERT ON acct_bank_links
WHEN NEW.link_kind = 'card' AND NOT EXISTS (
    SELECT 1 FROM acct_accounts WHERE id = NEW.ledger_account_id AND account_type = 'liability' AND is_active = 1)
BEGIN SELECT RAISE(ABORT, 'credit-card link must target an active liability account'); END;

CREATE TRIGGER acct_bank_links_bank_cash BEFORE INSERT ON acct_bank_links
WHEN NEW.link_kind = 'bank' AND NOT EXISTS (
    SELECT 1 FROM acct_accounts WHERE id = NEW.ledger_account_id AND is_cash = 1 AND is_active = 1)
BEGIN SELECT RAISE(ABORT, 'bank link must target an active mapped cash account'); END;

ALTER TABLE acct_bank_imports ADD COLUMN bank_link_id INTEGER REFERENCES acct_bank_links (id);
ALTER TABLE acct_bank_imports ADD COLUMN format TEXT NOT NULL DEFAULT 'csv'
    CHECK (format IN ('csv', 'ofx', 'qfx', 'qif'));

ALTER TABLE acct_bank_import_lines ADD COLUMN dedupe_key TEXT CHECK (dedupe_key IS NULL OR dedupe_key <> '');
CREATE UNIQUE INDEX acct_bank_import_lines_dedupe ON acct_bank_import_lines (dedupe_key)
    WHERE dedupe_key IS NOT NULL;