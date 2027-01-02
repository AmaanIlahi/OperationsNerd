"""Presentation and literal normalization for the logistics catalog."""
from decimal import Decimal
import unicodedata


class Clarify(Exception):
    pass


def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.lower()) if not unicodedata.combining(c))


def delivery_noun(count):
    return 'delivery' if count == 1 else 'deliveries'


def format_delay(row, role, name):
    if not row['total']:
        return f'No deliveries for {role} {name} in this period.'
    return (f"**{name}** had {row['late']} late {delivery_noun(row['late'])} out of {row['total']}.\n\n"
            f"**{row['hours']:,.2f} hours late** across {row['transit']:,.2f} hours in transit. "
            f"The delay fraction was {row['fraction']:.5f} (**{row['fraction']:.2%}**).")


def format_flow(row, warehouse):
    def units(n, signed=False):
        value = f'{n:+}' if signed else str(n)
        return f"{value} unit" if abs(n) == 1 else f"{value} units"

    return (f"{warehouse} received {units(row['inbound'])} and shipped {units(row['outbound'])}. "
            f"Net change was **{units(row['inbound']-row['outbound'], signed=True)}**.")


def format_cost(row, warehouse, city):
    if row['n'] < 5:
        return f"Only {row['n']} comparable {delivery_noun(row['n'])} to {city}. I need at least 5 to estimate freight."
    low, estimate, high = (Decimal(n)/100 for n in row['prices'])
    origin = f"from {warehouse}" if warehouse else 'across all origins'
    return (f"Estimated freight to **{city}** is **BRL {estimate:.2f}**. "
            f"That’s the median for {row['n']} similar parcels {origin}. "
            f"The middle 50% cost BRL {low:.2f}–{high:.2f}.\n\n"
            "These are historical Olist prices. Check current rates before booking.")


def format_reliability(rows, warehouse, city, criterion):
    if not rows:
        return f'No deliveries from {warehouse} to {city} in this period.'
    lines = [f'From {warehouse} to {city}, delivered {criterion}']
    if all(row['rate'] < Decimal('0.5') for row in rows):
        lines.append('No carrier met the target on half its deliveries.')
    for r in rows:
        caution = ' · small sample' if r['n'] < 10 else ''
        lines.append(f"{r['carrier']}  {r['hits']}/{r['n']} (**{r['rate']:.1%}**){caution}")
    lines.insert(1, '')
    return '\n'.join(lines)
