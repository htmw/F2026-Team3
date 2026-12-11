"""Full-text search over live knowledge passages (spec 39 §4.6). search() is the one entry point the AI assistant
(spec 40) uses; its signature stays when semantic search (Phase B) is added."""
import re

from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Session

from core.time import today
from models import KnowledgeChunk, KnowledgeDocument, KnowledgeVersion

MAX_LIMIT = 20
PER_DOCUMENT = 2
HEADLINE = "MaxFragments=2, MaxWords=30, MinWords=12, StartSel=<mark>, StopSel=</mark>, FragmentDelimiter= … "
AUDIENCES = {"student": ("all", "students"), "students": ("all", "students"),
             "advisor": ("all", "advisors"), "advisors": ("all", "advisors")}


def live_conditions(on=None) -> list:
    """Approved, processed, effective on `on` (default today); combine with a join on the current version."""
    on = on or today()
    return [KnowledgeDocument.approval_status == "approved", KnowledgeDocument.status == "ready",
            KnowledgeDocument.effective_from <= on,
            or_(KnowledgeDocument.effective_to.is_(None), KnowledgeDocument.effective_to >= on)]


def _escaped(column):
    return func.replace(func.replace(func.replace(column, "&", "&amp;"), "<", "&lt;"), ">", "&gt;")


WORDS = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


def _words(q: str) -> list[str]:
    return list(dict.fromkeys(w for w in WORDS.findall(q.lower()) if len(w) > 1))


def _or_query(q: str):
    words = _words(q)
    if not words:
        return None
    return func.to_tsquery("english", " | ".join(words))


def _run(db: Session, tsquery, q: str, audience: str, categories, limit: int, include_drafts: bool,
         coverage: bool = False) -> list[dict]:
    """`coverage` (the any-word fallback) ranks passages by how many distinct question words they match first, so a
    passage repeating one word doesn't beat one matching several."""
    rank = func.ts_rank_cd(KnowledgeChunk.search_vector, tsquery, 32)
    title_match = func.to_tsvector("english", KnowledgeDocument.title).op("@@")(func.plainto_tsquery("english", q))
    base = case((title_match, rank * 1.5), else_=rank)
    if coverage:
        matched = [case((KnowledgeChunk.search_vector.op("@@")(func.plainto_tsquery("english", w)), 1), else_=0)
                   for w in _words(q)[:12]]
        base = base + sum(matched[1:], matched[0])
    score = base.label("score")
    snippet = func.ts_headline("english", _escaped(KnowledgeChunk.content), tsquery, HEADLINE).label("snippet")
    query = (db.query(KnowledgeChunk, KnowledgeDocument, KnowledgeVersion.version, score, snippet)
             .join(KnowledgeDocument, and_(KnowledgeDocument.id == KnowledgeChunk.document_id,
                                           KnowledgeDocument.current_version_id == KnowledgeChunk.version_id))
             .join(KnowledgeVersion, KnowledgeVersion.id == KnowledgeChunk.version_id)
             .filter(KnowledgeChunk.search_vector.op("@@")(tsquery)))
    if include_drafts:
        query = query.filter(KnowledgeDocument.status == "ready", KnowledgeDocument.approval_status != "archived")
    else:
        query = query.filter(*live_conditions())
    if audience in AUDIENCES:
        query = query.filter(KnowledgeDocument.audience.in_(AUDIENCES[audience]))
    if categories:
        query = query.filter(KnowledgeDocument.category.in_(list(categories)))
    rows = query.order_by(score.desc(), KnowledgeChunk.id).limit(limit * 6).all()

    hits, per_doc = [], {}
    for chunk, doc, version, value, text in rows:
        if not include_drafts:
            from services.knowledge.integrity import verified
            if not verified(db, doc.id, chunk.version_id):
                continue
        if per_doc.get(doc.id, 0) >= PER_DOCUMENT:
            continue
        per_doc[doc.id] = per_doc.get(doc.id, 0) + 1
        hits.append({"chunk_id": chunk.id, "document_id": doc.id, "title": doc.title, "category": doc.category,
                     "audience": doc.audience, "heading": chunk.heading, "page_number": chunk.page_number,
                     "source_url": doc.source_url, "version": version, "snippet": text, "content": chunk.content,
                     "score": float(value or 0), "status": doc.approval_status,
                     "effective_from": doc.effective_from.isoformat()})
        if len(hits) == limit:
            break
    top = hits[0]["score"] if hits and hits[0]["score"] > 0 else 1.0
    for hit in hits:
        hit["score"] = round(hit["score"] / top, 3)
    return hits


def search(db: Session, q: str | None, *, audience: str = "all", categories=None, limit: int = 5,
           include_drafts: bool = False) -> list[dict]:
    """Ranked passages for a question. audience: "student" / "advisor" (filters the document audience) or "all".
    Only live documents unless include_drafts (the admin test box). At most 2 passages per document. When every word
    of the question doesn't match, retries with any word, so natural questions still find something."""
    q = (q or "").strip()[:500]
    if len(q) < 2:
        return []
    limit = max(1, min(limit, MAX_LIMIT))
    hits = _run(db, func.websearch_to_tsquery("english", q), q, audience, categories, limit, include_drafts)
    if not hits:
        fallback = _or_query(q)
        if fallback is not None:
            hits = _run(db, fallback, q, audience, categories, limit, include_drafts, coverage=True)
    return hits


def passage_for(db: Session, chunk_id: int, role: str) -> dict | None:
    """One passage for the AI answer's source panel (spec 40 §4.7): only when its document is live and its version
    current, and the audience fits the role (admins see any). None otherwise."""
    row = (db.query(KnowledgeChunk, KnowledgeDocument, KnowledgeVersion.version)
           .join(KnowledgeDocument, and_(KnowledgeDocument.id == KnowledgeChunk.document_id,
                                         KnowledgeDocument.current_version_id == KnowledgeChunk.version_id))
           .join(KnowledgeVersion, KnowledgeVersion.id == KnowledgeChunk.version_id)
           .filter(KnowledgeChunk.id == chunk_id, *live_conditions()).one_or_none())
    if row is None:
        return None
    chunk, doc, version = row
    from services.knowledge.integrity import verified
    if not verified(db, doc.id, chunk.version_id):
        return None
    if role != "admin" and doc.audience not in AUDIENCES[role]:
        return None
    return {"chunk_id": chunk.id, "document_id": doc.id, "title": doc.title, "category": doc.category,
            "audience": doc.audience, "heading": chunk.heading, "page_number": chunk.page_number,
            "content": chunk.content, "source_url": doc.source_url, "current_version": version,
            "effective_from": doc.effective_from.isoformat(), "updated_at": doc.updated_at.isoformat()}
