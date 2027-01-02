"""HR has one business read: public policy settings by exact code. No staff queries."""
from dataclasses import asdict, dataclass
from datetime import date
import hashlib
import hmac
import json
import re

from fastapi import HTTPException

from agentic import auth
from db import runtime
from modules.hr import adapter, db, manifest, migrate
from modules.hr.errors import HRError
from umbrella import businesses, lifecycle, local_ai


class Unclear(Exception):
    pass


CODE = re.compile(r'[a-z][a-z0-9_]{0,49}', re.ASCII)
ASK_CODE = 'Give one exact lowercase leave code from Allowances in quotes. I can check its current settings only.'
SCOPE = 'I can check one current leave policy for the business. Personal, group and historical results are unavailable.'


def policy(conn, code):
    if not CODE.fullmatch(code):
        raise Unclear(ASK_CODE)
    row = conn.execute("""SELECT paid, tracks_balance, annual_allowance_half_days
        FROM hr.leave_type_state WHERE code=%s""", (code,)).fetchone()
    if not row:
        raise Unclear('I could not find that leave code. Check the exact code in Allowances.')
    allowance = (days(row['annual_allowance_half_days']) + ' days' if row['tracks_balance']
                 else 'none (untracked)')
    return (f'Current business policy · {code}\nAnnual allowance {allowance} · '
            f'{"Paid" if row["paid"] else "Unpaid"} · '
            f'{"Tracks balance" if row["tracks_balance"] else "No balance tracking"}\n'
            'Individual grants and balances are excluded.')


def snapshot(request, bid, expected=None, code=None):
    """Recheck access after inference, under the same snapshot as the optional policy read."""
    if not local_ai.permitted(request) or not local_ai.hr_enabled():
        raise HTTPException(403, 'Local HR help is unavailable.')
    actor = auth.current_account(request)['id']
    name = businesses._registry(actor, bid)['database_name']
    if runtime.current_database_url() != businesses.connection_url(name):
        raise HTTPException(403, 'Workspace changed.')
    bindings = lifecycle.installed_bindings(actor, bid, nerd_id='hr')
    try:
        with adapter._connection(actor, bid, bindings) as (conn, clean), conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            conn.execute("SET LOCAL statement_timeout='2500ms'")
            db.verify_business(conn, f'business:{bid}')
            adapter._owned(conn, actor, bid, clean)
            row = conn.execute("""SELECT b.current_version, n.proposal_id, n.version, current_date AS today
                FROM core.businesses b JOIN core.nerd_installations n ON n.nerd_id='hr'
                JOIN core.nerd_proposals p ON p.id=n.proposal_id AND p.nerd_id=n.nerd_id
                  AND p.business_id=b.id AND p.status='approved' AND p.approved_by=%s
                  AND p.bindings_json::jsonb=n.bindings_json::jsonb
                WHERE b.id=%s AND b.owner_key=%s AND current_database()=%s""",
                (actor, bid, str(actor), name)).fetchone()
            if not row or row['version'] != manifest.VERSION:
                raise HTTPException(409, 'Review HR setup.')
            files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in migrate.MIGRATIONS.glob('*.sql')}
            installed = {v['version']: v['checksum'] for v in conn.execute(
                'SELECT version, checksum FROM hr.schema_migrations')}
            if not files or files != installed:
                raise HTTPException(409, 'Review HR schema.')
            session = auth._token_hash(request.cookies[auth.SESSION_COOKIE])
            scope = json.dumps(['hr.v1', actor, bid, name, session, row, clean], default=str, sort_keys=True)
            identity = hmac.digest(local_ai.SESSION_KEY, scope.encode(), 'sha256')
            if expected is not None and not hmac.compare_digest(expected, identity):
                raise HTTPException(409, 'Workspace changed. Reset local help.')
            if code is not None:
                if expected is None:
                    raise ValueError('Missing initial authorization')
                return policy(conn, code)
            return identity
    except HRError as error:
        raise HTTPException(error.status, 'Review HR access and settings.') from None


# A plan contains only typed operands. The model may point to a supplied value
# but cannot invent a quantity, a date, an employee, or any executable query.
@dataclass(frozen=True)
class Example:
    task: str
    values: tuple

    def describe(self):
        return asdict(self)

    def preview(self):
        if self.task == 'overlap':
            return dict(same_day_shifts=[self.values[:2], self.values[2:]])
        a, b = self.values
        if self.task == 'available':
            return dict(balance_days=days(a), pending_days=days(b), requested='available days')
        if self.task == 'proration':
            return dict(annual_days=days(a), start=b, requested='prorated grant')
        return dict(first_day=a, last_day=b, requested='whole leave days')


EXAMPLES = {
    'available': 'tracked leave available from balance and pending hold in days',
    'weekdays': 'whole days charged for one inclusive date range, Monday to Friday',
    'proration': 'start-year leave grant from annual days and current employment start date',
    'overlap': 'minutes of overlap between two same-day shift intervals for one person',
}
NEEDED = {
    'available': 'Give the balance and the pending hold separately in whole or half days, using numbers.',
    'weekdays': 'Give the first and last day in YYYY-MM-DD order for a whole-day leave request.',
    'proration': 'Give the annual allowance in whole or half days and the employment start date (YYYY-MM-DD).',
    'overlap': 'Give two shifts on the same day with start and end times in 24-hour HH:MM format.',
}
NUMBER = re.compile(r'[0-9]+(?:\.[0-9]+)?')
ISO = re.compile(r'\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b')
CLOCK = re.compile(r'\b(?:[01]?\d|2[0-3]):[0-5]\d\b', re.ASCII)
LITERAL = re.compile(rf'{ISO.pattern}|{CLOCK.pattern}|{NUMBER.pattern}', re.ASCII)
UNITS = re.compile(r'\b(?:hours?|hrs?|weeks?|months?|minutes?|mins?|quarter|percent|half|halves|'
                   r'additional|extra|plus|minus|double|twice|thousand|hundred|more|less)\b|[%+/½¼¾]', re.I)


class Restricted(Unclear):
    pass


# This allowlist can only withhold a lookup already chosen by the planner.
# An unknown modifier could identify a role, person, unit or reporting period.
POLICY_WORDS = frozenset("""
    a an the our business company current currently default configured defined settings setup
    policy plan leave time off type category annual yearly allowance entitlement allocation
    balance paid unpaid tracking tracked untracked track tracks pay flag rate status amount days
    what which how much many is s are be do does have has we it that this there i can you me
    for in at about on of and or with to per year as by under set give get check confirm
    show display tell find look up list please read whether if also now
""".split())


def policy_code(question):
    # A code must be delimited or explicitly labeled. No guesses from a policy name.
    matches = list(re.finditer(r"""(?<!\w)(?:["']([a-z][a-z0-9_]{0,49})["']|(?i:code)\b\s*[:=]?\s*"""
                               r"""([a-z][a-z0-9_]{0,49})\b)""", question))
    if len(matches) != 1:
        raise Unclear(ASK_CODE)
    m = matches[0]
    prefix = re.sub(r'(?i)\bcode\s*[:=]?\s*$', '', question[:m.start()]) if m[1] else question[:m.start()]
    residue = prefix + ' ' + question[m.end():]
    # Codes must be complete tokens. A valid prefix of a longer identifier
    # is never a fallback. Only accept policy-level language around the code.
    if m[2] and re.match(r'[-/.]\w', question[m.end():]):
        raise Unclear(ASK_CODE)
    words = set(re.findall(r"[\w]+", residue.casefold()))
    if re.search(r"""[^\w\s.,?!'’]""", residue) or not words <= POLICY_WORDS:
        raise Restricted(SCOPE)
    return m[1] or m[2]


def days(half_days):
    return str(half_days // 2) + ('.5' if half_days % 2 else '')


def half_days(value):
    if not re.fullmatch(r'[0-9]{1,6}(?:\.[05]0*)?', value):
        raise Unclear('Enter whole or half days only. Quarter days and hourly amounts are unavailable.')
    whole, _, fraction = value.partition('.')
    amount = 2 * int(whole) + int(fraction.startswith('5'))
    if amount > 200000:
        raise Unclear('Use at most 100,000 days for an example.')
    return amount


def evidence(question, task):
    """Reject partial parses rather than silently discarding unsupported operands."""
    tokens = LITERAL.findall(question)
    residue = LITERAL.sub(' ', question)
    if (not tokens or len(tokens) > 4 or re.search(r'\d', residue)
            or re.search(r'(?<!\d)[−-]\s*\d|[.,]\d{3}\b|\d\s*,\d|(?<!\d)\.\d|[A-Za-z_]\d|[0-9][a-zA-Z]', question)
            or (task != 'overlap' and UNITS.search(residue))):
        raise Unclear(NEEDED[task])
    return tokens


def bind_operand(question, task, tokens, proposed):
    """Bind explicit modifiers locally after task selection. Never choose a task from text."""
    if task == 'weekdays' and len(tokens) == 1:
        if re.search(r'\b(through|until|ending|ends?|to)\s*$', question.split(tokens[0])[0], re.I):
            return 'end'
    if task == 'available':
        # A postposed hold label can precede the balance. Never infer order from magnitude.
        segment = NUMBER.split(question)
        first = segment[0] + ' ' + tokens[0] + ' ' + segment[1]
        if re.search(r'\d\s*(?:(?:vacation|leave|pto)\s+)?(?:days?\s+)?(?:are\s+)?(?:pending|held|on hold)\b', first, re.I):
            return 'pending'
    return proposed


def resolve(task, tokens, prior=None, assignment=None):
    """Only an explicit correction may inherit an operand of the same type."""
    previous = prior.values if prior and prior.task == task else None
    dates = [s for s in tokens if ISO.fullmatch(s)]
    numbers = [s for s in tokens if NUMBER.fullmatch(s)]
    try:
        if any(date.fromisoformat(s).year < 1900 for s in dates):
            raise ValueError()
    except ValueError:
        raise Unclear('Use real calendar dates from 1900 onward in YYYY-MM-DD format.') from None
    if task == 'overlap' and len(tokens) == 4 and all(CLOCK.fullmatch(s) for s in tokens):
        values = tuple(tokens)
    elif task == 'weekdays' and dates == tokens:
        if len(dates) == 2:
            values = tuple(dates)
        elif len(dates) == 1 and previous and assignment in ('start', 'end'):
            values = (dates[0], previous[1]) if assignment == 'start' else (previous[0], dates[0])
        else:
            raise Unclear(NEEDED[task])
    elif task == 'proration' and len(dates) + len(numbers) == len(tokens):
        if len(dates) == len(numbers) == 1:
            values = half_days(numbers[0]), dates[0]
        elif previous and len(tokens) == 1 and assignment == 'allowance' and numbers:
            values = half_days(numbers[0]), previous[1]
        elif previous and len(tokens) == 1 and assignment == 'start' and dates:
            values = previous[0], dates[0]
        else:
            raise Unclear(NEEDED[task])
    elif task == 'available' and numbers == tokens and assignment in ('balance', 'pending'):
        if len(numbers) == 2:
            pair = tuple(map(half_days, numbers))
            values = pair if assignment == 'balance' else pair[::-1]
        elif previous and len(numbers) == 1:
            value = half_days(numbers[0])
            values = (value, previous[1]) if assignment == 'balance' else (previous[0], value)
        else:
            raise Unclear(NEEDED[task])
    else:
        raise Unclear(NEEDED[task])
    return Example(task, values)


def calculate(plan):
    if plan.task == 'available':
        balance, hold = plan.values
        if hold > balance:
            raise Unclear('Pending holds exceed the supplied balance. Check both figures for the same leave type.')
        result = f'Balance {days(balance)} days − pending {days(hold)} days = {days(balance-hold)} days available.'
    elif plan.task == 'proration':
        annual, first = plan.values
        start = date.fromisoformat(first)
        end = date(start.year, 12, 31)
        remaining = (end - start).days + 1
        year = end.timetuple().tm_yday
        result = (f'Annual allowance {days(annual)} days · start {first}\n'
                  f'{remaining} of {year} calendar days · grant {days(annual*remaining//year)} days '
                  'after rounding down to a half day.')
    elif plan.task == 'weekdays':
        start, end = map(date.fromisoformat, plan.values)
        span = (end - start).days
        if not 0 <= span <= 3660:
            raise Unclear('Use ordered dates no more than 3,660 days apart.')
        weeks, rest = divmod(span+1, 7)
        working = weeks*5 + sum((start.weekday()+i) % 7 < 5 for i in range(rest))
        if not working:
            raise Unclear('That range contains no weekdays. A leave request needs at least one working half-day.')
        result = (f'{start} through {end} inclusive · {working} whole leave days. '
                  'Monday through Friday count, including public holidays.')
    elif plan.task == 'overlap':
        a, b, c, d = (int(t.split(':')[0])*60 + int(t.split(':')[1]) for t in plan.values)
        if a >= b or c >= d:
            raise Unclear('Each shift must end after it starts on the same day.')
        overlap = max(0, min(b, d) - max(a, c))
        result = (f'Same person and day · {plan.values[0]}–{plan.values[1]} and {plan.values[2]}–{plan.values[3]}\n'
                  f'{overlap} minutes of overlap. ' + ('These shifts conflict.' if overlap else 'These shifts do not conflict.'))
    else:
        raise ValueError('Unsupported example')
    return 'Example only · no staff records checked\n' + result
