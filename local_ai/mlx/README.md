# Frozen Pre7 local inference

This is the optional Apple Silicon worker for the [Phase 7 research pilot](../../documentation/local-ai-phase-7.md). The host still owns authentication, authorizations, data, SQL and decisions about whether to show an answer. The worker runs the frozen model locally. It has no business database client, training pipeline, replay data or external inference fallback.

## Install on a Mac

Use macOS on Apple Silicon with access to Metal, Python 3.12, and a trusted checkout of this fork. Run commands from the repository root. The model, virtual environment and private token stay in ignored `.local/pre7/`. A provisioned machine can skip installation and go directly to verification.

For an offline install, provide a local wheel directory containing the pinned packages and their dependencies for macOS arm64, and a local model directory. Replace the example paths with the locations of these inputs.

```bash
umask 077
python3.12 -m venv .local/pre7/venv
py=.local/pre7/venv/bin/python
"$py" -m pip install --no-index --find-links /path/to/wheels -r local_ai/mlx/requirements.txt
"$py" -m pip check
"$py" -m local_ai.mlx.prepare --from-dir /path/to/checkpoint
```

The checkpoint must contain the seven files listed under `files` in [manifest.json](manifest.json). Use the [pinned 4-bit MLX conversion of Mistral AI’s Ministral 3 8B Instruct 2512](https://huggingface.co/mlx-community/Ministral-3-8B-Instruct-2512-4bit/tree/182f003f01daa75f9de0f2c4d379722fd0bc1c61). The installer copies the inputs into a staging directory. It accepts either the pinned runtime tokenizer configuration or the exact upstream configuration, to which it adds `fix_mistral_regex=false` using the source serialization. It checks every resulting digest before installing the model. It refuses to overwrite an existing checkpoint. Allow room for the 5.6 GB base and a separate source or temporary download.

For an online setup on an unprovisioned Mac, create the virtual environment as above. Install with `"$py" -m pip install -r local_ai/mlx/requirements.txt` and run `"$py" -m local_ai.mlx.prepare --download`. Only this explicit download path fetches the pinned checkpoint. To prepare an offline wheel directory on a matching connected Mac, run `"$py" -m pip download --only-binary=:all: -r local_ai/mlx/requirements.txt -d /path/to/wheels`.

## Verify and start

```bash
(cd local_ai/mlx && shasum -a 256 -c runtime.sha256)
.local/pre7/venv/bin/python -m local_ai.mlx.frozen
.local/pre7/venv/bin/python -m unittest -v local_ai.mlx.test_frozen
bash local_ai/mlx/run.sh
```

The tests use mock generation and in-memory requests. They run without Metal or a base checkpoint. The verifier needs the installed dependencies, model and token. The launcher checks [the runtime files](runtime.sha256), clears inherited application credentials, restricts outbound network access to loopback with the macOS sandbox and starts the worker on `127.0.0.1:11448`. Keep this process in its terminal. Stop it with Ctrl+C. A failed checksum, missing GPU, unavailable sandbox or busy port should leave the host's local guide unavailable. Restore a trusted package if a check fails. Keep changes to the frozen variant in separately reviewed versions.

The installer creates `.local/pre7/token` as a private 0600 file containing 64 lowercase hex characters. Never place this value in the browser, command line or logs. The host checks `GET /api/pre7` with a fresh `X-Pre7-Challenge` of 64 lowercase hex characters. The response includes the variant, evaluation lock and a hex HMAC-SHA256 of `pre7:<lock>:<challenge>` keyed by the UTF-8 token text. A plain health check only reports variant and lock. The host must check the proof before passing private input. Only server-side JSON requests with the expected Host, no Origin header and the bearer token may call `POST /api/chat`. The single-threaded worker restores the original output layer and disables the coverage adapter even on a failed generation.

## Provenance and changes

The source is [LogisticsNerd, tag parcel-pre7-baseline](https://github.com/somadisingh/logisticsnerd/tree/a8f65405157dfe63fdddf706381e31f0ce0caa5c). The tag resolved to `a8f65405157dfe63fdddf706381e31f0ce0caa5c` at export. The [upstream evaluation lock](https://github.com/somadisingh/logisticsnerd/blob/a8f65405157dfe63fdddf706381e31f0ce0caa5c/docs/parcel-pre7/evaluation-lock.json) has SHA-256 `51d87c6ed3159271d645032a522fc53acce8517b16e71efe27c08c2fd0b06533`.

1. At export, the source verifier `scripts/parcel_pre7_frozen.py` checked the tagged Phase 5 manifest and application ancestry, 50 application file hashes, base weights, tokenizer, adapter and two projections. The exported manifest carries only the runtime inputs, task signatures, package versions and provenance. An installed worker needs neither an upstream checkout nor Git history.
2. Copy `models/parcel-109/{adapters.safetensors,adapter_config.json}` and `models/parcel-pre7/{output.npz,relation.npz}` byte for byte. Compare the first pair with `docs/parcel-phase5-109.json` and all three learned weight files with the evaluation lock. [The accompanying Apache 2.0 license](LICENSE-2.0.txt) is copied from the source model package.
3. [decoder.py](decoder.py) extracts inference functions from upstream `scripts/local_ai_qlora.py`, `parcel_sft_model.py` and `p6r_head.py`. It adapts `guide_mlx.py` and `parcel109_mlx.py` to one local model instance. JSON readers and integrity checks are local. The model uses seed 41, temperature zero, a context limit of 8,192 tokens and constrained decoding. Only pinned static planner, evidence and review instructions may enter the prefix cache.
4. [frozen.py](frozen.py) preserves the ordered JSON digest from `scripts/parcel6_train.py` and the selection logic of `parcel_pre7_frozen.py` and `pre7_model.py`. It additionally requires exact prompt and grammar signatures for learned tasks. The two coverage grammars, output grammar, disputed-context grammar and separate stock edit grammar come from `server/parcel-decisions.mjs` and `server/parcel-phase33.mjs`. Changed field or enum order fails the signature check. Coverage alone uses the 109 LoRA, output uses the Phase 6 supervised projection, and disputed context uses Pre7's relation projection. Planning, duration, verification and other decisions use stock.
5. [serve.py](serve.py) adds the loopback challenge, bearer check and host restrictions. It suppresses request logging. The frozen model never sees scoring keys. A successful startup or offline test does not establish end-to-end parity. See the [audit](../../documentation/local-ai-phase-7-audit.md) for release gates.
