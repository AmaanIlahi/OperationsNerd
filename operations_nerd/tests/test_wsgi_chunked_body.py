"""
Chunked request bodies through the WSGI entry point.

wsgiref (and uWSGI without its own de-chunking) hands the raw chunk framing to
wsgi.input and leaves CONTENT_LENGTH unset, so the app used to see an empty body
and answer 422 while the body-size limit never saw the bytes. wsgi.py now decodes
the framing itself, enforcing MAX_BODY_BYTES while reading.

Run like the others: python tests/test_wsgi_chunked_body.py from operations_nerd/.
"""

import http.client
import io
import json
import os
import sys
import tempfile
import threading
from wsgiref.simple_server import WSGIRequestHandler, make_server

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

WORKDIR = tempfile.mkdtemp()
os.environ.update({
    "APP_ENV": "production",
    "SESSION_SECRET": "x" * 40,
    "LLM_PROVIDER": "stub",
    "SIGNUP_INVITE_CODE": "let-me-in",
    "RATE_LIMIT_ENABLED": "0",
    "DATABASE_PATH": os.path.join(WORKDIR, "operations_nerd.db"),
})
os.environ.pop("CONFIG_AGENT_ENABLED", None)
os.environ.pop("MAX_BODY_BYTES", None)
os.chdir(WORKDIR)
sys.path.insert(0, ROOT)

import wsgi                                    # noqa: E402

PASSWORD = "correct horse battery"


def frame(*chunks, trailer=b""):
    """Encode chunks the way a client on the wire does."""
    out = b"".join(b"%x\r\n" % len(chunk) + chunk + b"\r\n" for chunk in chunks)
    return out + b"0\r\n" + trailer + b"\r\n"


def decode(raw, limit=1024):
    return wsgi.decode_chunked_body(io.BytesIO(raw), limit)


class NoBodyReads(io.BytesIO):
    """Fails the test if the decoder reads body bytes after refusing."""

    def read(self, size=-1):
        raise AssertionError("decoder read body bytes it had already decided to refuse")


# --- the decoder on its own -------------------------------------------------

def test_decodes_a_single_chunk():
    body, refusal = decode(frame(b"hello"))
    assert refusal is None and body == b"hello"


def test_decodes_several_chunks_in_order():
    body, refusal = decode(frame(b"one", b"two", b"three"))
    assert refusal is None and body == b"onetwothree"


def test_ignores_chunk_extensions():
    raw = b"5;name=value\r\nhello\r\n0\r\n\r\n"
    body, refusal = decode(raw)
    assert refusal is None and body == b"hello"


def test_accepts_uppercase_hex_sizes():
    raw = b"A\r\n0123456789\r\n0\r\n\r\n"
    body, refusal = decode(raw)
    assert refusal is None and body == b"0123456789"


def test_accepts_a_body_exactly_at_the_limit():
    body, refusal = decode(frame(b"x" * 64), limit=64)
    assert refusal is None and body == b"x" * 64


def test_refuses_a_body_one_byte_over_the_limit():
    body, refusal = decode(frame(b"x" * 65), limit=64)
    assert body is None
    assert refusal[0].startswith("413"), refusal


def test_refuses_without_reading_the_body_it_is_refusing():
    raw = b"%x\r\n" % (1024 * 1024) + b"x" * 16          # declares far more than the limit
    stream = NoBodyReads(raw)
    body, refusal = wsgi.decode_chunked_body(stream, 1024)
    assert body is None and refusal[0].startswith("413"), refusal


def test_refuses_a_malformed_chunk_size():
    body, refusal = decode(b"zz\r\nhello\r\n0\r\n\r\n")
    assert body is None and refusal[0].startswith("400"), refusal


def test_refuses_a_chunk_size_line_that_never_ends():
    body, refusal = decode(b"5" * 4000)
    assert body is None and refusal[0].startswith("400"), refusal


def test_refuses_chunk_data_without_its_crlf():
    raw = b"5\r\nhelloXX0\r\n\r\n"
    body, refusal = decode(raw)
    assert body is None and refusal[0].startswith("400"), refusal


def test_refuses_a_truncated_chunk():
    raw = b"a\r\nhello\r\n"                                # declares ten bytes, sends five
    body, refusal = decode(raw)
    assert body is None and refusal[0].startswith("400"), refusal


def test_refuses_a_stream_that_ends_before_the_final_chunk():
    body, refusal = decode(b"5\r\nhello\r\n")              # no terminating zero chunk
    assert body is None and refusal[0].startswith("400"), refusal


def test_accepts_an_empty_chunked_body():
    body, refusal = decode(b"0\r\n\r\n")
    assert refusal is None and body == b""


def test_drops_trailer_fields_after_the_final_chunk():
    body, refusal = decode(frame(b"hello", trailer=b"X-Checksum: abc\r\n"))
    assert refusal is None and body == b"hello"


def test_refuses_an_oversized_trailer_section():
    trailer = b"".join(b"X-Pad-%d: %s\r\n" % (i, b"y" * 200) for i in range(60))
    body, refusal = decode(frame(b"hello", trailer=trailer))
    assert body is None and refusal[0].startswith("400"), refusal


# --- through the WSGI entry point -------------------------------------------

class _Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


_server = make_server("127.0.0.1", 0, wsgi.application, handler_class=_Quiet)
PORT = _server.server_address[1]
threading.Thread(target=_server.serve_forever, daemon=True).start()


def chunked_post(path, chunks, payload=None, declare_length=None):
    """POST with Transfer-Encoding: chunked, framed by hand (http.client won't)."""
    if payload is not None:
        chunks = [payload[i:i + 7] for i in range(0, len(payload), 7)]     # odd sizes on purpose
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    conn.putrequest("POST", path)
    conn.putheader("Content-Type", "application/json")
    conn.putheader("Connection", "close")
    if declare_length is not None:
        conn.putheader("Content-Length", str(declare_length))
    conn.putheader("Transfer-Encoding", "chunked")
    conn.endheaders()
    try:
        for chunk in chunks:
            conn.send(b"%x\r\n" % len(chunk) + chunk + b"\r\n")
        conn.send(b"0\r\n\r\n")
    except (BrokenPipeError, ConnectionResetError):
        pass
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = raw
    return resp.status, parsed


def plain_call(method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    data = json.dumps(body) if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    conn.request(method, path, body=data, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = raw
    return resp.status, parsed


def test_chunked_signup_reaches_the_app():
    payload = json.dumps({"email": "chunked@example.com", "password": PASSWORD,
                          "invite_code": "let-me-in"}).encode()
    status, body = chunked_post("/api/auth/signup", [], payload=payload)
    assert status == 201, f"a chunked body must reach the app, got {status}: {body}"


def test_chunked_request_with_trailers_reaches_the_app():
    payload = json.dumps({"email": "trailers@example.com", "password": PASSWORD,
                          "invite_code": "let-me-in"}).encode()
    status, body = chunked_post("/api/auth/signup", [payload])
    assert status == 201, f"got {status}: {body}"


def test_chunked_oversized_body_is_refused_with_413():
    os.environ["MAX_BODY_BYTES"] = "1024"
    try:
        chunks = [b"x" * 1024 for _ in range(4)]
        status, body = chunked_post("/api/auth/signup", chunks)
    finally:
        del os.environ["MAX_BODY_BYTES"]
    assert status == 413, f"expected 413, got {status}: {body}"
    assert "too large" in json.dumps(body).lower()


def test_content_length_and_chunked_together_are_refused():
    payload = b'{"email":"both@example.com"}'
    status, body = chunked_post("/api/auth/signup", [payload], declare_length=len(payload))
    assert status == 400, f"ambiguous framing should be 400, got {status}: {body}"


def test_ordinary_requests_are_untouched():
    status, body = plain_call("GET", "/healthz")
    assert status == 200 and body == {"status": "ok"}
    status, _ = plain_call("POST", "/api/auth/signup",
                           {"email": "plain@example.com", "password": PASSWORD, "invite_code": "let-me-in"})
    assert status == 201


def test_oversized_body_with_content_length_is_still_refused():
    status, _ = plain_call("POST", "/api/auth/signup",
                           {"email": "big@example.com", "password": "x" * 2_000_000,
                            "invite_code": "let-me-in"})
    assert status == 413


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as e:
            failed += 1
            print("FAIL", name, "-", repr(e))
    _server.shutdown()
    print(f"\n{len(tests) - failed} tests passed" + (f", {failed} FAILED" if failed else ""))
    sys.exit(1 if failed else 0)
