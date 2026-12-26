"""Minimal admin login for the standalone accounting module (stdlib password hashing only)."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

SESSION_COOKIE = "acct_session"
SESSION_DAYS = 7
MIN_PASSWORD_LENGTH = 8
PBKDF2_ITERATIONS = 390_000


class AuthError(Exception):
    pass


class AdminRequired(AuthError):
    """The actor is not a configured accounting administrator."""


class AuthRequired(AuthError):
    """A valid admin session is required."""


def auth_enabled(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'acct_admin_users'"
                        ).fetchone() is not None


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _token_key() -> bytes:
    secret = os.environ.get("ACCOUNTING_SESSION_SECRET") or os.environ.get("SESSION_SECRET")
    if secret:
        return secret.encode("utf-8")
    return b"accounting-dev-insecure-session-key-not-for-production"


def _token_hash(token: str) -> str:
    return hmac.new(_token_key(), token.encode("utf-8"), hashlib.sha256).hexdigest()


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("pbkdf2_sha256$"):
        hashlib.pbkdf2_hmac("sha256", password.encode(), b"x", 1)
        return False
    try:
        _, iters, salt_hex, digest_hex = stored.split("$", 3)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        got = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iters))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expected)


def admin_usernames(conn: sqlite3.Connection) -> list[str]:
    if not auth_enabled(conn):
        return []
    return [r["username"] for r in conn.execute("SELECT username FROM acct_admin_users ORDER BY username")]


def is_admin_actor(conn: sqlite3.Connection, actor: str) -> bool:
    if not actor or not auth_enabled(conn):
        return False
    return conn.execute("SELECT 1 FROM acct_admin_users WHERE username = ?", (actor,)).fetchone() is not None


def require_admin_actor(conn: sqlite3.Connection, actor: str) -> None:
    if not is_admin_actor(conn, actor):
        raise AdminRequired("accounting administrator login required; configure admins at install time")


def register_admin_user(conn: sqlite3.Connection, username: str, password: str) -> dict:
    username = username.strip()
    if not username:
        raise ValueError("username is required")
    if not auth_enabled(conn):
        raise AuthError("admin auth is not enabled on this database (run migrations)")
    if conn.execute("SELECT 1 FROM acct_admin_users WHERE username = ?", (username,)).fetchone():
        raise ValueError(f"admin {username!r} already exists")
    allowed = _installer_admin_list()
    existing = admin_usernames(conn)
    if allowed and username.lower() not in allowed:
        raise AdminRequired(f"username {username!r} is not in the installer's admin list")
    if not existing and not allowed and os.environ.get("ACCOUNTING_ALLOW_ADMIN_SETUP") != "1":
        raise AdminRequired("no accounting admins configured; set ACCOUNTING_ALLOW_ADMIN_SETUP=1 "
                            "or ACCOUNTING_ADMIN_USERS for first admin")
    pw_hash = hash_password(password)
    conn.execute("INSERT INTO acct_admin_users (username, password_hash) VALUES (?, ?)", (username, pw_hash))
    return {"username": username, "registered": True}


def _installer_admin_list() -> set[str]:
    raw = os.environ.get("ACCOUNTING_ADMIN_USERS", "").strip()
    if not raw:
        return set()
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def bootstrap_admins_from_env(conn: sqlite3.Connection) -> list[str]:
    """One-time bootstrap when the admin table is empty (installer passwords in env, never committed)."""
    if not auth_enabled(conn) or admin_usernames(conn):
        return []
    bootstrap = os.environ.get("ACCOUNTING_ADMIN_BOOTSTRAP", "").strip()
    if not bootstrap:
        return []
    created = []
    for chunk in bootstrap.split(","):
        chunk = chunk.strip()
        if ":" not in chunk:
            continue
        user, password = chunk.split(":", 1)
        user = user.strip()
        if not user:
            continue
        if conn.execute("SELECT 1 FROM acct_admin_users WHERE username = ?", (user,)).fetchone():
            continue
        conn.execute("INSERT INTO acct_admin_users (username, password_hash) VALUES (?, ?)",
                     (user, hash_password(password)))
        created.append(user)
    return created


def login(conn: sqlite3.Connection, username: str, password: str) -> str:
    username = username.strip()
    if not username:
        raise AuthError("username is required")
    if not auth_enabled(conn):
        raise AuthError("admin auth is not enabled on this database")
    row = conn.execute("SELECT username, password_hash FROM acct_admin_users WHERE username = ?", (username,)).fetchone()
    if row is None or not verify_password(password, row["password_hash"]):
        raise AuthError("invalid username or password")
    prune_expired_sessions(conn)
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    conn.execute("INSERT INTO acct_sessions (token_hash, username, expires_at) VALUES (?, ?, ?)",
                 (_token_hash(token), username, expires))
    return token


def logout(conn: sqlite3.Connection, token: str) -> None:
    if not token:
        return
    conn.execute("DELETE FROM acct_sessions WHERE token_hash = ?", (_token_hash(token),))


def prune_expired_sessions(conn: sqlite3.Connection) -> int:
    if not auth_enabled(conn):
        return 0
    now = _now()
    cur = conn.execute("DELETE FROM acct_sessions WHERE expires_at <= ?", (now,))
    return cur.rowcount


def session_username(conn: sqlite3.Connection, token: str | None) -> str | None:
    if not token or not auth_enabled(conn):
        return None
    prune_expired_sessions(conn)
    row = conn.execute("""SELECT s.username FROM acct_sessions s
                          JOIN acct_admin_users u ON u.username = s.username
                          WHERE s.token_hash = ? AND s.expires_at > ?""",
                       (_token_hash(token), _now())).fetchone()
    return row["username"] if row else None