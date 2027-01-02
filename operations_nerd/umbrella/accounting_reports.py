"""Owner-only USD reports. No workspace hydration, model-generated SQL or writes."""
import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
import hashlib
import hmac
import json
import re

from fastapi import HTTPException

from agentic import auth
from db import runtime
from modules.accounting import adapter, manifest, migrate
from modules.accounting.errors import AccountingError
from umbrella import businesses, lifecycle, local_ai
from umbrella.bindings import validate_bindings

PERIOD = {'profit', 'income', 'expense', 'flow'}
READS = PERIOD | {'cash', 'balance', 'trial', 'ar', 'ap'}
DATES = ('Give one real date (YYYY-MM-DD), a calendar month (YYYY-MM), two inclusive ISO dates, '
         'or a supported number of completed months through last month. Future dates are excluded.')
LIMIT = 'I cannot verify the full result. Review Accounting directly. No partial figures are shown.'


class Unclear(Exception):
    pass


@dataclass(frozen=True)
class Plan:
    topic: str
    start: date
    end: date
    monthly: bool = False

    def describe(self):
        return dict(topic=self.topic, start=str(self.start), end=str(self.end), monthly=self.monthly)


def authorize(conn, request, actor, bid, name, clean):
    row = conn.execute("""SELECT b.current_version, v.spec_json, n.proposal_id, n.version,
        n.bindings_json, current_date AS today, h.bindings_json AS hr
        FROM core.businesses b JOIN core.spec_versions v ON v.business_id=b.id AND v.version=b.current_version
        JOIN core.nerd_installations n ON n.nerd_id='accounting' AND n.status='enabled'
        LEFT JOIN core.nerd_installations h ON h.nerd_id='hr'
        JOIN accounting.settings s ON s.singleton AND s.currency='USD' AND s.business_key=%s
        WHERE b.id=%s AND b.owner_key=%s AND current_database()=%s""",
        (f'business:{bid}', bid, str(actor), name)).fetchone()
    if not row or row['version'] != manifest.VERSION or clean != validate_bindings(
            json.loads(row['spec_json']), json.loads(row['bindings_json']), nerd_id='accounting'):
        raise HTTPException(409, 'Review Accounting setup.')
    if row['hr'] and json.loads(row['hr'])['employee']['entity'] in {
            clean[k]['entity'] for k in ('customer', 'supplier')}:
        raise HTTPException(403, 'Personnel mappings are unavailable.')
    files = {'001_accounting': migrate.SCHEMA, **{p.name: p for p in migrate.MIGRATIONS.glob('*.sql')}}
    installed = {r['version']: r['checksum'] for r in conn.execute(
        'SELECT version,checksum FROM accounting.schema_migrations')}
    if installed != {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in files.items()}:
        raise HTTPException(409, 'Review Accounting schema.')
    session = auth._token_hash(request.cookies[auth.SESSION_COOKIE])
    raw = json.dumps(['accounting.v3', actor, bid, name, session, row], default=str, sort_keys=True)
    identity = hmac.digest(local_ai.SESSION_KEY, raw.encode(), 'sha256').hex()
    return identity, row['today']


def snapshot(request, bid, expected=None, plan=None):
    if not local_ai.permitted(request) or not local_ai.accounting_enabled():
        raise HTTPException(403, 'Local Accounting unavailable.')
    actor = auth.current_account(request)['id']
    name = businesses._registry(actor, bid)['database_name']
    if runtime.current_database_url() != businesses.connection_url(name):
        raise HTTPException(403, 'Workspace changed.')
    bindings = lifecycle.installed_bindings(actor, bid, nerd_id='accounting')
    try:
        with adapter._connection(actor, bid, bindings) as (conn, clean), conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            conn.execute("SET LOCAL statement_timeout='2500ms'")
            conn.execute("SET LOCAL TIME ZONE 'UTC'")
            identity, today = authorize(conn, request, actor, bid, name, clean)
            if expected and expected != identity:
                raise HTTPException(409, 'Workspace changed. Reset local help.')
            if plan:
                return calculate(conn, plan)
            return identity, today
    except AccountingError as error:
        raise HTTPException(error.status, 'Review Accounting access and settings.') from None


def shift(first, months):
    years, m = divmod(first.month - 1 + months, 12)
    return date(first.year + years, m + 1, 1)


NUMBERS = 'one two three four five six seven eight nine ten eleven twelve'.split()
MONTHS = {name.lower(): i for names in (calendar.month_name, calendar.month_abbr)
          for i, name in enumerate(names) if i}
WINDOW = re.compile(r'\b(?:\d{4}-\d{2}(?:-\d{2})?|(?:' + '|'.join(MONTHS) +
                    r')\s+\d{4}|(?:last|past|previous)\s+(?:(?:\d+|' + '|'.join(NUMBERS) +
                    r')\s+)?(?:completed?\s+)?months?|this month|today|yesterday|month to date|'
                    r'year to date|this year|last year|ytd|mtd)\b', re.I)
# Residual evidence only vetoes proposed reads. It cannot choose a report.
EXTRA = re.compile(r'\d|[$€£%]|\b(?:only|except|excluding|under|above|less than|more than|'
                   r'since|before|per|branch|department|shipped|shipping|delivered|orders?|'
                   r'week\w*|quarter\w*|fiscal|months?|years?|days?|tomorrow|alone|restricted to|'
                   r'eur\w*|gbp|cad|brl|inr|jpy|sterling|rupees?|reais|forecast|projected|'
                   r'cash basis|unposted|drafts?|without|compare|versus|vs|'
                   + '|'.join(MONTHS) + r')\b', re.I)


# Once dates are removed, a restrictive clause or a location phrase can
# narrow the ledger even when both model scope checks miss it.
QUALIFIER = re.compile(
    r'\b(?:whose|where|based|belonging|limited|among|within|excluding|specific|selected)\b|'
    r'\b(?:in|at|for|from|with|outside)\s+(?:the|our|my|a|an|this|that)\s+'
    r'(?!(?:end|start|close|same|whole|entire|moment|business|company)\b)\w+|'
    r'\b(?:customers?|clients?|buyers?|vendors?|suppliers?|accounts?)\s+(?:who|that|with)\b',
    re.I)


# Aging has no dimension for a specific payee or cohort. A definite
# noun phrase outside the generic ledger vocabulary is unresolved. This
# guard only withholds a result, never infers a report from a word.
AGING_NOUN = re.compile(
    r'\b(?:the|my|our|your|these|those|their)\s+'
    r'(?!(?:customers?|clients?|buyers?|vendors?|suppliers?|parties|people|accounts?|'
    r'receivables?|payables?|invoices?|bills?|amounts?|payments?|balances?|money|debts?|'
    r'open|unpaid|outstanding|overdue|late|past|largest|oldest|most|total|end|same|'
    r'business|company|moment|time|date|cutoff)\b)\w+', re.I)


def date_residue(question):
    """Veto date-only edits containing substantive words, even on model agreement."""
    residue = WINDOW.sub(' ', question)
    residue = re.sub(r'\b(?:as|of|and|on|in|for|the|to|instead|actually|sorry|please|what|how|'
                     r'about|no|go|back|rewind|through|from|between|until|use|make|it|switch|move|shift|change|set|reporting|cutoff|date|period|can|we|you|do)\b', '', residue, flags=re.I)
    return re.sub(r'[\s.,?!–—]+', '', residue)


def explicit_reference(question):
    return bool(re.search(r'\b(?:same|that)\s+(?:month|period|window|date|cutoff)\b', question, re.I))


def resolve(topic, question, today, prior=None, inherit=False):
    tokens = WINDOW.findall(question.lower())
    rest = WINDOW.sub(' ', question)
    if prior and inherit:
        rest = re.sub(r'\b(?:same|that) month\b', '', rest, flags=re.I)
    # All cash reads aggregate every cash-role account. A single named account
    # cannot be answered by a population total, even if the model says it fits.
    if topic in ('cash', 'flow') and re.search(r'\baccount\b', rest, re.I):
        raise Unclear('I can report only combined cash across all cash-role accounts.')
    if topic in ('ar', 'ap') and not any(c.isdigit() for c in rest):
        # A unit of lateness is part of aging. Retain time limits and thresholds.
        rest = re.sub(r'\bhow many days\b', '', rest, flags=re.I)
    if topic in ('cash', 'flow'):
        # A generic bank reference can describe combined funds. Keep any
        # trailing name or other qualifier visible to all scope checks.
        rest = re.sub(r'\bin the bank(?=\s*(?:[.?!,]|$|on\b|as of\b))', ' ', rest, flags=re.I)
    if topic in ('ar', 'ap'):
        # Veto likely names even when the classifier misses an organization.
        # This rule can withhold a read, never select or authorize one.
        if prior and not date_residue(question):
            rest = re.sub(r'\breporting\s+(?=date|period|cutoff)', '', rest, flags=re.I)
        if AGING_NOUN.search(rest) or re.search(
                r'\b(?:[A-Z][a-z]+\s+[A-Z][a-z]+|(?i:llc|ltd|inc|plc|corp))\b', rest):
            raise Unclear('Aging covers all parties. Please omit names and groups.')
    if QUALIFIER.search(rest):
        raise Unclear('I can verify only business-wide figures. Ask without a filter.')
    if EXTRA.search(rest):
        raise Unclear(DATES + ' Use one unfiltered USD measure.')
    if not tokens:
        if prior and not inherit and re.search(r'\b(?:same|that|those|previous)\s+(?:period|date|time|cutoff)\b', rest, re.I):
            raise Unclear(DATES)
        if inherit and prior:
            if topic in PERIOD and prior.topic not in PERIOD and not prior.monthly:
                raise Unclear(DATES)
            start, end, monthly = prior.start, prior.end, prior.monthly
        elif topic in PERIOD:
            raise Unclear(DATES)
        else:
            start = end = today
            monthly = False
    else:
        try:
            if len(tokens) == 2 and not re.search(r'\b(?:to|through|until|between)\b|[–—]', question, re.I):
                raise Unclear(DATES)
            start, end, monthly = window(tokens, today)
        except (ValueError, OverflowError, KeyError):
            raise Unclear(DATES) from None
    if end > today or start > end or start.year < 1900 or (end-start).days > 3660:
        raise Unclear(DATES)
    if monthly and topic not in {'ar', 'ap', 'cash', 'flow'}:
        raise Unclear('Month-end series are available for cash, receivables and payables.')
    if topic not in PERIOD and not monthly:
        if len(tokens) > 1:
            raise Unclear('Give one cutoff date for this balance.')
        start = end
    return Plan(topic, start, end, monthly)


def window(tokens, today):
    first = today.replace(day=1)
    value = tokens[0]
    if len(tokens) == 2:
        return date.fromisoformat(value), date.fromisoformat(tokens[1]), False
    if len(tokens) != 1:
        raise ValueError
    if value in ('today', 'yesterday'):
        day = today - timedelta(days=int(value == 'yesterday'))
        return day, day, False
    if value in ('this month', 'month to date', 'mtd'):
        return first, today, False
    if value in ('this year', 'year to date', 'ytd'):
        return date(today.year, 1, 1), today, False
    if value == 'last year':
        return date(today.year-1, 1, 1), date(today.year-1, 12, 31), False
    if value.startswith(('last ', 'past ', 'previous ')):
        count = value.split()[1]
        n = (int(count) if count.isdigit() else NUMBERS.index(count)+1 if count in NUMBERS else 1)
        if not 1 <= n <= 12:
            raise ValueError
        return shift(first, -n), first-timedelta(days=1), n > 1
    if value[0].isalpha():
        month, year = value.split()
        first = date(int(year), MONTHS[month], 1)
    elif len(value) == 7:
        first = date.fromisoformat(value+'-01')
    else:
        day = date.fromisoformat(value)
        return day, day, False
    return first, min(today, shift(first, 1)-timedelta(days=1)), False


def money(n):
    n = int(n)
    return f'{"-" if n < 0 else ""}{abs(n)//100:,}.{abs(n)%100:02d}'


def open_documents(conn, topic, cutoff, control):
    kind = 'invoice' if topic == 'ar' else 'bill'
    rows = conn.execute("""WITH open_items AS (
        SELECT d.party_entity_key, d.party_record_id, d.party_snapshot->>'name' AS name, d.due_date,
          d.total_minor - coalesce(sum(p.amount_minor),0) AS due
        FROM accounting.documents d
        JOIN accounting.journal_entries e ON e.id=d.posted_entry_id
        LEFT JOIN accounting.journal_entries v ON v.id=d.void_entry_id
        LEFT JOIN accounting.payments p ON p.document_id=d.id AND p.payment_date<=%s
        WHERE d.kind=%s AND d.issue_date<=%s AND e.entry_date<=%s AND (v.id IS NULL OR v.entry_date>%s)
        GROUP BY d.id)
        SELECT name, party_entity_key, party_record_id, sum(due) AS outstanding,
          coalesce(sum(due) FILTER (WHERE due_date<%s),0) AS late,
          min(due_date) AS oldest
        FROM open_items WHERE due>0 GROUP BY party_entity_key,party_record_id,name
        ORDER BY late DESC, oldest, party_record_id LIMIT 21""",
        (cutoff, kind, cutoff, cutoff, cutoff, cutoff)).fetchall()
    if len(rows) > 20:
        raise Unclear(LIMIT)
    total = sum(int(r['outstanding']) for r in rows)
    if total != control:
        raise Unclear('Open documents and the ledger control disagree. Reconcile them before relying on aging.')
    return rows, total


def aging(conn, topic, cutoff, control):
    kind = 'invoice' if topic == 'ar' else 'bill'
    rows, total = open_documents(conn, topic, cutoff, control)
    lines = [f'Open {kind}s {money(total)} · overdue {money(sum(r["late"] for r in rows))}']
    names = set()
    parties = set()
    for r in rows:
        name = ' '.join((r['name'] or '').split())
        if not name or name.casefold() in names or r['party_record_id'] in parties or len(name) > 100:
            raise Unclear('Party names are ambiguous or changed. Review the individual documents.')
        names.add(name.casefold())
        parties.add(r['party_record_id'])
        late = max(0, (cutoff-r['oldest']).days)
        lines.append(f'{name} · open {money(r["outstanding"])} · overdue {money(r["late"])} · oldest {late} days late')
    return lines


def calculate(conn, plan):
    topic, start, end = plan.topic, plan.start, plan.end
    # One grouped ledger scan, including earlier balances. Group month buckets
    # only for requested series. Reverse entries contribute on their own dates.
    rows = conn.execute("""SELECT a.id, a.account_type, a.role,
        CASE WHEN e.entry_date<%s THEN NULL WHEN %s THEN date_trunc('month',e.entry_date)::date
             ELSE %s::date END AS period,
        sum(l.debit_minor-l.credit_minor) AS net
        FROM accounting.journal_lines l JOIN accounting.journal_entries e ON e.id=l.entry_id
        JOIN accounting.accounts a ON a.id=l.account_id
        WHERE e.entry_date<=%s GROUP BY a.id, period LIMIT 10001""",
        (start, plan.monthly, start, end)).fetchall()
    if len(rows) > 10000:
        raise Unclear(LIMIT)
    accounts, types, activity, movement = (defaultdict(int) for _ in range(4))
    role = {'ar': 'accounts_receivable', 'ap': 'accounts_payable'}.get(topic, 'cash')
    for r in rows:
        delta = int(r['net'])
        accounts[r['id']] += delta
        types[r['account_type']] += delta
        if r['period']:
            activity[r['account_type']] += delta
        if r['role'] == role:
            movement[r['period']] += -delta if topic == 'ap' else delta
    if sum(accounts.values()):
        raise Unclear('The trial balance does not reconcile. Review the journal.')
    span = f'{start} through {end}' if topic in PERIOD or plan.monthly else f'as of {end}'
    lines = [f'USD · {span} UTC · posted books']
    if topic in ('profit', 'income', 'expense'):
        income, expense = -activity['income'], activity['expense']
        parts = {'income': f'Income {money(income)}', 'expense': f'Expenses {money(expense)}',
                 'profit': f'Net profit {money(income-expense)}'}
        lines.append(' · '.join(parts.values()) if topic == 'profit' else parts[topic])
    elif topic == 'balance':
        lines += [f'Assets {money(types["asset"])} · liabilities {money(-types["liability"])}',
                  f'Net assets {money(types["asset"]+types["liability"])} · equity plus cumulative profit '
                  f'{money(-types["equity"]-types["income"]-types["expense"])}']
    elif topic == 'trial':
        debit = sum(max(n, 0) for n in accounts.values())
        credit = sum(max(-n, 0) for n in accounts.values())
        lines.append(f'Trial balance · debits {money(debit)} · credits {money(credit)} · balanced')
    elif topic in ('ar', 'ap') and not plan.monthly:
        lines += aging(conn, topic, end, sum(movement.values()))
    elif topic in ('ar', 'ap', 'flow', 'cash'):
        label = {'ar': 'Receivables control', 'ap': 'Payables control'}.get(topic, 'Cash · all cash-role accounts')
        lines.append(label)
        if topic == 'flow':
            lines.append(f'Opening {money(movement[None])} · change {money(sum(movement.values())-movement[None])}')
        lines.append(f'Ending {money(sum(movement.values()))}')
        if plan.monthly:
            current, running = start, movement[None]
            while current <= end:
                running += movement[current]
                current = shift(current, 1)
                lines.append(f'{current-timedelta(days=1)} · {money(running)}')
    else:
        raise Unclear(LIMIT)
    text = '\n'.join(lines)
    if len(text) > 3000:
        raise Unclear(LIMIT)
    return text
