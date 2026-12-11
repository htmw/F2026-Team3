"""Approval seals bind a version's file and passages; uploaded/ready is not approval."""
import hashlib
import json
from sqlalchemy import select
from models import KnowledgeDocument, KnowledgeVersion, KnowledgeChunk, SystemSetting

KEY = "knowledge_version_integrity"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def chunks(db, version_id):
    return db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.version_id == version_id)
        .order_by(KnowledgeChunk.chunk_index).execution_options(populate_existing=True)).all()


def chunk_digest(rows):
    return digest(json.dumps([(r.chunk_index, r.heading, r.content, r.page_number) for r in rows], ensure_ascii=False).encode("utf-8"))


def seal(db, doc):
    version = db.get(KnowledgeVersion, doc.current_version_id)
    rows = chunks(db, version.id) if version else []
    if not version or version.status != "ready" or not rows or len(rows) != version.chunk_count or digest(version.file_content) != version.sha256:
        from core.errors import conflict
        raise conflict("The current source version failed its integrity checks. Reprocess and review it before approval.")
    setting = db.get(SystemSetting, KEY)
    value = dict(setting.value or {}) if setting else {}
    value[str(doc.id)] = {"version_id":version.id, "sha256":version.sha256, "chunks_sha256":chunk_digest(rows)}
    if setting:
        setting.value = value
    else:
        db.add(SystemSetting(key=KEY, value=value))
    db.flush()


def verified(db, document_id, version_id=None):
    doc = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == document_id)
        .execution_options(populate_existing=True))
    if not doc or doc.approval_status != "approved" or doc.status != "ready" or not doc.current_version_id:
        return False
    if version_id is not None and doc.current_version_id != version_id:
        return False
    version = db.scalar(select(KnowledgeVersion).where(KnowledgeVersion.id == doc.current_version_id)
        .execution_options(populate_existing=True))
    setting = db.scalar(select(SystemSetting).where(SystemSetting.key == KEY).execution_options(populate_existing=True))
    record = (setting.value or {}).get(str(doc.id)) if setting else None
    if not record or not version or record.get("version_id") != version.id or version.status != "ready":
        return False
    rows = chunks(db, version.id)
    return (len(rows) == version.chunk_count == doc.chunk_count and bool(rows)
            and record.get("sha256") == version.sha256 == digest(version.file_content)
            and record.get("chunks_sha256") == chunk_digest(rows))
