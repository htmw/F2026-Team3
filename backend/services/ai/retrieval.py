"""Retrieval for the AI assistant (spec 40 §4.1). Before an engine runs, the question is searched in the approved
knowledge base (spec 39) and the best passages are numbered [1]…[k] in a Registry; the model may search again with
search_knowledge_base, which continues the numbering. The caller's role decides the audience, never the model."""
import html
import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from services import knowledge

MIN_SCORE = 0.15
MAX_PASSAGES = 15
MAX_TOOL_SEARCHES = 3
SHORT_QUESTION = 6  # words; shorter follow-ups also search with the previous question

POLICY_WORDS = (
    "policy", "policies", "rule", "rules", "allowed", "allow", "permitted", "can i", "am i allowed", "deadline",
    "requirement", "required", "probation", "withdraw", "withdrawal", "incomplete", "transfer", "credit limit",
    "full-time", "full time", "part-time", "part time", "appeal", "integrity", "plagiarism", "leave of absence",
    "repeat a course", "retake", "dismiss", "good standing", "academic standing", "gpa drops", "below 3",
    "capstone form", "proposal form", "reduced course load", "how many credits", "maximum credits", "minimum credits",
    "drop deadline", "add deadline", "what happens if",
)
OWN_DATA = ("my grades", "my grade", "my schedule", "my classes", "my transcript", "my gpa is")
COURSE_CODE = re.compile(r"\b[A-Z]{2,4}\s?\d{3}\b", re.I)


def audience_for(role: str) -> str:
    return "advisor" if role == "advisor" else "student"


def is_policy_question(text: str) -> bool:
    """A question about rules, deadlines or procedures, which strict grounding requires a citation for. Questions a
    data tool answers on its own (own grades or schedule, prerequisites of a named course) are not."""
    lowered = " ".join(text.lower().split())
    personal_credits = lowered.strip(' "“”?.!')
    if re.fullmatch(
        r"how many credits (?:have i (?:completed|earned)|"
        r"do i have completed|have i completed so far)",
        personal_credits,
    ):
        return False
    if any(phrase in lowered for phrase in OWN_DATA):
        return False
    if COURSE_CODE.search(text) and ("prereq" in lowered or "prerequisite" in lowered or "together" in lowered or "can i take" in lowered):
        return False
    if "take only one course" in lowered and not any(word in lowered for word in ("policy", "allowed", "required", "visa", "full-time")):
        return False
    return any(re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", lowered) for word in POLICY_WORDS)


@dataclass
class Registry:
    """The numbered passages one answer may cite."""
    items: list[dict] = field(default_factory=list)
    searches: int = 0
    invalid: set[int] = field(default_factory=set)

    def add(self, hit: dict) -> int | None:
        for n, item in enumerate(self.items, start=1):
            if item["chunk_id"] == hit["chunk_id"]:
                return n
        if len(self.items) >= MAX_PASSAGES:
            return None
        self.items.append(hit)
        return len(self.items)

    def get(self, n: int) -> dict | None:
        return self.items[n - 1] if 1 <= n <= len(self.items) and n not in self.invalid else None


def search(db: Session, query: str, audience: str, limit: int = 5, category: str | None = None) -> list[dict]:
    hits = knowledge.search(db, query, audience=audience, categories=[category] if category else None, limit=limit)
    kept = [hit for hit in hits if hit["score"] >= MIN_SCORE]
    return kept or hits[:1]


def prefetch(db: Session, text: str, history: list, audience: str, k: int) -> Registry:
    """The question's best passages, numbered from 1."""
    query = text
    if len(text.split()) < SHORT_QUESTION:
        previous = next((m.text for m in reversed(history or []) if getattr(m, "role", None) == "user"), None)
        if previous:
            query = f"{previous} {text}"
    registry = Registry()
    for hit in search(db, query, audience, limit=k):
        registry.add(hit)
    return registry


def _attr(value) -> str:
    return html.escape(str(value), quote=True)


def format_sources(registry: Registry) -> str:
    """The block appended to the question. Passage text is escaped so a document can't close the tag."""
    if not registry.items:
        return "<sources></sources>\n(No matching passages in the approved documents.)"
    parts = ["<sources>"]
    for n, hit in enumerate(registry.items, start=1):
        attrs = f'n="{n}" title="{_attr(hit["title"])}" category="{_attr(hit["category"])}"'
        if hit.get("heading"):
            attrs += f' section="{_attr(hit["heading"])}"'
        if hit.get("page_number") is not None:
            attrs += f' page="{hit["page_number"]}"'
        if hit.get("audience") == "advisors":
            attrs += ' audience="advisors"'
        parts.append(f"<source {attrs}>{html.escape(hit['content'], quote=False)}</source>")
    parts.append("</sources>")
    return "\n".join(parts)


def tool_result(hits: list[tuple[int, dict]]) -> list[dict]:
    return [{"n": n, "title": hit["title"], "section": hit.get("heading"), "page": hit.get("page_number"),
             "advisorOnly": hit.get("audience") == "advisors", "text": hit["content"]} for n, hit in hits]
