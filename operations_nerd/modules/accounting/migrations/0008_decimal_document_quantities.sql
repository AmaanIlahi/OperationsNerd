-- Fractional invoice and bill line quantities (up to four decimal places).
-- Line amount_minor is ROUND_HALF_UP(quantity * unit_price_minor), matching ledger.line_amount_minor.

CREATE OR REPLACE FUNCTION accounting.line_amount_minor_from_qty(q numeric, unit bigint) RETURNS bigint
 LANGUAGE sql IMMUTABLE AS $$
  SELECT ROUND(q * unit)::bigint
 $$;

ALTER TABLE accounting.document_lines
  ALTER COLUMN quantity TYPE numeric(12,4) USING quantity::numeric(12,4);

ALTER TABLE accounting.document_lines DROP CONSTRAINT IF EXISTS document_lines_check;
ALTER TABLE accounting.document_lines DROP CONSTRAINT IF EXISTS document_lines_check1;
ALTER TABLE accounting.document_lines DROP CONSTRAINT IF EXISTS document_lines_quantity_check;
ALTER TABLE accounting.document_lines ADD CONSTRAINT document_lines_quantity_check
  CHECK (quantity > 0 AND quantity <= 1000000 AND quantity = round(quantity, 4));
ALTER TABLE accounting.document_lines ADD CONSTRAINT document_lines_amount_minor_qty_check
  CHECK (amount_minor = accounting.line_amount_minor_from_qty(quantity, unit_price_minor));