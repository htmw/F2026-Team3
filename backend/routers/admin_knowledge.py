"""/api/v1/admin/knowledge (spec 39): upload, versions, approval and search of the knowledge base. Admins only.
Uploads send the raw file as the body (like /admin/imports) with X-Filename and a URL-encoded JSON X-Knowledge-Meta."""
import json
from urllib.parse import quote, unquote

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from core.deps import require_role
from core.errors import ApiError, bad_request
from database import get_db
from models import KnowledgeVersion, User
from schemas.knowledge import (DocumentDetailOut, KnowledgeListOut, KnowledgeMetaIn, KnowledgePatchIn, PassagesOut,
                               SearchOut, SyncOut, VersionMetaIn)
from services import knowledge
from services.audit import request_ip

router = APIRouter(prefix="/api/v1/admin/knowledge", tags=["Admin · Knowledge base"])

admin_only = require_role("admin")
RawFile = Body(b"", media_type="application/octet-stream")  # empty body → our 400, not a 422


def _file(body: bytes, filename: str | None) -> str:
    if not filename or not unquote(filename).strip():
        raise bad_request("Send the file name in the X-Filename header.")
    if not body:
        raise bad_request("The uploaded document is empty.")
    if len(body) > knowledge.MAX_BYTES:
        raise ApiError(413, "FILE_TOO_LARGE", "The document is larger than 5 MB.")
    return unquote(filename).strip().replace("/", "_").replace("\\", "_")[:255]


def _meta(header: str | None, model):
    try:
        raw = json.loads(unquote(header)) if header else {}
    except ValueError:
        raise ApiError(400, "BAD_META", "X-Knowledge-Meta must be URL-encoded JSON.") from None
    if not isinstance(raw, dict):
        raise ApiError(400, "BAD_META", "X-Knowledge-Meta must be a JSON object.")
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        details = [{"field": ".".join(str(p) for p in error["loc"]) or "meta",
                    "message": error["msg"].removeprefix("Value error, ")} for error in exc.errors()]
        raise ApiError(422, "VALIDATION_ERROR", details[0]["message"], details) from None


def _detail(db: Session, document_id: int) -> dict:
    return knowledge.detail(db, knowledge.get(db, document_id))


@router.get("", response_model=KnowledgeListOut)
def list_documents(category: str | None = None, status: str | None = None, q: str | None = Query(None, max_length=200),
                   user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return knowledge.list_documents(db, category, status, q)


@router.post("", response_model=DocumentDetailOut, status_code=status.HTTP_201_CREATED)
def upload(request: Request, body: bytes = RawFile, x_filename: str | None = Header(None, max_length=1000),
           x_knowledge_meta: str | None = Header(None, max_length=4000), user: User = Depends(admin_only),
           db: Session = Depends(get_db)):
    filename = _file(body, x_filename)
    if not x_knowledge_meta:
        raise ApiError(400, "BAD_META", "Choose a category for the document.")
    meta = _meta(x_knowledge_meta, KnowledgeMetaIn)
    data = meta.model_dump()
    data["source_url"] = str(meta.source_url) if meta.source_url else None
    doc = knowledge.create(db, user, body, filename, data, ip=request_ip(request))
    return knowledge.detail(db, doc)


@router.get("/search", response_model=SearchOut)
def search(q: str = Query("", max_length=500), audience: str = Query("all", pattern="^(student|advisor|all)$"),
           category: str | None = None, limit: int = Query(5, ge=1, le=20), include_drafts: bool = Query(False, alias="includeDrafts"),
           user: User = Depends(admin_only), db: Session = Depends(get_db)):
    categories = [category] if category and category != "all" else None
    return {"hits": knowledge.search(db, q, audience=audience, categories=categories, limit=limit,
                                     include_drafts=include_drafts)}


@router.post("/sync-catalog", response_model=SyncOut)
def sync_catalog(request: Request, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    result = knowledge.sync_catalog(db, user, ip=request_ip(request))
    versions = {v.id: v for v in db.query(KnowledgeVersion).filter(
        KnowledgeVersion.id.in_([d.current_version_id for d in result["documents"] if d.current_version_id]))}
    return {"documents": [knowledge.row(d, versions.get(d.current_version_id)) for d in result["documents"]],
            "changed": result["changed"]}


@router.get("/{document_id}", response_model=DocumentDetailOut)
def get_document(document_id: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return _detail(db, document_id)


@router.patch("/{document_id}", response_model=DocumentDetailOut)
def update_document(document_id: int, body: KnowledgePatchIn, request: Request, user: User = Depends(admin_only),
                    db: Session = Depends(get_db)):
    patch = body.model_dump(exclude_unset=True)
    if "source_url" in patch:
        patch["source_url"] = str(patch["source_url"]) if patch["source_url"] else None
    doc = knowledge.update(db, user, knowledge.get(db, document_id), patch, ip=request_ip(request))
    return knowledge.detail(db, doc)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: int, request: Request, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    knowledge.delete(db, user, knowledge.get(db, document_id), ip=request_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{document_id}/versions", response_model=DocumentDetailOut, status_code=status.HTTP_201_CREATED)
def new_version(document_id: int, request: Request, body: bytes = RawFile,
                x_filename: str | None = Header(None, max_length=1000),
                x_knowledge_meta: str | None = Header(None, max_length=4000),
                user: User = Depends(admin_only), db: Session = Depends(get_db)):
    filename = _file(body, x_filename)
    meta = _meta(x_knowledge_meta, VersionMetaIn)
    doc = knowledge.get(db, document_id)
    knowledge.add_version(db, user, doc, body, filename, approve=meta.approve, ip=request_ip(request))
    return knowledge.detail(db, doc)


def _action(name: str):
    def run(document_id: int, request: Request, user: User = Depends(admin_only), db: Session = Depends(get_db)):
        doc = getattr(knowledge, name)(db, user, knowledge.get(db, document_id), ip=request_ip(request))
        return knowledge.detail(db, doc)
    run.__name__ = f"{name}_document"
    return run


for _name in ("approve", "archive", "restore", "reprocess"):
    router.add_api_route(f"/{{document_id}}/{_name}", _action(_name), methods=["POST"], response_model=DocumentDetailOut)


@router.get("/{document_id}/passages", response_model=PassagesOut)
def list_passages(document_id: int, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100, alias="pageSize"),
                  user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return knowledge.passages(db, knowledge.get(db, document_id), page, page_size)


@router.get("/{document_id}/versions/{version_id}/file")
def download(document_id: int, version_id: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    data, mime, name = knowledge.version_file(db, knowledge.get(db, document_id), version_id)
    return Response(content=data, media_type=mime,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


from datetime import date
from pydantic import Field
from schemas.base import ApiModel
from services import approved_guidance


class KnowledgeApprovalIn(ApiModel):
    version: str = Field(min_length=1, max_length=80)
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    effective_from: date
    effective_until: date | None = None


@router.post('/{document_id}/approval')
def approve_guidance(document_id: int, body: KnowledgeApprovalIn,
                     user: User = Depends(admin_only), db: Session = Depends(get_db)):
    result = approved_guidance.approve(db, user, document_id, **body.model_dump())
    db.commit()
    return {'approval': result}


@router.delete('/{document_id}/approval', status_code=204)
def revoke_guidance(document_id: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    approved_guidance.revoke(db, user, document_id)
    db.commit()


@router.get('/{document_id}/review')
def review_guidance(document_id: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Admin-only source preview and server checksum; never expose raw uploads to students."""
    import hashlib
    from models import KnowledgeChunk, SystemSetting
    document = knowledge.get(db, document_id)
    if document is None:
        raise not_found('Knowledge document')
    chunks = db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == document_id, KnowledgeChunk.version_id == document.current_version_id).order_by(KnowledgeChunk.chunk_index).all()
    setting = db.get(SystemSetting, approved_guidance.KEY)
    approval = (setting.value or {}).get(str(document_id)) if setting else None
    return {'documentId': document_id, 'title': document.title, 'status': document.status,
            'sha256': hashlib.sha256(db.get(KnowledgeVersion, document.current_version_id).file_content).hexdigest(), 'approval': approval,
            'chunks': [{'index': row.chunk_index, 'text': row.content} for row in chunks]}
