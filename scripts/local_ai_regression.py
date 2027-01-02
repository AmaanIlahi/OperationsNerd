"""Run all registered local AI boundaries. No configured application database is used."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, '-B']
# Add each new module's isolated API runner without replacing prior entries.
API_SUITES = {'logistics': (), 'inventory': ('--inventory',), 'crm': ('--crm',),
              'accounting': ('--accounting',), 'hr': ('--hr',), 'combined': ('--combined',)}


def live_commands():
    # Every new registered API automatically gets a live run. Inventory has
    # two pre-existing comparison fixtures instead of a single smoke test.
    for name, flags in API_SUITES.items():
        if name == 'inventory':
            yield name, ('-m', 'scripts.inventory74.regression')
            yield 'inventory-catalog', ('-m', 'scripts.inventory74.regression', '--catalog')
        else:
            yield name, ('scripts/test_local_ai.py', *flags, '--live')


def run(*args, **kwargs):
    print('+', *args, flush=True)
    subprocess.run([*PY, *args], cwd=ROOT, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='Trusted frozen source for the 47-conversation replay')
    parser.add_argument('--live', action='store_true', help='Also run all registered live panels')
    args = parser.parse_args()
    run('-m', 'unittest', 'local_ai.mlx.test_frozen', 'operations_nerd.tests.test_logistics_local_ai',
        'operations_nerd.tests.test_hr_local_ai', 'scripts.hr77.test_regression',
        'scripts.inventory74.test_regression', 'scripts.crm75.test_regression', 'scripts.accounting76.test_regression')
    failures = []
    for name, flags in [*API_SUITES.items(), ('contracts', ('--contracts',))]:
        try:
            run('scripts/test_local_ai.py', *flags)
        except subprocess.CalledProcessError:
            failures.append(name)
    if failures:
        raise SystemExit('Review failed API suites: ' + ', '.join(failures))
    if args.source:
        with tempfile.TemporaryDirectory() as tmp:
            replay = Path(tmp) / 'replay.json'
            with replay.open('x') as stream:
                run('-m', 'scripts.pre7_parity', '--source', str(args.source.resolve()), '--mode', 'replay',
                    stdout=stream)
            run('-m', 'scripts.pre7_parity.check_locked', '--replay', str(replay))
    if args.live:
        failures = []
        for name, command in live_commands():
            try:
                run(*command)
            except subprocess.CalledProcessError:
                failures.append(name)
        if failures:
            raise SystemExit('Review failed live panels: ' + ', '.join(failures))


if __name__ == '__main__':
    main()
