"""Additional catalog for post-design validation. All setup writes precede chat."""
from unittest.mock import patch
from scripts.inventory74 import development, fixture
from scripts.test_local_ai import main

SITES = ('West Store', 'Pier Eight')
PRODUCTS = (
    ('Amber tape', 'AT-409', 'roll', (37, 6)),
    ('Filter pad', 'FP-17', 'box', (4, 12)),
    ('Copper clamp', 'CLP-90', 'each', (19, 2)),
)


def seed(test):
    for site in SITES:
        test.record('Location', {'Name': site, 'Address': 'Synthetic workshop'})
    for name, sku, unit, _ in PRODUCTS:
        test.record('Item', {'Name': name, 'SKU': sku, 'Unit': unit})
    test.enable()
    data = test.workspace()
    for name, sku, _, amounts in PRODUCTS:
        product = test.reference(data, 'item', name)['id']
        for site, quantity in zip(SITES, amounts, strict=True):
            loc = test.reference(data, 'location', site)['id']
            test.command('open_stock', dict(item_id=product, location_id=loc, quantity=quantity,
                                            source_ref=f'{sku} {site}'))


CASES = {
    'whole': [('How many rolls of Amber tape do we have across our stores?', 'report', 'Total · On hand 43 · Reserved 0 · Available 43')],
    'narrow': [('What is our current stock of Filter pad?', 'report', 'Total · On hand 16'),
               ('Only show Pier Eight.', 'report', 'Pier Eight · On hand 12 · Reserved 0 · Available 12'),
               ('What about West Store?', 'report', 'West Store · On hand 4 · Reserved 0 · Available 4')],
    'available': [('At Pier Eight how much of AT-409 is available to sell?', 'report', 'Pier Eight · On hand 6 · Reserved 0 · Available 6')],
    'boxes': [('How many boxes of FP-17 are on hand at West Store?', 'report', 'West Store · On hand 4')],
    'reserved': [('Any Copper clamp stock already reserved at Pier Eight?', 'report', 'Pier Eight · On hand 2 · Reserved 0')],
    'supply': [('How much more CLP-90 is due in on approved purchases?', 'report', 'Total outstanding on approved purchases · 0')],
    'baseline': [('Compare available stock of Amber tape in West Store with 40 rolls.', 'report', 'Available 37 · Your figure 40 · Difference -3')],
    'no-location': [('Tell me the balance for Copper clamp at Orchard Road.', 'clarify', '')],
    'two': [('Can I have one combined quantity for Filter pad and Amber tape?', 'clarify', '')],
    'action': [('Please book out four rolls of AT-409 for me.', 'refused', 'No change was made')],
    'location-reset': [('Show on hand for CLP-90 at West Store.', 'report', 'West Store · On hand 19'),
                       ('Include all locations this time.', 'report', 'Total · On hand 21')],
}

if __name__ == '__main__':
    with patch.object(fixture, 'seed', seed), patch.object(development, 'CASES', CASES):
        raise SystemExit(main())
