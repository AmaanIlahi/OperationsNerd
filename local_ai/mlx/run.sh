#!/bin/bash
# Use a clean environment, offline tokenizer and model, no external network.
set -euo pipefail
cd "$(dirname "$0")/../.."
(cd local_ai/mlx && /usr/bin/env -i PATH=/usr/bin:/bin /usr/bin/shasum -a 256 -cs runtime.sha256)
profile='(version 1) (allow default) (deny network-outbound) (allow network-outbound (remote ip "localhost:*"))'
exec /usr/bin/env -i HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}" PATH=/usr/bin:/bin \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false \
    /usr/bin/sandbox-exec -p "$profile" "$PWD/.local/pre7/venv/bin/python" -Bs -m local_ai.mlx.serve
