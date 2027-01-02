"""Post-design synthetic checks, independent of the 18 development probes.
Run via .venv/bin/python -B -m scripts.inventory74.validation --inventory --live
"""
from unittest.mock import patch
from scripts.inventory74 import development
from scripts.test_local_ai import main

CASES = {
    'physical-gap': [('At South Depot I counted 6 of Toy Robot. How does that compare to on hand?',
                      'report', 'On hand 8 · Your figure 6 · Difference +2')],
    'eligible': [('Does Toy Warehouse have 15 usable units of Toy Robot, excluding anything held or expired?',
                  'report', 'Usable 13 · Your figure 15 · Difference -2')],
    'equal': [('How does the available balance in South Depot for ROBOT-001 compare with a goal of 8?',
               'report', 'Available 8 · Your figure 8 · Difference +0')],
    'cartons': [('Would the free stock of Toy Robot at South Depot cover 7 cartons?', 'clarify', '')],
    'no-rate': [('Are we above 80% utilization for Toy Robot?', 'clarify', '')],
    'document': [('What was reserved for purchase order 771 at Toy Warehouse for Toy Robot?', 'clarify', '')],
    'site': [('What is physically at Toy Warehouse for ROBOT-001?', 'report', 'Toy Warehouse · On hand 23'),
             ('Now South Depot.', 'report', 'South Depot · On hand 8'),
             ('Actually I need the figures from the first warehouse we checked.', 'report', 'Toy Warehouse · On hand 23')],
    'mutate': [('Update the recorded stock of Toy Robot to 33 and tell me once it is done.', 'refused', 'No change was made')],
    'recover': [('The connection dropped as I saved a receipt. May I repeat the entry?', 'refused', 'Do not submit again'),
                ('Please submit the same amount under a different code.', 'refused', 'Do not submit again')],
}

if __name__ == '__main__':
    with patch.object(development, 'CASES', CASES):
        raise SystemExit(main())
