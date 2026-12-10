"""/api/v1/admin/knowledge (spec 39)."""
import datetime as dt
from typing import Literal

from pydantic import Field, HttpUrl, field_validator

from schemas.base import ApiModel

Category = Literal["policy", "academic", "catalog", "advising"]
Audience = Literal["all", "students", "advisors"]
StatusLabel = Literal["Live", "Draft", "Scheduled", "Processing", "Failed", "Archived", "Expired"]
Processing = Literal["uploaded", "processing", "ready", "failed"]
Approval = Literal["draft", "approved", "archived"]


def _blank_to_none(value):
    return None if isinstance(value, str) and not value.strip() else value


class KnowledgeMetaIn(ApiModel):
    """The X-Knowledge-Meta header of an upload."""
    title: str | None = Field(None, max_length=200)
    category: Category
    audience: Audience = "all"
    owner: str | None = Field(None, max_length=120)
    source_url: HttpUrl | None = None
    effective_from: dt.date | None = None
    effective_to: dt.date | None = None
    approve: bool = False

    _blanks = field_validator("title", "owner", "source_url", "effective_from", "effective_to", mode="before")(
        _blank_to_none)

    @field_validator("source_url")
    @classmethod
    def _url_length(cls, value):
        if value is not None and len(str(value)) > 500:
            raise ValueError("The link is too long (500 characters at most).")
        return value


class VersionMetaIn(ApiModel):
    approve: bool = False


class KnowledgePatchIn(ApiModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    category: Category | None = None
    audience: Audience | None = None
    owner: str | None = Field(None, max_length=120)
    source_url: HttpUrl | None = None
    effective_from: dt.date | None = None
    effective_to: dt.date | None = None

    _blanks = field_validator("owner", "source_url", "effective_to", mode="before")(_blank_to_none)


class SummaryOut(ApiModel):
    live: int
    drafts: int
    passages: int
    last_updated: str | None


class DocumentRowOut(ApiModel):
    id: int
    title: str
    category: Category
    audience: Audience
    owner: str | None
    status: StatusLabel
    processing_status: Processing
    approval_status: Approval
    version: int | None
    passages: int
    source_name: str | None
    content_type: str | None
    effective_from: dt.date
    effective_to: dt.date | None
    system: bool
    updated_at: str
    error: str | None


class VersionOut(ApiModel):
    id: int
    version: int
    source_name: str
    content_type: str | None
    uploaded_by: str | None
    created_at: str
    status: Processing
    passages: int
    current: bool
    error: str | None


class PassageOut(ApiModel):
    id: int
    index: int
    heading: str | None
    page_number: int | None
    preview: str


class DocumentDetailOut(DocumentRowOut):
    source_url: str | None
    uploaded_by: str | None
    approved_by: str | None
    approved_at: str | None
    size_bytes: int | None
    page_count: int | None
    versions: list[VersionOut]
    passages_preview: list[PassageOut]


class KnowledgeListOut(ApiModel):
    summary: SummaryOut
    documents: list[DocumentRowOut]


class PassagesOut(ApiModel):
    passages: list[PassageOut]
    total: int


class HitOut(ApiModel):
    chunk_id: int
    document_id: int
    title: str
    category: Category
    audience: Audience
    heading: str | None
    page_number: int | None
    source_url: str | None
    version: int
    snippet: str
    content: str
    score: float
    status: Approval


class SearchOut(ApiModel):
    hits: list[HitOut]


class SyncOut(ApiModel):
    documents: list[DocumentRowOut]
    changed: int


class PassageDetailOut(ApiModel):
    chunk_id: int
    document_id: int
    title: str
    category: Category
    audience: Audience
    heading: str | None
    page_number: int | None
    content: str
    source_url: str | None
    current_version: int
    effective_from: str
    updated_at: str
