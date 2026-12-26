-- Audit columns keep the idempotency key text; FK to command_requests is removed because
-- command_requests is inserted after the command body runs inside the same transaction.

ALTER TABLE accounting.constraint_events DROP CONSTRAINT IF EXISTS constraint_events_request_key_fkey;
ALTER TABLE accounting.bank_links DROP CONSTRAINT IF EXISTS bank_links_request_key_fkey;
ALTER TABLE accounting.bank_imports DROP CONSTRAINT IF EXISTS bank_imports_request_key_fkey;
ALTER TABLE accounting.bank_reconciliations DROP CONSTRAINT IF EXISTS bank_reconciliations_request_key_fkey;
ALTER TABLE accounting.budgets DROP CONSTRAINT IF EXISTS budgets_request_key_fkey;
ALTER TABLE accounting.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_request_key_fkey;