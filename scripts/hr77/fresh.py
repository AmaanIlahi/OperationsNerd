"""One separate synthetic transfer study, using the standard HR evaluator and a new output."""
from hashlib import sha256
import json
import sys
from unittest.mock import patch

from scripts.hr77 import evaluate
from scripts.test_local_ai import main


def study():
    raw = (evaluate.ROOT/'fresh.json').read_bytes()
    if sha256(raw).hexdigest() != '9b47528c0a8318ef3bcc43882855a674cf339f5a1b823a4ecf2a068b94ab6ab8':
        raise ValueError('Changed study')
    return {'fresh': json.loads(raw)}


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Supply a new output path')
    hashes = evaluate.hashes
    def sources():
        return hashes() | {'scripts/hr77/fresh.json': sha256((evaluate.ROOT/'fresh.json').read_bytes()).hexdigest()}
    with patch.object(evaluate, 'panels', study), patch.object(evaluate, 'hashes', sources), \
            patch.object(sys, 'argv', [__file__, '--hr', '--live', '--hr-output', sys.argv[1]]):
        raise SystemExit(main())
