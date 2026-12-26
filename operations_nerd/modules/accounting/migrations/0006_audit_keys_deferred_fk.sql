-- Reattach audit command keys to command_requests; deferral allows body inserts before the request row in one transaction.

ALTER TABLE accounting.constraint_events
  ADD CONSTRAINT constraint_events_request_key_fkey
  FOREIGN KEY (request_key) REFERENCES accounting.command_requests(idempotency_key)
  DEFERRABLE INITIALLY DEFERRED NOT VALID;
ALTER TABLE accounting.constraint_events VALIDATE CONSTRAINT constraint_events_request_key_fkey;

ALTER TABLE accounting.bank_links
  ADD CONSTRAINT bank_links_request_key_fkey
  FOREIGN KEY (request_key) REFERENCES accounting.command_requests(idempotency_key)
  DEFERRABLE INITIALLY DEFERRED NOT VALID;
ALTER TABLE accounting.bank_links VALIDATE CONSTRAINT bank_links_request_key_fkey;

ALTER TABLE accounting.bank_imports
  ADD CONSTRAINT bank_imports_request_key_fkey
  FOREIGN KEY (request_key) REFERENCES accounting.command_requests(idempotency_key)
  DEFERRABLE INITIALLY DEFERRED NOT VALID;
ALTER TABLE accounting.bank_imports VALIDATE CONSTRAINT bank_imports_request_key_fkey;

ALTER TABLE accounting.bank_reconciliations
  ADD CONSTRAINT bank_reconciliations_request_key_fkey
  FOREIGN KEY (request_key) REFERENCES accounting.command_requests(idempotency_key)
  DEFERRABLE INITIALLY DEFERRED NOT VALID;
ALTER TABLE accounting.bank_reconciliations VALIDATE CONSTRAINT bank_reconciliations_request_key_fkey;

ALTER TABLE accounting.budgets
  ADD CONSTRAINT budgets_request_key_fkey
  FOREIGN KEY (request_key) REFERENCES accounting.command_requests(idempotency_key)
  DEFERRABLE INITIALLY DEFERRED NOT VALID;
ALTER TABLE accounting.budgets VALIDATE CONSTRAINT budgets_request_key_fkey;

ALTER TABLE accounting.fixed_assets
  ADD CONSTRAINT fixed_assets_request_key_fkey
  FOREIGN KEY (request_key) REFERENCES accounting.command_requests(idempotency_key)
  DEFERRABLE INITIALLY DEFERRED NOT VALID;
ALTER TABLE accounting.fixed_assets VALIDATE CONSTRAINT fixed_assets_request_key_fkey;