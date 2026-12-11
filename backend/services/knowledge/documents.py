"""Knowledge base documents (spec 39 §4.5): upload, versions, processing, approval, listing. Every mutation audits a
knowledge.* row with target ("knowledge", id) and commits; file bytes and passage text never go into the audit log."""
import hashlib
import logging
from datetime import date

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.errors import ApiError, conflict, not_found
from core.time import iso_z, now, today
from models import KnowledgeChunk, KnowledgeDocument, KnowledgeVersion, User
from services import audit
from services.knowledge import chunker, parsers

log = logging.getLogger(__name__)

MAX_BYTES = 5 * 1024 * 1024
CATEGORIES = ("policy", "academic", "catalog", "advising")
AUDIENCES = ("all", "students", "advisors")
STATUSES = ("Live", "Draft", "Scheduled", "Processing", "Failed", "Archived", "Expired")
META_FIELDS = {"title": "title", "category": "category", "audience": "audience", "owner": "owner",
               "source_url": "sourceUrl", "effective_from": "effectiveFrom", "effective_to": "effectiveTo"}
MIME = {"pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "markdown": "text/markdown; charset=utf-8", "html": "text/html; charset=utf-8",
        "text": "text/plain; charset=utf-8"}
SYSTEM_MESSAGE = "This document is generated from the published catalog. Change the catalog instead."


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def get(db: Session, document_id: int) -> KnowledgeDocument:
    doc = db.get(KnowledgeDocument, document_id)
    if doc is None:
        raise not_found("Knowledge document")
    return doc


def _not_system(doc: KnowledgeDocument) -> None:
    if doc.system_key:
        raise ApiError(409, "SYSTEM_DOCUMENT", SYSTEM_MESSAGE)


def _validation(field: str, message: str) -> ApiError:
    return ApiError(422, "VALIDATION_ERROR", message, [{"field": field, "message": message}])


def _check_dates(start: date, end: date | None) -> None:
    if end is not None and end < start:
        raise _validation("effectiveTo", "The end date must be on or after the start date.")


# --- processing ----------------------------------------------------------------------------------------------------

def process(db: Session, doc: KnowledgeDocument, version: KnowledgeVersion) -> KnowledgeVersion:
    """Parse and chunk one version; replaces its passages. Never raises for a bad file: the version gets status
    failed and a message for the admin. Copies the result onto the document when the version is current."""
    version.status = "processing"
    version.error_message = None
    try:
        kind = version.content_type or parsers.detect_type(version.source_name, version.file_content)
        version.content_type = kind
        pages = parsers.extract(version.file_content, kind)
        drafts = chunker.chunk(pages)
        if not drafts:
            raise parsers.ParseError(parsers.NO_TEXT)
        with db.begin_nested():
            db.query(KnowledgeChunk).filter(KnowledgeChunk.version_id == version.id).delete(synchronize_session=False)
            db.add_all(KnowledgeChunk(document_id=doc.id, version_id=version.id, chunk_index=index, heading=draft.heading,
                                      content=draft.content, page_number=draft.page_number,
                                      char_count=len(draft.content))
                       for index, draft in enumerate(drafts))
        version.page_count = sum(1 for page in pages if page.number is not None) or None
        version.chunk_count = len(drafts)
        version.status = "ready"
    except (parsers.ParseError, chunker.TooManyChunks) as exc:
        version.status, version.chunk_count = "failed", 0
        version.error_message = str(exc) or "This document has too many passages (over 5,000)."
    except Exception as exc:  # a parser bug must not lose the upload
        log.exception("Processing knowledge version %s failed", version.id)
        version.status, version.chunk_count = "failed", 0
        version.error_message = f"Processing failed unexpectedly ({type(exc).__name__})."
    if version.status == "failed":
        db.query(KnowledgeChunk).filter(KnowledgeChunk.version_id == version.id).delete(synchronize_session=False)
    if doc.current_version_id == version.id:
        _copy_status(doc, version)
    db.flush()
    return version


def _copy_status(doc: KnowledgeDocument, version: KnowledgeVersion) -> None:
    doc.status, doc.chunk_count, doc.error_message = version.status, version.chunk_count, version.error_message
    doc.updated_at = now()


def _duplicate_of(db: Session, digest: str) -> KnowledgeDocument | None:
    return (db.query(KnowledgeDocument).join(KnowledgeVersion, KnowledgeVersion.id == KnowledgeDocument.current_version_id)
            .filter(KnowledgeVersion.sha256 == digest).first())


def _new_version(db: Session, doc: KnowledgeDocument, actor: User | None, data: bytes, filename: str,
                 kind: str | None = None) -> KnowledgeVersion:
    number = (db.query(func.max(KnowledgeVersion.version)).filter(KnowledgeVersion.document_id == doc.id).scalar() or 0) + 1
    version = KnowledgeVersion(document_id=doc.id, version=number, source_name=filename[:255], content_type=kind,
                               size_bytes=len(data), sha256=sha256(data), file_content=data,
                               uploaded_by=actor.user_id if actor else None, created_at=now())
    db.add(version)
    db.flush()
    return version


def _approve_fields(db: Session, doc: KnowledgeDocument, actor: User | None) -> None:
    doc.approval_status = "approved"
    doc.approved_by = actor.user_id if actor else None
    doc.approved_at = now()
    from services.knowledge.integrity import seal
    seal(db, doc)


# --- mutations -----------------------------------------------------------------------------------------------------

def create(db: Session, actor: User, data: bytes, filename: str, meta: dict, ip: str | None = None,
           kind: str | None = None, system_key: str | None = None, document_id: int | None = None) -> KnowledgeDocument:
    """meta: title, category, audience, owner, source_url, effective_from, effective_to, approve."""
    duplicate = _duplicate_of(db, sha256(data))
    if duplicate is not None:
        raise ApiError(409, "DUPLICATE_DOCUMENT", f'This file is already in the knowledge base as "{duplicate.title}".',
                       [{"documentId": duplicate.id}])
    start = meta.get("effective_from") or today()
    _check_dates(start, meta.get("effective_to"))
    title = (meta.get("title") or filename.rsplit(".", 1)[0] or "Untitled document").strip()[:200]
    doc = KnowledgeDocument(title=title, category=meta["category"], audience=meta.get("audience") or "all",
                            owner=meta.get("owner"), source_url=meta.get("source_url"), effective_from=start,
                            effective_to=meta.get("effective_to"), approval_status="draft", system_key=system_key,
                            uploaded_by=actor.user_id if actor else None, created_at=now(), updated_at=now())
    if document_id is not None:  # fixed seed ids
        doc.id = document_id
    db.add(doc)
    db.flush()
    version = _new_version(db, doc, actor, data, filename, kind)
    doc.current_version_id = version.id
    process(db, doc, version)
    if meta.get("approve") and version.status == "ready":
        _approve_fields(db, doc, actor)
    audit.record(db, actor, "knowledge.upload", f'Uploaded "{doc.title}" to the knowledge base', ("knowledge", doc.id),
                 {"status": [None, doc.status], "approval": [None, doc.approval_status]}, ip=ip)
    db.commit()
    return doc


def add_version(db: Session, actor: User, doc: KnowledgeDocument, data: bytes, filename: str, approve: bool = False,
                ip: str | None = None, kind: str | None = None, system: bool = False) -> KnowledgeVersion:
    """A new file for a document. On success it becomes current and the document needs approval again (unless
    `approve`); a failed version is kept in the history and the current one stays live."""
    if not system:
        _not_system(doc)
    digest = sha256(data)
    current = db.get(KnowledgeVersion, doc.current_version_id) if doc.current_version_id else None
    if current is not None and current.sha256 == digest:
        raise ApiError(409, "DUPLICATE_DOCUMENT", "This file is the same as the current version.", [{"documentId": doc.id}])
    other = _duplicate_of(db, digest)
    if other is not None and other.id != doc.id:
        raise ApiError(409, "DUPLICATE_DOCUMENT", f'This file is already in the knowledge base as "{other.title}".',
                       [{"documentId": other.id}])
    version = _new_version(db, doc, actor, data, filename, kind)
    process(db, doc, version)
    before = doc.approval_status
    if version.status == "ready":
        doc.current_version_id = version.id
        _copy_status(doc, version)
        if approve or system:
            _approve_fields(db, doc, actor)
        elif doc.approval_status == "approved":
            doc.approval_status, doc.approved_by, doc.approved_at = "draft", None, None
    doc.updated_at = now()
    audit.record(db, actor, "knowledge.version", f'Uploaded version {version.version} of "{doc.title}"',
                 ("knowledge", doc.id), {"version": [version.version - 1, version.version],
                                         "approval": [before, doc.approval_status]}, ip=ip,
                 result="success" if version.status == "ready" else "failed", error=version.error_message)
    db.commit()
    return version


def update(db: Session, actor: User, doc: KnowledgeDocument, patch: dict, ip: str | None = None) -> KnowledgeDocument:
    _not_system(doc)
    start = patch.get("effective_from", doc.effective_from)
    end = patch.get("effective_to", doc.effective_to)
    if start is None:
        raise _validation("effectiveFrom", "Choose a start date.")
    _check_dates(start, end)
    changes = {}
    for field, value in patch.items():
        if field not in META_FIELDS:
            continue
        if field == "title":
            value = (value or "").strip()
            if not value:
                raise _validation("title", "Enter a title.")
        old = getattr(doc, field)
        if old != value:
            changes[field] = [old.isoformat() if isinstance(old, date) else old,
                              value.isoformat() if isinstance(value, date) else value]
            setattr(doc, field, value)
    if changes:
        doc.updated_at = now()
        audit.record(db, actor, "knowledge.update", f'Updated the details of "{doc.title}"', ("knowledge", doc.id),
                     changes, ip=ip)
        db.commit()
    return doc


def approve(db: Session, actor: User, doc: KnowledgeDocument, ip: str | None = None) -> KnowledgeDocument:
    if doc.approval_status == "archived":
        raise conflict("Restore the document before approving it.")
    if doc.status != "ready":
        raise conflict("Only processed documents can be approved.")
    from services.knowledge.integrity import verified
    if doc.approval_status != "approved" or not verified(db, doc.id):
        previous = doc.approval_status
        _approve_fields(db, doc, actor)
        doc.updated_at = now()
        audit.record(db, actor, "knowledge.approve", f'Approved "{doc.title}" for the AI advisor', ("knowledge", doc.id),
                     {"approval": [previous, "approved"]}, ip=ip)
        db.commit()
    return doc


def archive(db: Session, actor: User, doc: KnowledgeDocument, ip: str | None = None) -> KnowledgeDocument:
    _not_system(doc)
    if doc.approval_status != "archived":
        before = doc.approval_status
        doc.approval_status = "archived"
        doc.updated_at = now()
        audit.record(db, actor, "knowledge.archive", f'Archived "{doc.title}"', ("knowledge", doc.id),
                     {"approval": [before, "archived"]}, ip=ip)
        db.commit()
    return doc


def restore(db: Session, actor: User, doc: KnowledgeDocument, ip: str | None = None) -> KnowledgeDocument:
    if doc.approval_status == "archived":
        doc.approval_status, doc.approved_by, doc.approved_at = "draft", None, None
        doc.updated_at = now()
        audit.record(db, actor, "knowledge.restore", f'Restored "{doc.title}" as a draft', ("knowledge", doc.id),
                     {"approval": ["archived", "draft"]}, ip=ip)
        db.commit()
    return doc


def reprocess(db: Session, actor: User, doc: KnowledgeDocument, ip: str | None = None) -> KnowledgeDocument:
    """Re-runs processing on the newest version (e.g. after a parser fix). A newest version that now succeeds
    becomes current and needs approval again."""
    latest = (db.query(KnowledgeVersion).filter(KnowledgeVersion.document_id == doc.id)
              .order_by(KnowledgeVersion.version.desc()).first())
    if latest is None:
        raise not_found("Knowledge document version")
    process(db, doc, latest)
    if latest.status == "ready" and doc.current_version_id != latest.id:
        doc.current_version_id = latest.id
        _copy_status(doc, latest)
        if doc.approval_status == "approved" and not doc.system_key:
            doc.approval_status, doc.approved_by, doc.approved_at = "draft", None, None
    audit.record(db, actor, "knowledge.reprocess", f'Reprocessed "{doc.title}"', ("knowledge", doc.id),
                 {"status": [None, latest.status]}, ip=ip,
                 result="success" if latest.status == "ready" else "failed", error=latest.error_message)
    db.commit()
    return doc


def delete(db: Session, actor: User, doc: KnowledgeDocument, ip: str | None = None) -> None:
    _not_system(doc)
    if doc.approval_status == "approved":
        raise conflict("Archive an approved document before deleting it.")
    title, doc_id = doc.title, doc.id
    doc.current_version_id = None
    db.flush()
    db.delete(doc)  # versions and passages go with it (ON DELETE CASCADE)
    audit.record(db, actor, "knowledge.delete", f'Deleted "{title}" from the knowledge base', ("knowledge", doc_id), ip=ip)
    db.commit()


# --- reading -------------------------------------------------------------------------------------------------------

def status_label(doc: KnowledgeDocument, on: date | None = None) -> str:
    on = on or today()
    if doc.approval_status == "archived":
        return "Archived"
    if doc.status == "failed":
        return "Failed"
    if doc.status != "ready":
        return "Processing"
    if doc.approval_status == "draft":
        return "Draft"
    if doc.effective_to is not None and doc.effective_to < on:
        return "Expired"
    if doc.effective_from > on:
        return "Scheduled"
    return "Live"


def is_live(doc: KnowledgeDocument) -> bool:
    return status_label(doc) == "Live"


def _names(db: Session, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    return {u.user_id: u.name for u in db.query(User).filter(User.user_id.in_(ids))} if ids else {}


def _versions_by_id(db: Session, ids) -> dict[int, KnowledgeVersion]:
    ids = [i for i in ids if i]
    return {v.id: v for v in db.query(KnowledgeVersion).filter(KnowledgeVersion.id.in_(ids))} if ids else {}


def row(doc: KnowledgeDocument, version: KnowledgeVersion | None) -> dict:
    return {
        "id": doc.id, "title": doc.title, "category": doc.category, "audience": doc.audience, "owner": doc.owner,
        "status": status_label(doc), "processing_status": doc.status, "approval_status": doc.approval_status,
        "version": version.version if version else None, "passages": doc.chunk_count,
        "source_name": version.source_name if version else None, "content_type": version.content_type if version else None,
        "effective_from": doc.effective_from, "effective_to": doc.effective_to, "system": bool(doc.system_key),
        "updated_at": iso_z(doc.updated_at), "error": doc.error_message,
    }


def list_documents(db: Session, category: str | None = None, status: str | None = None, q: str | None = None) -> dict:
    docs = db.query(KnowledgeDocument).order_by(KnowledgeDocument.updated_at.desc(), KnowledgeDocument.id.desc()).all()
    versions = _versions_by_id(db, (d.current_version_id for d in docs))
    rows = []
    needle = (q or "").strip().lower()
    for doc in docs:
        if category and category != "all" and doc.category != category:
            continue
        if status and status.lower() != "all" and status_label(doc).lower() != status.lower():
            continue
        if needle and needle not in doc.title.lower() and needle not in (doc.owner or "").lower():
            continue
        rows.append(row(doc, versions.get(doc.current_version_id)))
    return {"summary": summary(db, docs), "documents": rows}


def summary(db: Session, docs: list[KnowledgeDocument] | None = None) -> dict:
    docs = docs if docs is not None else db.query(KnowledgeDocument).all()
    live = [d for d in docs if is_live(d)]
    drafts = [d for d in docs if status_label(d) == "Draft"]
    stamps = [d.approved_at or d.updated_at for d in live]
    return {"live": len(live), "drafts": len(drafts), "passages": sum(d.chunk_count for d in live),
            "last_updated": iso_z(max(stamps)) if stamps else None}


def passages(db: Session, doc: KnowledgeDocument, page: int = 1, page_size: int = 20) -> dict:
    query = (db.query(KnowledgeChunk).filter(KnowledgeChunk.version_id == doc.current_version_id)
             .order_by(KnowledgeChunk.chunk_index))
    total = query.count()
    rows = query.offset((max(page, 1) - 1) * page_size).limit(page_size).all()
    return {"passages": [{"id": c.id, "index": c.chunk_index, "heading": c.heading, "page_number": c.page_number,
                          "preview": c.content[:400]} for c in rows], "total": total}


def detail(db: Session, doc: KnowledgeDocument) -> dict:
    versions = (db.query(KnowledgeVersion).filter(KnowledgeVersion.document_id == doc.id)
                .order_by(KnowledgeVersion.version.desc()).all())
    current = next((v for v in versions if v.id == doc.current_version_id), None)
    names = _names(db, [doc.uploaded_by, doc.approved_by] + [v.uploaded_by for v in versions])
    return {
        **row(doc, current),
        "source_url": doc.source_url,
        "uploaded_by": names.get(doc.uploaded_by),
        "approved_by": names.get(doc.approved_by),
        "approved_at": iso_z(doc.approved_at) if doc.approved_at else None,
        "size_bytes": current.size_bytes if current else None,
        "page_count": current.page_count if current else None,
        "versions": [{"id": v.id, "version": v.version, "source_name": v.source_name, "content_type": v.content_type,
                      "uploaded_by": names.get(v.uploaded_by), "created_at": iso_z(v.created_at), "status": v.status,
                      "passages": v.chunk_count, "current": v.id == doc.current_version_id, "error": v.error_message}
                     for v in versions],
        "passages_preview": passages(db, doc)["passages"] if current else [],
    }


def version_file(db: Session, doc: KnowledgeDocument, version_id: int) -> tuple[bytes, str, str]:
    version = db.get(KnowledgeVersion, version_id)
    if version is None or version.document_id != doc.id:
        raise not_found("Knowledge document version")
    return version.file_content, MIME.get(version.content_type, "application/octet-stream"), version.source_name
