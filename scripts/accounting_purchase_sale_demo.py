"""Playful Planet Toys: explicit purchase/sale accounting on a disposable PostgreSQL cluster.

Usage (project venv, from repo root):

    .\\.venv\\Scripts\\python.exe scripts\\accounting_purchase_sale_demo.py

Never loads .env, never touches configured production/Supabase/Windows PostgreSQL
services. Starts a temporary pgserver cluster under the system temp directory and
stops it on exit.
"""
from __future__ import annotations

import atexit
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = ROOT / "operations_nerd"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(APP_ROOT))

from tests_integration import accounting_purchase_sale_flow as scenario


def _temp_root() -> Path:
    for candidate in (Path("/tmp"), Path(tempfile.gettempdir())):
        if candidate.is_dir():
            return candidate
    return Path(tempfile.gettempdir())


def _print_summary(report: dict) -> None:
    pl = report["income_statement"]
    bs = report["balance_sheet"]
    print("\n=== Period summaries ===")
    print(f"P&L  revenue {pl['income_minor']}  expenses {pl['expense_minor']}  profit {pl['profit_minor']}")
    print(
        f"Balance sheet  assets {bs['assets_minor']}  liabilities {bs['liabilities_minor']}  "
        f"equity+profit {bs['equity_and_current_profit_minor']}"
    )
    from modules.accounting import basics as pg_basics
    import psycopg
    from psycopg.rows import dict_row

    business_url = report["_business_url"]
    with psycopg.connect(business_url, autocommit=True, row_factory=dict_row) as conn:
        conn.execute("SET search_path TO accounting, core, public")
        cflow = pg_basics.cash_flow_statement(conn, scenario.OPEN_DATE.isoformat(), scenario.PERIOD_END.isoformat())
    print(
        f"Cash flow ({cflow['start_date']}..{cflow['end_date']})  "
        f"in {cflow['cash_in_minor']}  out {cflow['cash_out_minor']}  "
        f"net {cflow['net_cash_minor']}  ending cash {cflow['ending_cash_minor']}"
    )


def run_demo() -> int:
    import pgserver
    import psycopg
    from psycopg import sql
    from urllib.parse import urlsplit, urlunsplit

    directory = tempfile.mkdtemp(prefix="opsnerd-acct-demo-", dir=_temp_root())
    server = pgserver.get_server(Path(directory) / "postgres", cleanup_mode="stop")

    def cleanup():
        server._cleanup()

    atexit.register(cleanup)
    admin_url = server.get_uri()
    names = ["operations_demo_" + uuid4().hex[:16]]
    parts = urlsplit(admin_url)
    test_url = urlunsplit((parts.scheme, parts.netloc, "/" + names[0], parts.query, ""))
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(names[0])))
    environment = dict(os.environ)
    for key in ("OPERATIONS_DATABASE_URL", "OPERATIONS_ADMIN_DATABASE_URL", "OPERATIONS_PG_BIN", "DATABASE_PATH", "APP_ENV"):
        environment.pop(key, None)
    environment.update(
        {
            "PYTHONPATH": str(APP_ROOT),
            "LLM_PROVIDER": "stub",
            "OPERATIONS_BACKUP_DIR": str(Path(directory) / "backups"),
            "OPERATIONS_UMBRELLA_ENABLED": "0",
            "OPERATIONS_TEST_DATABASE_URL": admin_url,
            "OPERATIONS_INTEGRATION_TEST_URL": admin_url,
            "SIGNUP_INVITE_CODE": "test",
            "RATE_LIMIT_ENABLED": "0",
            "SESSION_SECRET": "local-accounting-demo-secret-000000000000",
        }
    )
    os.environ.update(environment)
    from tests_integration.local_postgres import LocalDatabaseFixture
    from unittest.mock import patch

    fixture = LocalDatabaseFixture(admin_url)
    with patch.dict(os.environ, {"OPERATIONS_DATABASE_URL": fixture.url, "OPERATIONS_ADMIN_DATABASE_URL": admin_url, "OPERATIONS_UMBRELLA_ENABLED": "1", "APP_ENV": "production"}, clear=False):
        old_cwd = os.getcwd()
        os.chdir(APP_ROOT)
        try:
            from db import db as d
            from umbrella.businesses import initialize_registry
            from fastapi.testclient import TestClient
            from main import app

            d.init_db()
            initialize_registry()
            client = TestClient(app, base_url="https://testserver")
            email = uuid4().hex + "@example.com"
            password = "demo password"
            client.post("/api/auth/signup", json={"email": email, "password": password, "invite_code": "test"})
            client.post("/api/auth/login", json={"email": email, "password": password})
            toy = client.post("/api/businesses", json={"name": "Playful Planet Toys", "template": "toy_store"}).json()
            bid = toy["id"]
            base = f"/api/businesses/{bid}"
            entities = {e["label"]: e for e in toy["spec"]["entities"]}
            fields = {label: {f["label"]: f["key"] for f in entity["fields"]} for label, entity in entities.items()}
            links = {(link["from"], link["label"]): link["key"] for link in toy["spec"]["links"]}

            def record(label, value_fields, link_targets=None):
                entity = entities[label]
                values = {fields[label][name]: value for name, value in value_fields.items()}
                for name, target in (link_targets or {}).items():
                    values[links[(entity["key"], name)]] = target
                return client.post(f"{base}/records/{entity['key']}", json={"values": values}).json()

            supplier = record("Supplier", {"Name": "Toy Supplier", "Email": "supplier@example.com"})
            customer = record("Customer", {"Name": "Toy Customer", "Shipping address": "10 Customer Lane"})
            bindings = {
                "customer": {
                    "entity": entities["Customer"]["key"],
                    "fields": {"name": fields["Customer"]["Name"], "address": fields["Customer"]["Shipping address"]},
                    "links": {},
                },
                "supplier": {
                    "entity": entities["Supplier"]["key"],
                    "fields": {"name": fields["Supplier"]["Name"]},
                    "links": {},
                },
            }
            proposed = client.post(base + "/nerds/accounting/proposals", json={"base_version": toy["current_version"], "bindings": bindings}).json()
            client.post(base + f"/nerds/accounting/proposals/{proposed['id']}/approve", json={})
            acct_base = base + "/accounting"
            workspace = client.get(acct_base + "/workspace").json()
            accounts = {row["code"]: row["id"] for row in workspace["accounts"]}
            general = next(row["id"] for row in workspace["funds"] if row["is_default"])
            owner = client.get("/api/auth/me").json()
            import psycopg
            from psycopg.rows import dict_row

            with psycopg.connect(fixture.business_url(bid), autocommit=True, row_factory=dict_row) as conn:
                conn.execute("INSERT INTO accounting.admin_accounts(account_id) VALUES(%s) ON CONFLICT DO NOTHING", (owner["id"],))

            def accounting(operation, values, key=None):
                response = client.post(
                    acct_base + "/commands/" + operation, json={**values, "idempotency_key": key or uuid4().hex}
                )
                if response.status_code != 200:
                    raise RuntimeError(f"{operation} failed: {response.status_code} {response.text[:500]}")
                return response.json()

            def finance():
                return client.get(acct_base + "/workspace").json()

            def map_cash():
                accounting("map_cash_account", {"account_id": accounts["1000"], "fund_id": general}, "map-cash")

            steps = scenario.run_accounting_scenario(
                accounting, finance, accounts=accounts, supplier_id=supplier["id"], customer_id=customer["id"], map_cash=map_cash
            )
            final = finance()
            final["_business_url"] = fixture.business_url(bid)
            print("Playful Planet Toys — explicit accounting (USD minor units, fixed May 2026 dates)")
            for step in steps:
                print(scenario.format_step_table(step))
            _print_summary(final)
            fixture.close()
            return 0
        finally:
            os.chdir(old_cwd)
            cleanup()
            atexit.unregister(cleanup)


def main() -> int:
    try:
        return run_demo()
    except Exception as exc:
        print(f"Demo failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())