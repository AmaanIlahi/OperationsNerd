"""Frozen inputs and task selection. No model, test data or GPU needed to import."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

PACKAGE = Path(__file__).resolve().parent
LOCAL = PACKAGE.parents[1] / '.local' / 'pre7'
MODEL = LOCAL / 'model'
WEIGHTS = PACKAGE / 'weights'
MANIFEST_SHA = 'b4d758657c4518e69b6363a51e4e45f95747ce7be03697b9beea8dacfefdae35'


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _manifest():
    data = (PACKAGE / 'manifest.json').read_bytes()
    if hashlib.sha256(data).hexdigest() != MANIFEST_SHA:
        raise ValueError('Changed Pre7 manifest')
    return json.loads(data)


SPEC = _manifest()
LOCK = SPEC['lock']
MINISTRAL = SPEC['base']


def check_files(folder, hashes):
    if (folder.resolve() != folder or not folder.is_dir() or
            {f.name for f in folder.iterdir()} != set(hashes)):
        raise ValueError(f'Unexpected contents or path for {folder.name}')
    for name, expected in hashes.items():
        file = folder / name
        if file.is_symlink() or not file.is_file() or sha(file) != expected:
            raise ValueError(f'Changed Pre7 input {name}')


def verify():
    from importlib.metadata import version

    for dist, expected in SPEC['versions'].items():
        if version(dist) != expected:
            raise ValueError(f'Expected {dist}=={expected}')
    check_files(WEIGHTS, SPEC['weights'])
    check_files(MODEL, SPEC['files'])


def read_token(path=LOCAL / 'token'):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
            stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
        raise ValueError('Pre7 requires a private token file with mode 0600')
    token = path.read_text(encoding='ascii')
    if not re.fullmatch('[0-9a-f]{64}', token):
        raise ValueError('Invalid Pre7 token')
    return token


def digest(obj):
    # Keep object and enum order. The original decoder sees those exact tokens.
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def route(body):
    """Use only authenticated task definitions. User messages never select weights."""
    schema = body['format']
    prompt = body['messages'][0]['content']
    signature = digest(prompt)
    task = next((k for k, h in SPEC['prompts'].items() if h == signature), None)
    props = schema.get('properties', {})

    # Strengthen the export boundary. A changed review prompt must not silently
    # take stock, nor can a new domain activate a head with a field named coverage.
    if task in SPEC['signatures']:
        if digest([prompt, schema]) not in SPEC['signatures'][task]:
            raise ValueError('Unexpected ordered Pre7 schema')
        return 'stock' if task == 'edit' else task
    if {'relation', 'coverage', 'output'}.intersection(props):
        raise ValueError('Unregistered Pre7 task')

    # Preserve the upstream shape checks for the three excluded projections.
    if (task == 'duration' and (not props or any(
            f.get('enum') != ['lookback', 'transit'] for f in props.values()))
            or task == 'verify' and set(props) != {'missing', 'verdict'}
            or task == 'plan' and (not schema.get('anyOf') or any(
                'measure' not in b['properties'] for b in schema['anyOf']))):
        raise ValueError('Unexpected task schema')
    return 'stock'


if __name__ == '__main__':
    verify()
    read_token()
    print('Verified Pre7', LOCK)
