"""Offline workload profile of the original Olist archive. Emits only aggregates."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, timedelta
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

# Same source as LogisticsNerd parcel-pre7-baseline/scripts/build-parcel-demo.py.
ARCHIVE = '967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784'
MEMBERS = {
    'customers': '983a422239e1712ded753b3bf9ecf47dc73f144d306029dcfa99e70a226883d2',
    'orders': '8df58ef3d2d7e9944010f7beecd9b75367f5588ec6e3c91cec19ae3345ef9ecf',
    'order_items': '0bc4d068c4fe38cbb01bd90e8746e3c613fe7b4baef75fab7b0e329701c3e279',
    'sellers': '1f643d2b950373b85735e7794b20986f528d7a000432e7c6f9bcbb44d0846a0e',
}
CITY = ('sao paulo', 'SP')


def rows(archive, name):
    with archive.open(f'olist_{name}_dataset.csv') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != MEMBERS[name]:
            raise ValueError(f'Unexpected {name} file')
        stream.seek(0)
        yield from csv.DictReader(io.TextIOWrapper(stream, encoding='utf-8', newline=''))


def distribution(values):
    counts = sorted(values)
    n = len(counts)
    return {'p50': counts[(n-1)//2], 'p95': counts[(95*n-1)//100], 'max': counts[-1]}


def profile(archive):
    def places(role):
        return {r[role + '_id']: (r[role + '_city'], r[role + '_state'])
                for r in rows(archive, role + 's')}

    customers, sellers = places('customer'), places('seller')
    orders = {r['order_id']: r for r in rows(archive, 'orders')}
    lines = defaultdict(list)
    for row in rows(archive, 'order_items'):
        lines[row['order_id']].append((row['seller_id'], row['product_id']))
    if len(orders) != 99441 or sum(map(len, lines.values())) != 112650 or lines.keys() - orders.keys():
        raise ValueError('Unexpected order or item counts')

    delivered = {k for k, r in orders.items() if r['order_status'] == 'delivered'}
    city_lines = {k: [(s, p) for s, p in pairs if sellers[s] == CITY] for k, pairs in lines.items()}
    city = {k for k, pairs in city_lines.items() if pairs}
    cohort = delivered & city
    destinations = {k for k in delivered if customers[orders[k]['customer_id']] == CITY}
    days = {k: date.fromisoformat(orders[k]['order_purchase_timestamp'][:10]) for k in cohort}

    def summarize(keys):
        pairs = Counter(pair for k in keys for pair in city_lines[k])
        # One hit per order for repeat demand, regardless of repeated item rows.
        demand = Counter(pair for k in keys for pair in set(city_lines[k]))
        orders_per_seller = Counter(s for k in keys for s in {s for s, _ in city_lines[k]})
        return {
            'orders': len(keys),
            'city_item_rows': pairs.total(),
            'sellers': len(orders_per_seller),
            'orders_per_active_seller': distribution(orders_per_seller.values()),
            'products': len({p for _, p in pairs}),
            'seller_products': len(pairs),
            'seller_products_in_multiple_orders': sum(n > 1 for n in demand.values()),
            'seller_products_in_10_plus_orders': sum(n >= 10 for n in demand.values()),
            'max_orders_per_seller_product': max(demand.values()),
            'orders_with_multiple_city_rows': sum(len(city_lines[k]) > 1 for k in keys),
            'orders_repeating_a_city_pair': sum(len(set(city_lines[k])) < len(city_lines[k]) for k in keys),
            'orders_with_multiple_city_products': sum(len({p for _, p in city_lines[k]}) > 1 for k in keys),
            'orders_with_multiple_sellers_anywhere': sum(len({s for s, _ in lines[k]}) > 1 for k in keys),
            'orders_with_noncity_rows': sum(len(city_lines[k]) != len(lines[k]) for k in keys),
            'orders_with_multiple_city_sellers': sum(len({s for s, _ in city_lines[k]}) > 1 for k in keys),
        }

    def period(start, length):
        end = start + timedelta(days=length)
        selected = {k for k, day in days.items() if start <= day < end}
        daily = Counter(days[k] for k in selected)
        counts = [daily[start + timedelta(days=i)] for i in range(length)]
        return {
            'first_purchase_day': start.isoformat(),
            'last_purchase_day': (end - timedelta(days=1)).isoformat(),
            'days': length,
            'orders_per_day': distribution(counts),
            **summarize(selected),
        }

    times = Counter()
    for k in cohort:
        order = orders[k]
        placed = order['order_purchase_timestamp']
        handoff = order['order_delivered_carrier_date']
        arrival = order['order_delivered_customer_date']
        if not handoff or not arrival:
            times['missing_handoff_or_arrival'] += 1
        elif not placed <= handoff < arrival:
            times['invalid_chronology'] += 1
        else:
            times['ordered_timestamps'] += 1

    return {
        'source': 'https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce',
        'attribution': 'Brazilian E-Commerce Public Dataset by Olist, CC BY-NC-SA 4.0',
        'license': 'https://creativecommons.org/licenses/by-nc-sa/4.0/',
        'archive_sha256': ARCHIVE,
        'csv_sha256': MEMBERS,
        'national': {'orders': len(orders), 'item_rows': sum(map(len, lines.values())),
                     'delivered_orders': len(delivered)},
        'delivered_geographies': {
            'seller_in_sp_state': sum(any(sellers[s][1] == 'SP' for s, _ in lines[k]) for k in delivered),
            'seller_in_sao_paulo_city': len(cohort),
            'customer_in_sao_paulo_city': len(destinations),
            'both_in_sao_paulo_city': len(destinations & cohort),
        },
        'city_seller_orders_by_status': Counter(orders[k]['order_status'] for k in city),
        'delivered_city_seller_orders': summarize(cohort),
        'delivered_city_order_timestamps': times,
        'delivered_city_orders_by_purchase_month': Counter(d.strftime('%Y-%m') for d in days.values()),
        'delivered_city_purchase_windows': [period(date(2017, 11, 1), 30)] + [
            period(date(2018, 1, 1), n) for n in (28, 91, 182)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--check', action='store_true', help='Compare to the saved aggregate profile')
    args = parser.parse_args()
    with args.archive.open('rb') as src:
        if hashlib.file_digest(src, 'sha256').hexdigest() != ARCHIVE:
            parser.error('Unexpected archive SHA-256. Use the pinned source.')
        with ZipFile(src) as archive:
            data = json.dumps(profile(archive), indent=2, sort_keys=True) + '\n'
    if args.check:
        if data != Path(__file__).with_suffix('.json').read_text(encoding='utf-8'):
            raise SystemExit('Aggregate profile differs from saved record')
        print('Verified Olist inventory profile')
    else:
        print(data, end='')


if __name__ == '__main__':
    main()
