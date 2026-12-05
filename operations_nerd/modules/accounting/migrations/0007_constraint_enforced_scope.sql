-- Per-rule suspension: SQL-language functions resolve same-named columns before parameters.

CREATE OR REPLACE FUNCTION accounting.constraint_enforced(rule_name text) RETURNS boolean
 LANGUAGE sql STABLE SET search_path=accounting,pg_temp AS $$
 SELECT EXISTS(SELECT 1 FROM accounting.constraint_rules r WHERE r.name=$1 AND r.is_active)
  AND COALESCE((SELECT action FROM accounting.constraint_events e WHERE e.rule_name=$1 ORDER BY e.id DESC LIMIT 1),'reinstate')<>'suspend';
$$;