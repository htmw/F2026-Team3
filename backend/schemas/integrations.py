"""/admin/integrations, /admin/imports and /admin/api-keys (spec 35)."""
from typing import Annotated, Literal

from datetime import datetime

from pydantic import ConfigDict, EmailStr, Field, StringConstraints, model_validator

from schemas.base import ApiModel


class LogRow(ApiModel):
    a: str
    b: str


class SmtpConfigOut(ApiModel):
    host: str | None
    port: int | None
    username: str | None
    from_: str | None = Field(alias="from")
    tls: bool | None


class SyncConfigOut(ApiModel):
    provider: str | None
    provider_label: str | None
    base_url: str | None
    schedule: str | None
    token_set: bool  # secrets are never returned


class IntegrationOut(ApiModel):
    id: Literal["csv", "mail", "gcal", "outlook", "sis", "lms"]
    name: str
    desc: str
    status: Literal["Connected", "Off", "Error", "Degraded"]
    sync: str
    log: list[LogRow]
    connected: bool
    config: SmtpConfigOut | None  # mail only; the password is never returned
    sync_config: SyncConfigOut | None = None  # sis / lms (spec 41)
    running: bool = False  # sis / lms: a sync is in progress
    last_run_id: int | None = None  # sis / lms: the newest run (Unmatched records)
    skipped_count: int = 0  # records the newest run skipped


class IntegrationsOut(ApiModel):
    integrations: list[IntegrationOut]


class OAuthUrlOut(ApiModel):
    url: str


class SmtpIn(ApiModel):
    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    port: int = Field(587, ge=1, le=65535)
    username: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    password: Annotated[str, StringConstraints(max_length=200)] = ""
    from_: EmailStr = Field(alias="from")
    tls: bool = True


class SkippedRow(ApiModel):
    line: int
    reason: str


class ImportOut(ApiModel):
    job_id: int
    created: int
    updated: int
    skipped: list[SkippedRow]
    message: str


class ApiKeyOut(ApiModel):
    id: int
    name: str
    mask: str
    scope: str
    created_at: str
    last_used_at: str | None


class ApiKeysOut(ApiModel):
    keys: list[ApiKeyOut]


class ApiKeyIn(ApiModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    scope: Literal["reports:read"] = "reports:read"


class ApiKeyCreated(ApiModel):
    id: int
    name: str
    key: str  # shown once
    mask: str


# --- SIS / LMS sync (spec 41 Phase B) ---------------------------------------------------------------------------

Url = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^https?://[^\s]+$")]
Secret = Annotated[str, StringConstraints(max_length=500)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]


class SyncConnectIn(ApiModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["demo", "canvas", "oneroster"]
    base_url: Url | None = None
    token: Secret | None = None  # Canvas; blank keeps the saved one
    account_id: Short | None = None  # Canvas, default 1
    token_url: Url | None = None  # OneRoster
    client_id: Short | None = None
    client_secret: Secret | None = None  # blank keeps the saved one
    final_category: Short | None = None  # OneRoster line-item category for final grades
    schedule: Literal["hourly", "daily", "manual"] = "manual"

    @model_validator(mode="after")
    def _required(self):
        if self.provider == "canvas" and not self.base_url:
            raise ValueError("Enter the Canvas address, like https://school.instructure.com.")
        if self.provider == "oneroster" and not (self.base_url and self.token_url and self.client_id):
            raise ValueError("Enter the OneRoster address, token URL and client ID.")
        return self


class SyncStartedOut(ApiModel):
    run_id: int


class SyncRunOut(ApiModel):
    id: int
    status: Literal["running", "succeeded", "partial", "failed"]
    trigger: str
    counts: dict
    skipped_count: int
    started_at: datetime
    finished_at: datetime | None
    error: str | None


class SyncRunsOut(ApiModel):
    runs: list[SyncRunOut]


class SkippedRecord(ApiModel):
    record: str
    reason: str


class SkippedOut(ApiModel):
    skipped: list[SkippedRecord]


class SubmissionImportOut(ApiModel):
    created: int
    unchanged: int
    skipped: list[SkippedRow]
    message: str


class SourceImportOut(ApiModel):
    created: int
    unchanged: int
    skipped: list[SkippedRow]
    message: str


class AssessmentImportIdentity(ApiModel):
    line: int
    assessment_id: int
    offering_id: int
    label: str
    version: int


class ScheduleImportOut(SourceImportOut):
    assessments: list[AssessmentImportIdentity]
