"""Local Ollama provider; no API key. Requests go to this machine, and cloud models are refused.

Official API: https://docs.ollama.com/api/chat
Structured output: https://docs.ollama.com/capabilities/structured-outputs
Endpoint, model, context size, timeout and keep-alive come from the server environment only.
"""
import ipaddress
import json
import os
import re
import time
from urllib.parse import urlsplit

import httpx

from agentic.baseten_llm import typed_schema
from agentic.llm import LLMError, LLMResult

DEFAULT_MODEL = "ministral-3:8b-instruct-2512-q4_K_M"
DEFAULT_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_NUM_CTX = 16384
DEFAULT_TIMEOUT_SECONDS = 180
DEFAULT_KEEP_ALIVE = "30m"
# Limits for everything but the wait for the answer.
CONNECT_SECONDS, WRITE_SECONDS, POOL_SECONDS = 5, 30, 10
MAX_OUTPUT_TOKENS = 8192
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_TEXT_CHARS = 65536


def get_model():
    model = (os.environ.get("OLLAMA_MODEL") or DEFAULT_MODEL).strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}", model):
        raise LLMError("OLLAMA_MODEL must be a valid model name")
    # The tag follows a colon in the last path segment; an earlier colon is a registry port.
    tag = model.rsplit("/", 1)[-1].partition(":")[2].lower()
    if tag == "cloud" or tag.endswith("-cloud"):
        raise LLMError(f"OLLAMA_MODEL {model!r} is a cloud model, which sends prompts to ollama.com; "
                       "choose a local model")
    return model


def get_base_url():
    base = (os.environ.get("OLLAMA_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
    try:
        parsed = urlsplit(base)
        host = parsed.hostname or ""
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
        parsed.port     # raises ValueError when the port is not a valid number
        if (parsed.scheme != "http" or not loopback or parsed.path or parsed.query or parsed.fragment
                or parsed.username is not None or parsed.password is not None):
            raise ValueError()
    except ValueError:
        raise LLMError("OLLAMA_BASE_URL must be a loopback address such as " + DEFAULT_BASE_URL) from None
    return base


def _positive_int(name, default):
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    if not re.fullmatch(r"[1-9][0-9]{0,6}", raw):
        raise LLMError(f"{name} must be a positive whole number")
    return int(raw)


def get_num_ctx():
    return _positive_int("OLLAMA_NUM_CTX", DEFAULT_NUM_CTX)


def get_timeout_seconds():
    """How long to wait for the answer; the first call also loads the model."""
    return _positive_int("OLLAMA_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)


def max_call_seconds():
    """The longest one call can take before it gives up."""
    return CONNECT_SECONDS + WRITE_SECONDS + POOL_SECONDS + get_timeout_seconds()


def get_keep_alive():
    """How long Ollama keeps the model loaded after an answer: a duration such as
    "30m" or "1h30m", or whole seconds, where 0 unloads at once and -1 never does."""
    raw = (os.environ.get("OLLAMA_KEEP_ALIVE") or "").strip()
    if not raw:
        return DEFAULT_KEEP_ALIVE
    if re.fullmatch(r"-1|0|[1-9][0-9]{0,6}", raw):
        return int(raw)         # Ollama reads a string without a unit as an error
    if re.fullmatch(r"(?:[1-9][0-9]{0,6}[smh]){1,3}", raw):
        return raw
    raise LLMError("OLLAMA_KEEP_ALIVE must be a duration such as 30m or 2h, a number of seconds, 0 or -1")


def _ollama_schema(response_schema):
    """The typed schema, adjusted for what small local models get wrong: `ref` is mandatory
    on a new entity type (without it nothing can attach fields to the type), and a new field
    cannot be marked required (they do that unasked; update_field still can). This only
    shapes what Ollama generates; the server still validates every operation."""
    schema = typed_schema(response_schema)
    items = schema.get("properties", {}).get("operations", {}).get("items", {})
    for operation in items.get("anyOf", []):
        if operation["properties"]["op"].get("const") == "create_entity_type":
            ref = next(choice for choice in operation["properties"]["ref"]["anyOf"] if choice["type"] == "string")
            operation["properties"]["ref"] = ref
            operation["required"] = [*operation["required"], "ref"]
        elif operation["properties"]["op"].get("const") == "add_field":
            del operation["properties"]["required"]
    return schema


def _milliseconds(nanoseconds):
    return nanoseconds // 1_000_000 if type(nanoseconds) is int and nanoseconds >= 0 else None


def _tokens(value):
    return value if type(value) is int and value >= 0 else None


def _answer(data, requested_model, latency_ms):
    try:
        if data.get("done") is not True or data.get("done_reason") != "stop":
            raise LLMError("Ollama did not complete the structured answer; shorten the request "
                           "or raise OLLAMA_NUM_CTX")
        text = data["message"]["content"]
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
            raise LLMError("Ollama did not return a bounded structured answer")
        if not isinstance(json.loads(text), dict):
            raise LLMError("Ollama did not return a JSON object")
        model = data.get("model")
        if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}", model):
            model = requested_model
        return LLMResult(text=text, model=model, input_tokens=_tokens(data.get("prompt_eval_count")),
                         output_tokens=_tokens(data.get("eval_count")), latency_ms=latency_ms,
                         load_ms=_milliseconds(data.get("load_duration")),
                         prompt_ms=_milliseconds(data.get("prompt_eval_duration")),
                         generation_ms=_milliseconds(data.get("eval_duration")))
    except (KeyError, IndexError, TypeError, AttributeError, ValueError):
        raise LLMError("Ollama returned an unreadable structured answer") from None


def call_structured(system, messages, response_schema):
    model, base, num_ctx = get_model(), get_base_url(), get_num_ctx()
    seconds, keep_alive = get_timeout_seconds(), get_keep_alive()
    timeout = httpx.Timeout(connect=CONNECT_SECONDS, read=seconds, write=WRITE_SECONDS, pool=POOL_SECONDS)
    body = {"model": model, "messages": [{"role": "system", "content": system}, *messages],
            "stream": False, "format": _ollama_schema(response_schema), "keep_alive": keep_alive,
            # Ollama's default is to drop old messages that do not fit. Ask for an error instead.
            "truncate": False, "shift": False,
            "options": {"num_ctx": num_ctx, "num_predict": MAX_OUTPUT_TOKENS, "temperature": 0}}
    started = time.monotonic()
    try:
        # trust_env=False: an HTTP_PROXY setting must not carry prompts off this machine.
        with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
            with client.stream("POST", base + "/api/chat", json=body) as response:
                if response.status_code == 404:
                    raise LLMError(f"Ollama model {model!r} was not found; run: ollama pull {model}")
                if response.status_code != 200:
                    raise LLMError(f"Ollama returned HTTP {response.status_code}; if the conversation "
                                   f"is long, raise OLLAMA_NUM_CTX (now {num_ctx})")
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise LLMError("Ollama response exceeded the size limit")
                    chunks.append(chunk)
        data = json.loads(b"".join(chunks))
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise LLMError(f"Ollama is not running at {base}; start it with: ollama serve") from None
    except httpx.ReadTimeout:
        raise LLMError(f"Ollama did not answer within {seconds} seconds; "
                       "raise OLLAMA_TIMEOUT_SECONDS or use a smaller model") from None
    except httpx.HTTPError as error:
        raise LLMError(f"Could not get an answer from Ollama ({type(error).__name__})") from None
    except (ValueError, UnicodeError):
        raise LLMError("Ollama returned an unreadable response") from None
    latency_ms = max(0, int((time.monotonic() - started) * 1000))
    return _answer(data, model, latency_ms)
