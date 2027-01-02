"""Session-authenticated module lifecycle and typed Logistics commands."""
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from typing import Literal

from agentic import auth
from umbrella import lifecycle, local_ai

router = APIRouter(prefix="/api/businesses/{business_id}")


@router.post("/retry-setup")
def retry_setup(business_id: int, request: Request):
    from umbrella import businesses
    account = auth.current_account(request)
    return businesses.retry_provision(account["id"], business_id)


class SetupProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: StrictInt = Field(ge=1)
    bindings: dict


class SubmitOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str = Field(min_length=1, max_length=256)
    record_id: StrictInt | None = None


class DisableCapability(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]


class ImportPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    csv_text: str = Field(min_length=1, max_length=1048576)


class ImportCommit(ImportPreview):
    base_version: StrictInt = Field(ge=1)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    idempotency_key: str = Field(min_length=1, max_length=200)


def _call(fn, *args, **kwargs):
    from modules.logistics import errors
    from agentic.records import RecordError
    try:
        return fn(*args, **kwargs)
    except HTTPException:
        raise
    except RecordError as error:
        raise HTTPException(error.status, error.detail) from None
    except errors.LogisticsError as error:
        status = 403 if isinstance(error, errors.AuthorizationError) else 404 if isinstance(error, errors.NotFound) \
            else 409 if isinstance(error, errors.Conflict) else 422
        raise HTTPException(status, str(error)) from None
    except ValueError as error:
        status = getattr(error, "status", 422)
        raise HTTPException(status if status in (400,403,404,409,422) else 422, str(error)) from None
    except Exception:
        raise HTTPException(503, "The operation could not complete. Check backend availability and retry with the same request key.") from None


@router.get("/nerds")
def list_nerds(business_id: int, request: Request):
    account = auth.current_account(request)
    result = lifecycle.describe(account["id"], business_id)
    if local_ai.available(request):
        result["local_ai"] = True
        enabled = {n['id'] for n in result['nerds'] if n['status'] == 'enabled'}
        if local_ai.combined_enabled() and {'logistics', 'accounting'} <= enabled:
            result["combined_ai"] = True
        if local_ai.hr_enabled():
            result["hr_ai"] = True
        if local_ai.accounting_enabled():
            result["accounting_ai"] = True
        if local_ai.crm_enabled():
            result["crm_ai"] = True
        if local_ai.inventory_enabled():
            result["inventory_ai"] = True
    return result


@router.post("/logistics/combined/local-ai")
async def combined_help(business_id: int, request: Request, response: Response, payload: local_ai.Question):
    response.headers["Cache-Control"] = "no-store"
    return await local_ai.answer(request, business_id, payload, combined=True)


@router.post("/hr/local-ai")
async def hr_help(business_id: int, request: Request, response: Response, payload: local_ai.Question):
    response.headers["Cache-Control"] = "no-store"
    return await local_ai.answer(request, business_id, payload, hr=True)


@router.post("/accounting/local-ai")
async def accounting_help(business_id: int, request: Request, response: Response, payload: local_ai.Question):
    response.headers["Cache-Control"] = "no-store"
    return await local_ai.answer(request, business_id, payload, accounting=True)


@router.post("/crm/local-ai")
async def crm_help(business_id: int, request: Request, response: Response, payload: local_ai.Question):
    response.headers["Cache-Control"] = "no-store"
    return await local_ai.answer(request, business_id, payload, crm=True)


@router.post("/logistics/local-ai")
async def local_analytics(business_id: int, request: Request, response: Response, payload: local_ai.Question):
    response.headers["Cache-Control"] = "no-store"
    return await local_ai.answer(request, business_id, payload)


@router.post("/logistics/inventory/local-ai")
async def inventory_analytics(business_id: int, request: Request, response: Response, payload: local_ai.Question):
    response.headers["Cache-Control"] = "no-store"
    return await local_ai.answer(request, business_id, payload, inventory=True)


@router.post("/nerds/{nerd_id}/proposals", status_code=201)
def propose(business_id: int, nerd_id: str, payload: SetupProposal, request: Request):
    account = auth.current_account(request)
    return _call(lifecycle.propose, account["id"], business_id, payload.base_version, payload.bindings, nerd_id=nerd_id)


@router.post("/nerds/{nerd_id}/proposals/{proposal_id}/approve")
def approve(business_id: int, nerd_id: str, proposal_id: str, request: Request):
    account = auth.current_account(request)
    return _call(lifecycle.approve, account["id"], business_id, proposal_id, nerd_id=nerd_id)


@router.post("/nerds/{nerd_id}/disable")
def disable(business_id: int, nerd_id: str, payload: DisableCapability, request: Request):
    account = auth.current_account(request)
    return _call(lifecycle.disable, account["id"], business_id, nerd_id=nerd_id)


@router.get("/logistics/workspace")
def workspace(business_id: int, request: Request):
    from umbrella import logistics_adapter
    account = auth.current_account(request)
    bindings = lifecycle.installed_bindings(account["id"], business_id)
    return _call(logistics_adapter.workspace, account["id"], business_id, bindings)


@router.post("/logistics/orders/{record_id}/submit")
def submit_order(business_id: int, record_id: int, payload: SubmitOrder, request: Request):
    from umbrella import logistics_adapter
    if payload.record_id is not None and payload.record_id != record_id:
        raise HTTPException(422, "Order identifiers do not match")
    account = auth.current_account(request)
    bindings = lifecycle.installed_bindings(account["id"], business_id)
    return _call(logistics_adapter.submit_order, account["id"], business_id, bindings, record_id, payload.idempotency_key)


@router.post("/logistics/commands/{operation}")
def command(business_id: int, operation: str, payload: dict, request: Request):
    from umbrella import logistics_adapter
    account = auth.current_account(request)
    bindings = lifecycle.installed_bindings(account["id"], business_id)
    if operation == "sync_records":
        key = payload.get("idempotency_key")
        if set(payload) != {"idempotency_key"} or not isinstance(key, str) or not key.strip() or len(key) > 256:
            raise HTTPException(422, "Record synchronization needs one non-empty request key")
        return _call(logistics_adapter.sync_records, account["id"], business_id, bindings, key)
    return _call(logistics_adapter.invoke, account["id"], business_id, bindings, operation, payload)


@router.get("/logistics/imports/{kind}/template")
def import_template(business_id: int, kind: str, request: Request):
    from umbrella import imports, shipment_imports
    account = auth.current_account(request)
    lifecycle.installed_bindings(account["id"], business_id)
    importer = shipment_imports if kind == "shipments" else imports
    contents = _call(importer.template_csv, kind)
    return Response(contents, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{kind}-template.csv"'})


@router.post("/logistics/imports/{kind}/preview")
def preview_import(business_id: int, kind: str, payload: ImportPreview, request: Request):
    from umbrella import imports, shipment_imports
    account = auth.current_account(request)
    bindings = lifecycle.installed_bindings(account["id"], business_id)
    importer = shipment_imports if kind == "shipments" else imports
    return _call(importer.preview_import, account["id"], business_id, bindings, kind, payload.csv_text)


@router.post("/logistics/imports/{kind}/commit")
def commit_import(business_id: int, kind: str, payload: ImportCommit, request: Request):
    from umbrella import imports, shipment_imports
    account = auth.current_account(request)
    bindings = lifecycle.installed_bindings(account["id"], business_id)
    importer = shipment_imports if kind == "shipments" else imports
    return _call(importer.commit_import, account["id"], business_id, bindings, kind, **payload.model_dump())


@router.get("/logistics/reports")
def reports(business_id: int, request: Request, as_of: str | None = None):
    from umbrella import reports as operational_reports
    account = auth.current_account(request)
    bindings = lifecycle.installed_bindings(account["id"], business_id)
    return _call(operational_reports.build_reports, account["id"], business_id, bindings, as_of)


@router.get("/{nerd_id}/workspace")
def module_workspace(business_id: int, nerd_id: str, request: Request):
    from umbrella import registry
    account = auth.current_account(request)
    bindings = _call(lifecycle.installed_bindings, account["id"], business_id, nerd_id=nerd_id)
    adapter = _call(registry.adapter, nerd_id)
    return _call(adapter.workspace, account["id"], business_id, bindings)


@router.get("/accounting/reports/cash-flow")
def accounting_cash_flow(business_id: int, request: Request, from_date: str, to_date: str):
    from umbrella import registry
    account = auth.current_account(request)
    bindings = _call(lifecycle.installed_bindings, account["id"], business_id, nerd_id="accounting")
    adapter = _call(registry.adapter, "accounting")
    return _call(adapter.report_cash_flow, account["id"], business_id, bindings, from_date, to_date)


@router.get("/accounting/reports/expenses")
def accounting_expenses(business_id: int, request: Request, from_date: str, to_date: str):
    from umbrella import registry
    account = auth.current_account(request)
    bindings = _call(lifecycle.installed_bindings, account["id"], business_id, nerd_id="accounting")
    adapter = _call(registry.adapter, "accounting")
    return _call(adapter.report_expenses, account["id"], business_id, bindings, from_date, to_date)


@router.get("/accounting/reports/tax-summary")
def accounting_tax_summary(business_id: int, request: Request, from_date: str, to_date: str):
    from umbrella import registry
    account = auth.current_account(request)
    bindings = _call(lifecycle.installed_bindings, account["id"], business_id, nerd_id="accounting")
    adapter = _call(registry.adapter, "accounting")
    return _call(adapter.report_tax_summary, account["id"], business_id, bindings, from_date, to_date)


@router.get("/accounting/reports/payment-reminders")
def accounting_payment_reminders(business_id: int, request: Request, as_of: str | None = None):
    from umbrella import registry
    account = auth.current_account(request)
    bindings = _call(lifecycle.installed_bindings, account["id"], business_id, nerd_id="accounting")
    adapter = _call(registry.adapter, "accounting")
    return _call(adapter.report_payment_reminders, account["id"], business_id, bindings, as_of=as_of)


@router.get("/accounting/reports/subledger/ar")
def accounting_subledger_ar(business_id: int, request: Request, as_of: str | None = None):
    from umbrella import registry
    account = auth.current_account(request)
    bindings = _call(lifecycle.installed_bindings, account["id"], business_id, nerd_id="accounting")
    adapter = _call(registry.adapter, "accounting")
    return _call(adapter.report_subledger_ar, account["id"], business_id, bindings, as_of=as_of)


@router.get("/accounting/reports/subledger/ap")
def accounting_subledger_ap(business_id: int, request: Request, as_of: str | None = None):
    from umbrella import registry
    account = auth.current_account(request)
    bindings = _call(lifecycle.installed_bindings, account["id"], business_id, nerd_id="accounting")
    adapter = _call(registry.adapter, "accounting")
    return _call(adapter.report_subledger_ap, account["id"], business_id, bindings, as_of=as_of)


@router.get("/accounting/reports/budgets/{budget_id}/vs-actual")
def accounting_budget_vs_actual(business_id: int, budget_id: int, request: Request):
    from umbrella import registry
    account = auth.current_account(request)
    bindings = _call(lifecycle.installed_bindings, account["id"], business_id, nerd_id="accounting")
    adapter = _call(registry.adapter, "accounting")
    return _call(adapter.report_budget_vs_actual, account["id"], business_id, bindings, budget_id)


@router.post("/{nerd_id}/commands/{operation}")
def module_command(business_id: int, nerd_id: str, operation: str, payload: dict, request: Request):
    from umbrella import registry
    account = auth.current_account(request)
    bindings = _call(lifecycle.installed_bindings, account["id"], business_id, nerd_id=nerd_id)
    adapter = _call(registry.adapter, nerd_id)
    if operation == "sync_records":
        key = payload.get("idempotency_key")
        if set(payload) != {"idempotency_key"} or not isinstance(key, str) or not key.strip() or len(key) > 200:
            raise HTTPException(422, "Synchronization needs a non-empty request key")
        return _call(adapter.sync_records, account["id"], business_id, bindings, key)
    return _call(adapter.invoke, account["id"], business_id, bindings, operation, payload)
