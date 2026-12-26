"""HTTP auth: 401/403 on admin routes, spoofed actor field refused."""

import os
import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import api  # noqa: E402

TMP = tempfile.TemporaryDirectory(prefix="acct_auth_api_", ignore_cleanup_errors=True)


def _client(name: str) -> TestClient:
    os.environ["ACCOUNTING_DATABASE_PATH"] = os.path.join(TMP.name, name + ".db")
    os.environ["ACCOUNTING_ALLOW_ADMIN_SETUP"] = "1"
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def test_map_cash_unauthenticated_returns_401():
    c = _client("unauth_map")
    r = c.post("/accounting/cash-accounts/map",
               json={"account_id": 1, "fund_id": 1},
               headers={"Idempotency-Key": "map1"})
    assert r.status_code == 401


def test_suspend_rejects_spoofed_actor_body_field():
    c = _client("spoof_actor")
    c.post("/accounting/auth/register", json={"username": "admin1", "password": "secret-password"},
           headers={"Idempotency-Key": "reg"})
    login = c.post("/accounting/auth/login", json={"username": "admin1", "password": "secret-password"})
    assert login.status_code == 200
    r = c.post("/accounting/constraints/suspend",
               json={"rule_name": "non_negative_cash", "reason": "override", "actor": "fake"},
               headers={"Idempotency-Key": "sus"})
    assert r.status_code == 422


def test_patch_auto_approve_non_admin_session_forbidden():
    c = _client("nonadmin_pol")
    api.accounting.init_db(api.accounting.connect(os.environ["ACCOUNTING_DATABASE_PATH"]))
    r = c.patch("/accounting/auto-approve-policy",
                json={"bill_payment_threshold_cents": 100, "invoice_payment_threshold_cents": 100},
                headers={"Idempotency-Key": "pol"})
    assert r.status_code == 401


def test_map_cash_admin_session_succeeds():
    c = _client("admin_map")
    acc = c.post("/accounting/accounts",
                 json={"code": "1000", "name": "Bank", "account_type": "asset"},
                 headers={"Idempotency-Key": "acct"})
    assert acc.status_code == 201
    c.post("/accounting/auth/register", json={"username": "adm", "password": "secret-password"},
           headers={"Idempotency-Key": "reg"})
    c.post("/accounting/auth/login", json={"username": "adm", "password": "secret-password"})
    ok = c.post("/accounting/cash-accounts/map",
                json={"account_id": 1, "fund_id": 1, "is_cash": True},
                headers={"Idempotency-Key": "map"})
    assert ok.status_code == 200