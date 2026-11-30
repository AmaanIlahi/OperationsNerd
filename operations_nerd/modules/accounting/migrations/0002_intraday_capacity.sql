-- Forward migration: intraday restricted-fund capacity (entry_date, id) not end-of-day only.
CREATE OR REPLACE FUNCTION accounting.check_journal() RETURNS trigger LANGUAGE plpgsql SET search_path=accounting,pg_temp AS $$
DECLARE eid bigint; e journal_entries%ROWTYPE; amount_debit numeric; amount_credit numeric; line_count bigint;
BEGIN
 IF TG_TABLE_NAME='journal_entries' THEN eid:=NEW.id; ELSE eid:=NEW.entry_id; END IF;
 SELECT * INTO e FROM journal_entries WHERE id=eid;
 SELECT count(*),COALESCE(sum(debit_minor),0),COALESCE(sum(credit_minor),0) INTO line_count,amount_debit,amount_credit FROM journal_lines WHERE entry_id=eid;
 IF line_count<2 OR amount_debit<>amount_credit OR amount_debit<>e.total_minor
 THEN RAISE EXCEPTION 'Journal entry must have at least two lines and equal debits, credits and total' USING ERRCODE='23514'; END IF;
 IF EXISTS(SELECT 1 FROM journal_lines WHERE entry_id=eid GROUP BY fund_id HAVING sum(debit_minor)<>sum(credit_minor))
 THEN RAISE EXCEPTION 'Each fund must balance within the journal entry' USING ERRCODE='23514'; END IF;
 IF e.reverses_id IS NOT NULL AND (
  (SELECT count(*) FROM journal_lines WHERE entry_id=e.reverses_id)<>line_count OR EXISTS(
   SELECT 1 FROM journal_lines o WHERE o.entry_id=e.reverses_id AND NOT EXISTS(
    SELECT 1 FROM journal_lines r WHERE r.entry_id=eid AND (r.line_no,r.account_id,r.fund_id,r.debit_minor,r.credit_minor)=
      (o.line_no,o.account_id,o.fund_id,o.credit_minor,o.debit_minor))))
 THEN RAISE EXCEPTION 'A reversal must mirror its original accounts, funds and amounts' USING ERRCODE='23514'; END IF;
 IF e.source='fund_release' AND EXISTS(SELECT 1 FROM journal_lines l JOIN funds f ON f.id=l.fund_id
                                     WHERE l.entry_id=eid AND f.restriction_type='permanently_restricted')
 THEN RAISE EXCEPTION 'Permanent funds remain restricted; releases are disabled' USING ERRCODE='23514'; END IF;
 IF e.source<>'reversal' AND EXISTS(SELECT 1 FROM journal_lines l JOIN funds f ON f.id=l.fund_id
  JOIN accounts a ON a.id=l.account_id WHERE l.entry_id=eid AND f.restriction_type='permanently_restricted'
  AND a.account_type IN('income','equity') GROUP BY l.fund_id HAVING sum(l.credit_minor-l.debit_minor)<0)
 THEN RAISE EXCEPTION 'Permanent fund income or equity cannot be released by a manual reclassification' USING ERRCODE='23514'; END IF;
 IF e.source IN('invoice','bill') AND NOT EXISTS(SELECT 1 FROM documents d
  WHERE d.posted_entry_id=eid AND d.kind=e.source AND d.id::text=e.source_ref)
 THEN RAISE EXCEPTION 'A document posting must belong to its matching document' USING ERRCODE='23514'; END IF;
 IF e.source IN('invoice_payment','bill_payment') AND NOT EXISTS(SELECT 1 FROM payments p JOIN documents d ON d.id=p.document_id
  WHERE p.entry_id=eid AND d.kind||'_payment'=e.source AND p.id::text=e.source_ref)
 THEN RAISE EXCEPTION 'A payment posting must belong to its matching payment' USING ERRCODE='23514'; END IF;
 IF e.reverses_id IS NOT NULL AND EXISTS(SELECT 1 FROM journal_entries o WHERE o.id=e.reverses_id AND o.source IN('invoice_payment','bill_payment'))
 THEN RAISE EXCEPTION 'Recorded payments require a refund workflow; direct reversals are unavailable' USING ERRCODE='23514'; END IF;
 IF e.reverses_id IS NOT NULL AND EXISTS(SELECT 1 FROM journal_entries o WHERE o.id=e.reverses_id AND o.source IN('invoice','bill'))
 AND NOT EXISTS(SELECT 1 FROM documents d WHERE d.posted_entry_id=e.reverses_id AND d.status='void' AND d.void_entry_id=eid)
 THEN RAISE EXCEPTION 'A document reversal requires its matching void transition' USING ERRCODE='23514'; END IF;
 IF EXISTS(WITH moves AS (
  SELECT l.fund_id,j.entry_date,j.id AS entry_id,
    sum(CASE
      WHEN a.account_type IN('income','equity') THEN l.credit_minor-l.debit_minor
      WHEN a.account_type='expense' OR a.is_capital THEN l.debit_minor-l.credit_minor ELSE 0 END) AS delta
  FROM journal_lines l JOIN journal_entries j ON j.id=l.entry_id JOIN accounts a ON a.id=l.account_id
  JOIN funds f ON f.id=l.fund_id WHERE f.restriction_type<>'unrestricted' GROUP BY l.fund_id,j.entry_date,j.id),
 timeline AS(SELECT fund_id,entry_date,entry_id,
  sum(delta) OVER(PARTITION BY fund_id ORDER BY entry_date,entry_id ROWS UNBOUNDED PRECEDING) AS available FROM moves)
  SELECT 1 FROM timeline WHERE available<0)
 THEN RAISE EXCEPTION 'Restricted fund capacity would be negative after an entry in posting order' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $$;