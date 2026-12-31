"""Run all registered local AI boundaries. No configured application database is used."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, '-B']
# Add each new module's isolated API runner without replacing prior entries.
API_SUITES = {'logistics': (), 'inventory': ('--inventory',), 'crm': ('--crm',)}


def run(*args, **kwargs):
    print('+', *args, flush=True)
    subprocess.run([*PY, *args], cwd=ROOT, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='Trusted frozen source for the 47-conversation replay')
    parser.add_argument('--live', action='store_true', help='Also run the live Logistics, inventory and CRM panels')
    args = parser.parse_args()
    run('-m', 'unittest', 'local_ai.mlx.test_frozen', 'operations_nerd.tests.test_logistics_local_ai',
        'scripts.inventory74.test_regression', 'scripts.crm75.test_regression')
    for flags in API_SUITES.values():
        run('scripts/test_local_ai.py', *flags)
    if args.source:
        with tempfile.TemporaryDirectory() as tmp:
            replay = Path(tmp) / 'replay.json'
            with replay.open('x') as stream:
                run('-m', 'scripts.pre7_parity', '--source', str(args.source.resolve()), '--mode', 'replay',
                    stdout=stream)
            run('-m', 'scripts.pre7_parity.check_locked', '--replay', str(replay))
    if args.live:
        run('scripts/test_local_ai.py', '--live')
        run('-m', 'scripts.inventory74.regression')
        run('-m', 'scripts.inventory74.regression', '--catalog')
        run('scripts/test_local_ai.py', '--crm', '--live')


if __name__ == '__main__':
    main()
