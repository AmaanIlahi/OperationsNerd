"""One-time installation from a local checkpoint or an explicit pinned download."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import tempfile

from .frozen import LOCAL, MODEL, SPEC, check_files, read_token, sha, verify


def install(source):
    with tempfile.TemporaryDirectory(dir=LOCAL) as scratch:
        staged = Path(scratch) / 'model'
        staged.mkdir()
        for name in SPEC['files']:
            if source is None:
                from huggingface_hub import hf_hub_download
                path = Path(hf_hub_download(SPEC['base'], name, revision=SPEC['revision'],
                                            cache_dir=scratch, token=False))
            else:
                path = source / name
            target = staged / name
            if name == 'tokenizer_config.json' and sha(path) == SPEC['original_tokenizer_config']:
                # Same normalization as LogisticsNerd prepare_ministral. The pinned
                # pretokenizer already contains the corrected pattern.
                config = json.loads(path.read_bytes())
                config['fix_mistral_regex'] = False
                target.write_text(json.dumps(config, indent=2, ensure_ascii=False) + '\n',
                                  encoding='utf-8')
            else:
                shutil.copyfile(path, target)
        check_files(staged, SPEC['files'])
        staged.rename(MODEL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--from-dir', type=Path)
    source.add_argument('--download', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    LOCAL.mkdir(parents=True, exist_ok=True)
    if LOCAL.resolve() != LOCAL:
        parser.error('Use a private local installation directory')
    if not MODEL.exists():
        if not (args.download or args.from_dir):
            parser.error('Supply --from-dir or --download to install the base')
        install(args.from_dir)
    verify()
    path = LOCAL / 'token'
    if not path.exists():
        with path.open('x', encoding='ascii') as f:
            f.write(secrets.token_hex(32))
    read_token()
    print('Verified local Pre7 inputs')


if __name__ == '__main__':
    main()
