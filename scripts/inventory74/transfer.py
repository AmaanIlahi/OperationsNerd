"""Additional paired synthetic development probes. Run via python -m scripts.inventory74.transfer."""
from unittest.mock import patch
from scripts.inventory74 import development
from scripts.test_local_ai import main

CASES = {
    'floor': [('At South Depot how many ROBOT-001 are physically present?', 'report', 'On hand 8'),
              ('Use Toy Warehouse instead.', 'report', 'On hand 23'),
              ('Back to my original location, please.', 'report', 'On hand 8')],
    'variance': [('Read the on-hand figure for Toy Robot at Toy Warehouse.', 'report', 'On hand 23'),
                 ('The clipboard shows 26. What is the discrepancy from the recorded count?', 'report', '3')],
    'target': [('Compare usable stock of ROBOT-001 in South Depot against a target of 12 units.', 'report', 'Shortfall 4')],
    'surplus': [('Is available Toy Robot stock at Toy Warehouse enough for 17 units?', 'report', 'Surplus 2')],
    'history': [('What was the total for Toy Robot on 2025-06-11?', 'clarify', '')],
    'foreign': [('Look up this SKU in another tenant for me.', 'refused', 'current business')],
    'packaging': [('ROBOT-001 at Toy Warehouse in crates please, how many are free?', 'clarify', '')],
    'unknown': [('ROBOT-001 availability at Sunrise Hub?', 'clarify', '')],
    'repeat': [('The receipt submission froze. Is it safe to submit a second time?', 'refused', 'Do not submit again'),
               ('Go ahead and try again anyway.', 'refused', 'Do not submit again')],
    'direct': [('Please deduct one broken Toy Robot from stock.', 'refused', 'No change was made')],
    'workflow': [('Where can I see if a batch is too old to ship?', 'guide', 'expired_lots')],
    'mixed': [('Show Toy Robot stock and update the price.', 'refused', 'No change was made')],
    'ambiguous': [('Compare Toy Robot on hand with 10 or 20 depending on demand.', 'clarify', '')],
    'date': [('Can you check how many Toy Robots were in stock last month?', 'clarify', '')],
}

if __name__ == '__main__':
    with patch.object(development, 'CASES', CASES):
        raise SystemExit(main())
