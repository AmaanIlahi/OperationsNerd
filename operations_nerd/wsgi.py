"""
WSGI entry point, for hosts that only run WSGI apps (PythonAnywhere).

The app is ASGI (FastAPI); a2wsgi's ASGIMiddleware lets a WSGI server call it.
Point the host's WSGI file at this module:

    from wsgi import application

Everywhere else (Docker, local development) keep using `uvicorn main:app`.
See documentation/deploy_pythonanywhere.md.
"""

import io
import json
import os
import sys
import threading

# main.py mounts StaticFiles("frontend") relative to the working directory and
# imports its packages by bare name, so run from this folder whatever the host
# started us in.
APP_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(APP_DIR)
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from a2wsgi import ASGIMiddleware

from agentic import config
from main import app

# ASGIMiddleware starts a background event-loop thread in its constructor. uWSGI
# imports this file in the master process and then forks the worker, and threads
# do not survive a fork, so a wrapper built at import time would hand every
# request to a loop that no longer runs and hang. Build it on the first request
# instead, in whichever process that is, and again if the process id changes.
_lock = threading.Lock()
_wrapper = None
_wrapper_pid = None


def _after_fork_in_child():
    global _lock
    _lock = threading.Lock()          # the master could have been holding it at the fork


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork_in_child)


def _asgi_to_wsgi():
    global _wrapper, _wrapper_pid
    pid = os.getpid()
    if _wrapper is None or _wrapper_pid != pid:
        with _lock:
            if _wrapper is None or _wrapper_pid != pid:
                _wrapper = ASGIMiddleware(app)
                _wrapper_pid = pid
    return _wrapper


# --- chunked request bodies -------------------------------------------------
#
# Not every WSGI server decodes "Transfer-Encoding: chunked" before the app sees
# it. wsgiref, and uWSGI without its own de-chunking, hand the raw chunk framing
# to wsgi.input and leave CONTENT_LENGTH unset; a2wsgi then reads a missing
# length as zero, never touches wsgi.input, and the app answers 422 to a request
# that did carry a body -- and the body-size limit never sees the bytes at all.
#
# So decode the framing here, enforcing the same limit while reading, and hand
# a2wsgi an ordinary length-delimited body.

_MAX_CHUNK_LINE = 1024        # a chunk-size line, even with extensions, is tiny
_MAX_TRAILERS = 8192          # trailer fields are dropped; bound what we will read


def _read_exactly(stream, size):
    """Read exactly `size` bytes, or None if the stream ends first."""
    parts = []
    remaining = size
    while remaining > 0:
        part = stream.read(remaining)
        if not part:
            return None
        parts.append(part)
        remaining -= len(part)
    return b"".join(parts)


def decode_chunked_body(stream, limit):
    """Decode a chunked request body, refusing it once it passes `limit`.

    Returns (body, None) on success, or (None, (status, detail)) when the
    request has to be refused. Reading stops the moment the limit is crossed,
    so an oversized request is never buffered past the cap.
    """
    chunks = []
    total = 0
    while True:
        line = stream.readline(_MAX_CHUNK_LINE)
        if not line:
            return None, ("400 Bad Request", "Chunked request body ended before its final chunk")
        if not line.endswith(b"\n"):
            return None, ("400 Bad Request", "Chunk size line is too long or has no newline")
        size_field = line.split(b";", 1)[0].strip()
        try:
            size = int(size_field, 16)
        except ValueError:
            return None, ("400 Bad Request", "Chunked request body has a malformed chunk size")
        if size == 0:
            trailer_bytes = 0
            while True:
                trailer = stream.readline(_MAX_CHUNK_LINE)
                if not trailer:
                    return None, ("400 Bad Request", "Chunked request body ended inside its trailer section")
                if not trailer.endswith(b"\n"):
                    return None, ("400 Bad Request", "Chunk trailer line is too long or has no newline")
                if trailer in (b"\r\n", b"\n"):
                    return b"".join(chunks), None
                trailer_bytes += len(trailer)
                if trailer_bytes > _MAX_TRAILERS:
                    return None, ("400 Bad Request", "Chunked request trailer section is too large")
        if total + size > limit:
            return None, ("413 Request Entity Too Large",
                          f"Request body is too large (limit {limit} bytes)")
        data = _read_exactly(stream, size)
        if data is None:
            return None, ("400 Bad Request", "Chunked request body ended inside a chunk")
        chunks.append(data)
        total += size
        if _read_exactly(stream, 2) != b"\r\n":
            return None, ("400 Bad Request", "Chunk data is not followed by CRLF")


def _is_chunked(environ):
    tokens = environ.get("HTTP_TRANSFER_ENCODING", "")
    return "chunked" in [token.strip().lower() for token in tokens.split(",")]


def _refuse(start_response, status, detail):
    body = json.dumps({"detail": detail}).encode()
    start_response(status, [("Content-Type", "application/json"),
                            ("Content-Length", str(len(body)))])
    return [body]


def application(environ, start_response):
    # WSGI servers (uWSGI, wsgiref) set CONTENT_LENGTH="" on requests with no
    # body. a2wsgi turns that into an empty content-length header, which the
    # body-size middleware rightly treats as malformed and answers 413 -- to every
    # GET. Dropping the empty value restores "no declared length".
    if environ.get("CONTENT_LENGTH", None) == "":
        del environ["CONTENT_LENGTH"]

    if _is_chunked(environ):
        if environ.get("CONTENT_LENGTH") is not None:
            return _refuse(start_response, "400 Bad Request",
                           "Request has both Content-Length and Transfer-Encoding: chunked")
        body, refusal = decode_chunked_body(environ["wsgi.input"], config.max_body_bytes())
        if refusal is not None:
            return _refuse(start_response, refusal[0], refusal[1])
        environ["wsgi.input"] = io.BytesIO(body)
        environ["CONTENT_LENGTH"] = str(len(body))
        del environ["HTTP_TRANSFER_ENCODING"]

    return _asgi_to_wsgi()(environ, start_response)
