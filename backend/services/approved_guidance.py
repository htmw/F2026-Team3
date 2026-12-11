"""Explicitly approved, checksum-verified student guidance. No provider calls."""
import hashlib
import json
import re
from datetime import date

from core.errors import bad_request, conflict, not_found
from core.time import today
from models import KnowledgeDocument, KnowledgeVersion, KnowledgeChunk, SystemSetting
from services import audit

KEY = 'ai_knowledge_approvals'
STOP = set('a an and are as at be can do does for from how i in is it me my of on or that the this to we what when where which with you your'.split())


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _chunks(db, document):
    return db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == document.id, KnowledgeChunk.version_id == document.current_version_id).order_by(KnowledgeChunk.chunk_index).all()


def _chunk_hash(rows):
    return _hash(json.dumps([(r.chunk_index, r.content) for r in rows], ensure_ascii=False).encode('utf-8'))


def approve(db, actor, document_id, *, version, sha256, effective_from, effective_until=None):
    document = db.get(KnowledgeDocument, document_id)
    if document is None:
        raise not_found('Knowledge document')
    chunks = _chunks(db, document)
    if document.status != 'ready' or not chunks or len(chunks) != document.chunk_count:
        raise bad_request('Process this document successfully before approving it.')
    current = db.get(KnowledgeVersion, document.current_version_id)
    if current is None or _hash(current.file_content) != sha256:
        raise conflict('The document changed. Review its current contents before approving it.')
    if not version.strip() or effective_until and effective_until < effective_from:
        raise bad_request('Provide a version and a valid effective date range.')
    document.approval_status = 'approved'
    document.approved_by = actor.user_id
    from core.time import now
    document.approved_at = now()
    document.effective_from, document.effective_to = effective_from, effective_until
    from services.knowledge.integrity import seal
    seal(db, document)
    row = db.get(SystemSetting, KEY)
    value = dict(row.value or {}) if row else {}
    record = {'document_id': document_id, 'title': document.title, 'version': version.strip(),
              'version_id': current.id, 'sha256': sha256, 'chunks_sha256': _chunk_hash(chunks),
              'approved_by': actor.user_id, 'approved_on': today().isoformat(),
              'effective_from': effective_from.isoformat(),
              'effective_until': effective_until.isoformat() if effective_until else None,
              'audiences': ['student']}
    value[str(document_id)] = record
    if row:
        row.value = value
        row.updated_by = actor.user_id
    else:
        db.add(SystemSetting(key=KEY, value=value, updated_by=actor.user_id))
    audit.record(db, actor, 'knowledge.approve', f'Approved guidance document {document_id}', target=('knowledge_document', document_id))
    db.flush()
    return record


def revoke(db, actor, document_id):
    document = db.get(KnowledgeDocument, document_id)
    if document:
        document.approval_status, document.approved_by, document.approved_at = 'draft', None, None
    row = db.get(SystemSetting, KEY)
    value = dict(row.value or {}) if row else {}
    if str(document_id) in value:
        del value[str(document_id)]
        row.value = value
        row.updated_by = actor.user_id
        audit.record(db, actor, 'knowledge.revoke', f'Revoked guidance document {document_id}', target=('knowledge_document', document_id))
        db.flush()


def search(db, query):
    """Only server-approved student sources; uploaded/ready is not approval."""
    tokens = set(re.findall(r'[a-z0-9]+', query[:2000].lower())) - STOP
    if len(tokens) < 2:
        return []
    row = db.get(SystemSetting, KEY)
    matches = []
    for record in (row.value or {}).values() if row else []:
        try:
            if 'student' not in record['audiences'] or not record['approved_by'] or not record['version']:
                continue
            if date.fromisoformat(record['approved_on']) > today() or date.fromisoformat(record['effective_from']) > today():
                continue
            if record.get('effective_until') and date.fromisoformat(record['effective_until']) < today():
                continue
            document = db.get(KnowledgeDocument, record['document_id'])
            from services.knowledge.integrity import verified
            if not document or document.current_version_id != record.get('version_id') or not verified(db, document.id):
                continue
            current = db.get(KnowledgeVersion, document.current_version_id)
            if document.audience not in ('all', 'students') or _hash(current.file_content) != record['sha256']:
                continue
            chunks = _chunks(db, document)
            if len(chunks) != document.chunk_count or _chunk_hash(chunks) != record['chunks_sha256']:
                continue
            for chunk in chunks:
                overlap = len(tokens & (set(re.findall(r'[a-z0-9]+', chunk.content.lower())) - STOP))
                if overlap >= 2:
                    matches.append((overlap, {'id': f'doc-{document.id}-chunk-{chunk.chunk_index}',
                        'documentId': document.id, 'title': record['title'], 'version': record['version'],
                        'sha256': record['sha256'], 'chunkIndex': chunk.chunk_index,
                        'quote': chunk.content[:1200]}))
        except (KeyError, TypeError, ValueError):
            continue
    matches.sort(key=lambda pair: (-pair[0], pair[1]['documentId'], pair[1]['chunkIndex']))
    return [value for _, value in matches[:3]]
