"""/admin/integrations, /admin/imports, /admin/api-keys and /admin/reports/* (spec 35)."""
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from core.config import settings
from core.deps import ReportCaller, reports_access, require_role
from core.errors import bad_request
from database import get_db
from models import User
from schemas.integrations import (ApiKeyCreated, ApiKeyIn, ApiKeysOut, ImportOut, IntegrationOut, IntegrationsOut,
                                  OAuthUrlOut, SubmissionImportOut, SourceImportOut, ScheduleImportOut, SkippedOut, SmtpIn, SyncConnectIn, SyncRunsOut, SyncStartedOut)
from services import admin_overview, api_keys, excel_imports, imports, integrations, submission_imports, source_imports, schedule_imports
from services.sis import sync as sis_sync
from services.audit import request_ip

router = APIRouter(prefix="/api/v1/admin", tags=["Admin · Integrations"])

admin_only = require_role("admin")


@router.get("/integrations", response_model=IntegrationsOut)
def list_integrations(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return integrations.list_all(db)


@router.post("/integrations/{integration_id}/connect", response_model=IntegrationOut | OAuthUrlOut)
def connect(integration_id: str, request: Request, body: dict | None = Body(None), user: User = Depends(admin_only),
            db: Session = Depends(get_db)):
    """SMTP takes the server settings and sends a test email first; SIS / LMS take the provider settings and test
    them first (spec 41); a calendar returns the provider's sign-in URL."""
    schema = SyncConnectIn if integration_id in integrations.SYNCED else SmtpIn
    try:
        parsed = schema.model_validate(body) if body else None
    except ValidationError as err:
        raise RequestValidationError(err.errors()) from None
    payload = parsed.model_dump(by_alias=True, exclude_none=True) if parsed else None
    return integrations.connect(db, user, integration_id, payload, str(request.base_url), ip=request_ip(request))


@router.get("/integrations/{integration_id}/callback", include_in_schema=False)
def oauth_callback(integration_id: str, request: Request, code: str | None = None, state: str | None = None,
                   user: User = Depends(admin_only), db: Session = Depends(get_db)):
    integrations.oauth_callback(db, user, integration_id, code, state, str(request.base_url), ip=request_ip(request))
    return RedirectResponse(f"{settings.FRONTEND_ORIGIN}/admin/integrations?id={integration_id}", status_code=303)


@router.post("/integrations/{integration_id}/disconnect", response_model=IntegrationOut)
def disconnect(integration_id: str, request: Request, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return integrations.disconnect(db, user, integration_id, ip=request_ip(request))


@router.post("/integrations/{integration_id}/sync", response_model=IntegrationOut | SyncStartedOut)
def sync(integration_id: str, request: Request, response: Response, background: BackgroundTasks,
         user: User = Depends(admin_only), db: Session = Depends(get_db)):
    """SIS / LMS answer 202 {"runId"} and sync in the background (spec 41); the others sync before answering."""
    result = integrations.sync(db, user, integration_id, ip=request_ip(request))
    if "runId" in result:
        response.status_code = status.HTTP_202_ACCEPTED
        background.add_task(sis_sync.run, result["runId"])
    return result


@router.get("/integrations/{integration_id}/runs", response_model=SyncRunsOut)
def sync_runs(integration_id: str, limit: int = Query(10, ge=1, le=20), user: User = Depends(admin_only),
              db: Session = Depends(get_db)):
    return {"runs": sis_sync.runs(db, integration_id, limit)}


@router.get("/integrations/runs/{run_id}/skipped", response_model=SkippedOut)
def sync_skipped(run_id: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return {"skipped": sis_sync.skipped(db, run_id)}


def _import_file(body, format, sheet):
    if len(body) > imports.MAX_IMPORT_BYTES:
        raise bad_request("The file is larger than 1 MB.")
    source_rows = None
    if format == "xlsx":
        text, source_rows = excel_imports.to_csv(body, sheet)
    else:
        if sheet is not None:
            raise bad_request("Worksheet selection applies only to Excel files.")
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise bad_request("Save the file as a UTF-8 CSV.") from None
    return text, source_rows


@router.post("/imports/submissions", response_model=SubmissionImportOut)
def import_submissions(request: Request, body: bytes = Body(..., media_type="application/octet-stream"),
                       format: Literal["csv", "xlsx"] = Query("csv"),
                       sheet: str | None = Query(None, min_length=1, max_length=31),
                       user: User = Depends(admin_only), db: Session = Depends(get_db)):
    text, source_rows = _import_file(body, format, sheet)
    return submission_imports.run(db, user, text, source_rows, ip=request_ip(request))


@router.post("/imports/schedules", response_model=ScheduleImportOut)
def import_schedules(request: Request, body: bytes = Body(..., media_type="application/octet-stream"),
                     format: Literal["csv", "xlsx"] = Query("csv"),
                     sheet: str | None = Query(None, min_length=1, max_length=31),
                     user: User = Depends(admin_only), db: Session = Depends(get_db)):
    text, source_rows = _import_file(body, format, sheet)
    return schedule_imports.run(db, user, text, source_rows, ip=request_ip(request))


@router.post("/imports/{source_kind}", response_model=SourceImportOut)
def import_source(source_kind: Literal["activity", "coverage"], request: Request,
                  body: bytes = Body(..., media_type="application/octet-stream"),
                  format: Literal["csv", "xlsx"] = Query("csv"),
                  sheet: str | None = Query(None, min_length=1, max_length=31),
                  confirmed: bool = Query(False), user: User = Depends(admin_only), db: Session = Depends(get_db)):
    text, source_rows = _import_file(body, format, sheet)
    return source_imports.run(db, user, source_kind, text, source_rows, ip=request_ip(request), confirmed=confirmed)


@router.post("/imports", response_model=ImportOut)
def run_import(request: Request, type: Literal["courses", "enrollments", "grades", "attendance"] = Query(...),
               body: bytes = Body(..., media_type="application/octet-stream"),
               format: Literal["csv", "xlsx"] = Query("csv"),
               sheet: str | None = Query(None, min_length=1, max_length=31), x_filename: str | None = Header(None, max_length=200),
               user: User = Depends(admin_only), db: Session = Depends(get_db)):
    text, source_rows = _import_file(body, format, sheet)
    return imports.run(db, user, type, text, x_filename, ip=request_ip(request), source_rows=source_rows)


@router.get("/api-keys", response_model=ApiKeysOut)
def list_keys(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return api_keys.list_keys(db)


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
def create_key(body: ApiKeyIn, request: Request, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return api_keys.create(db, user, body.name, body.scope, ip=request_ip(request))


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_key(key_id: int, request: Request, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    api_keys.revoke(db, user, key_id, ip=request_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/reports/overview.csv")
def overview_report(request: Request, caller: ReportCaller = Depends(reports_access), db: Session = Depends(get_db)):
    """The platform overview CSV for reporting tools (`Authorization: Bearer acm_…`) or a signed-in admin."""
    body = admin_overview.export_csv(db, caller.user, ip=request_ip(request), key_name=caller.key.name if caller.key else None)
    return Response(body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{admin_overview.csv_filename()}"'})
