"""Citation markers in AI answers (spec 40 §4.3). resolve() keeps only [n] markers that point at passages the answer
was given, renumbers them by first use and snapshots each cited passage, so a saved answer keeps its quote even after
the document changes. outdated() marks citations whose document has a newer version."""
import logging
import re

from sqlalchemy.orm import Session

from models import KnowledgeDocument, KnowledgeVersion
from services.ai.retrieval import Registry
from services.knowledge.chunker import sentences

log = logging.getLogger(__name__)

GROUP = re.compile(r"\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]")
QUOTE_CHARS = 600
WORD = re.compile(r"[a-z0-9]{3,}")


def _quote(content: str, context: str) -> str:
    """≤ 600 chars of the passage around the sentence that shares the most words with the answer sentence."""
    parts = sentences(content) or [content]
    wanted = set(WORD.findall(context.lower()))
    best = max(range(len(parts)), key=lambda i: len(wanted & set(WORD.findall(parts[i].lower()))))
    quote = parts[best]
    left, right = best - 1, best + 1
    while True:
        grown = False
        if right < len(parts) and len(quote) + 1 + len(parts[right]) <= QUOTE_CHARS:
            quote, right, grown = f"{quote} {parts[right]}", right + 1, True
        if left >= 0 and len(quote) + 1 + len(parts[left]) <= QUOTE_CHARS:
            quote, left, grown = f"{parts[left]} {quote}", left - 1, True
        if not grown:
            break
    return quote[:QUOTE_CHARS]


def _sentence_around(text: str, start: int) -> str:
    before = max(text.rfind(".", 0, start), text.rfind("\n", 0, start))
    after = text.find(".", start)
    return text[before + 1: after if after != -1 else len(text)]


def resolve(text: str, registry: Registry) -> tuple[str, list[dict]]:
    """(text with clean [1][2] markers, citation snapshots). Markers for unknown numbers are removed."""
    mapping: dict[int, int] = {}  # registry number -> displayed number
    contexts: dict[int, str] = {}

    def replace(match: re.Match) -> str:
        out = []
        for raw in re.split(r"\s*,\s*", match.group(1)):
            n = int(raw)
            if registry.get(n) is None:
                log.warning("Dropped citation [%s]: the answer had %s passages", n, len(registry.items))
                continue
            if n not in mapping:
                mapping[n] = len(mapping) + 1
                contexts[n] = _sentence_around(text, match.start())
            shown = f"[{mapping[n]}]"
            if shown not in out:
                out.append(shown)
        return "".join(out)

    cleaned = re.sub(r"(\[\d+\])(?:\1)+", r"\1", GROUP.sub(replace, text))  # [1][1] -> [1]
    cleaned = re.sub(r"[ \t]+([.,;:!?])", r"\1", re.sub(r"[ \t]{2,}", " ", cleaned)).strip()
    citations = []
    for n, shown in sorted(mapping.items(), key=lambda item: item[1]):
        hit = registry.get(n)
        citations.append({
            "n": shown, "chunk_id": hit["chunk_id"], "document_id": hit["document_id"], "title": hit["title"],
            "category": hit["category"], "heading": hit.get("heading"), "page_number": hit.get("page_number"),
            "version": hit.get("version"), "source_url": hit.get("source_url"), "audience": hit.get("audience", "all"),
            "effective_from": hit.get("effective_from"), "quote": _quote(hit["content"], contexts.get(n, "")),
        })
    return cleaned, citations


def outdated(db: Session, citations: list[dict]) -> list[dict]:
    """Adds `outdated` (a newer version of the document is current) to saved citations; one query."""
    ids = {c["document_id"] for c in citations if "document_id" in c}
    if not ids:
        return citations
    current = dict(db.query(KnowledgeDocument.id, KnowledgeVersion.version)
                   .join(KnowledgeVersion, KnowledgeVersion.id == KnowledgeDocument.current_version_id)
                   .filter(KnowledgeDocument.id.in_(ids)).all())
    return [c if "document_id" not in c else {**c, "outdated": c.get("version") is not None and current.get(c["document_id"], c["version"]) > c["version"]}
            for c in citations]
