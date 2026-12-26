"""Installer-selected accounting administrators (host owner account ids, never request bodies)."""
import os

from .errors import Forbidden


def bootstrap_admin_accounts(conn) -> list[int]:
    raw = os.environ.get("ACCOUNTING_ADMIN_ACCOUNT_IDS", "").strip()
    if not raw:
        return []
    created = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        account_id = int(part)
        row = conn.execute("""INSERT INTO accounting.admin_accounts(account_id) VALUES(%s)
            ON CONFLICT (account_id) DO NOTHING RETURNING account_id""", (account_id,)).fetchone()
        if row:
            created.append(account_id)
    return created


def admin_account_ids(conn) -> set[int]:
    if conn.execute("SELECT to_regclass('accounting.admin_accounts')").fetchone()["to_regclass"] is None:
        return set()
    return {row["account_id"] for row in conn.execute("SELECT account_id FROM accounting.admin_accounts").fetchall()}


def require_admin(conn, account_id: int) -> None:
    if account_id not in admin_account_ids(conn):
        raise Forbidden("Accounting administrator required; configure ACCOUNTING_ADMIN_ACCOUNT_IDS")