"""AI advisor (spec 13) with answers from the knowledge base (spec 40). ask() runs one question: settings and daily
limit, the blocked-topic guard, retrieval of approved passages, the Claude or Gemini engine (when configured) with the
rules engine as fallback, plan validation, citation checks, the grounding rule, and saving both messages.
test_answer() is the admin test box (spec 34): the same answer path with unsaved settings, storing nothing."""
import logging
import os
import re

import anthropic
import httpx
from sqlalchemy.orm import Session

from core.errors import ApiError, not_found
from core.time import now
from models import Advisor, AdvisorStudentAssignment, AiFlag, AiMessage, AiThread, Student, User
from services.ai import (citations, claude_engine, context, gemini_engine, guard, plans, quota, retrieval,
                         rules_engine, threads)
from services.ai import settings as ai_config

log = logging.getLogger(__name__)

SLOW_NOTE = "(Answered from your records — the AI service was slow.)"
ENGINES = {"Claude": claude_engine, "Gemini": gemini_engine}
NOT_FOUND = ("I couldn't find this in the university's approved documents, so I don't want to guess. "
             "Your advisor can confirm it.")
NOT_FOUND_ACTIONS = {
    "student": [{"label": "Message my advisor", "to": "/student/messages"},
                {"label": "Book a meeting", "to": "/student/book-meeting"}],
    "advisor": [{"label": "Message the Graduate office", "to": "/advisor/messages"}],
}
AUTO_FLAG = "No approved source for a policy question"
KNOWLEDGE_LABEL = "Knowledge base"

def _fallback_answer(db, student, text, ctx):
    if retrieval.is_policy_question(text) and not (ctx.get("rag") or {}).get("registry"):
        return {"kind": "answer", "text": "I couldn't verify an approved source that answers that policy question. Please check with your advisor.", "payload": {"sources": []}}
    return rules_engine.answer(db, student, text, ctx)


def _engine_answer(db: Session, student: Student, label: str, text: str, ctx: dict, history: list) -> dict:
    name = ctx["engine"]
    engine = ENGINES.get(name)
    if engine is not None:
        try:
            result = engine.answer(db, student, text, ctx, history)
            if result is not None:
                return {**result, "engine": name}
            log.warning("%s declined or gave no answer for %s; using the rules engine", name, label)
        except (TimeoutError, anthropic.APITimeoutError, httpx.TimeoutException):
            log.warning("%s timed out for %s; using the rules engine", name, label)
            result = _fallback_answer(db, student, text, ctx)
            return {**result, "text": f"{result['text']}\n\n{SLOW_NOTE}", "engine": "Rules"}
        except Exception:
            log.exception("%s engine failed for %s; using the rules engine", name, label)
    return {**_fallback_answer(db, student, text, ctx), "engine": "Rules"}


def _clean_payload(db: Session, payload: dict | None) -> dict:
    payload = dict(payload or {})
    if payload.get("plan"):
        payload["plan"] = plans.validate(db, payload["plan"], payload.get("planTerm"))
    if not payload.get("plan"):
        payload.pop("plan", None)
        payload.pop("planTerm", None)
    return payload


def _ground(text: str, result: dict, payload: dict, ctx: dict) -> tuple[dict, dict]:
    """Strict mode: a policy question answered without a citation and without any data tool becomes a hand-off
    (flagged for the admins); flexible mode keeps it and marks it ungrounded."""
    data_sources = [s for s in payload.get("sources", []) if s != KNOWLEDGE_LABEL]
    if (result.get("kind", "answer") != "answer" or payload.get("citations")
            or not retrieval.is_policy_question(text)):
        return result, payload
    if ctx["settings"].get("grounding", {}).get("mode", "strict") == "flexible" and ctx["sources"].get("knowledge"):
        return result, {**payload, "ungrounded": True}
    role = ctx.get("role", "student")
    handoff = {**result, "kind": "handoff", "text": NOT_FOUND, "autoflag": True}
    return handoff, {"sources": [], "actions": NOT_FOUND_ACTIONS[role]}


def _answer(db: Session, student: Student | None, text: str, ctx: dict, history: list, label: str,
            test: bool = False) -> dict:
    """Guard, retrieval, then an engine; the result has a validated payload (with citations) and the engine that
    answered. `test` adds the retrieved passages for the admin test box."""
    result = guard.check(text, ctx["settings"]["blockedTopics"])
    if result is not None:
        result["engine"] = "Rules"  # no model call for blocked topics
        return {**result, "payload": _clean_payload(db, result.get("payload"))}

    registry = None
    if ctx["sources"].get("knowledge"):
        audience = retrieval.audience_for(ctx.get("role", "student"))
        registry = retrieval.prefetch(db, text, history, audience, ctx["settings"]["grounding"]["passages"])
        ctx["rag"] = {"registry": registry, "audience": audience, "block": retrieval.format_sources(registry)}
    legacy_policy = (not ctx["sources"].get("knowledge") and os.getenv("ACADMATE_AI_GUIDANCE_ENABLED", "").lower() == "true"
                     and re.search(r"\b(polic(?:y|ies)|handbook|regulations?|university rules?)\b", text, re.I))
    if legacy_policy:
        from services.approved_guidance import search as legacy_search
        if not legacy_search(db, text):
            return {"engine": "Rules", "kind": "answer", "text": "I don't have current approved guidance for that policy question. Please check with your advisor.", "payload": {"sources": []}}
    result = _engine_answer(db, student, label, text, ctx, history)
    if legacy_policy and result.get("engine") != "Rules":
        current = {row["id"]: row for row in legacy_search(db, text)}
        refs = (result.get("payload") or {}).get("citations", [])
        if not refs or any(current.get(row.get("id")) != row for row in refs):
            result = {**_fallback_answer(db, student, text, ctx), "engine": "Rules"}
    payload = _clean_payload(db, result.get("payload"))
    if registry is not None:
        # Recheck after provider execution; dropped sources retain their original numbers.
        from services.knowledge.search import passage_for
        role = ctx.get("role", "student")
        for n, hit in enumerate(registry.items, start=1):
            current = passage_for(db, hit["chunk_id"], role)
            if not current or current["current_version"] != hit.get("version") or current["content"] != hit["content"]:
                registry.invalid.add(n)
        result["text"], cited = citations.resolve(result["text"], registry)
        if cited:
            payload["citations"] = cited
            if KNOWLEDGE_LABEL not in payload.setdefault("sources", []):
                payload["sources"].append(KNOWLEDGE_LABEL)
    result, payload = _ground(text, result, payload, ctx)
    if test and registry is not None:
        payload["retrieved"] = [{"n": n, "title": hit["title"], "heading": hit.get("heading"), "score": hit["score"]}
                                for n, hit in enumerate(registry.items, start=1) if n not in registry.invalid]
    return {**result, "payload": payload}


def _auto_flag(db: Session, result: dict, reply: AiMessage, question: str, student_id: int | None,
               user_id: int | None = None) -> None:
    if result.get("autoflag"):
        db.add(AiFlag(message_id=reply.id, student_id=student_id, user_id=user_id, question=question, answer=reply.text,
                      issue=AUTO_FLAG, source="auto", status="Open", created_at=now()))


def ask(db: Session, student: Student, text: str, thread_id: int | None = None) -> tuple[AiThread, AiMessage, AiMessage]:
    ctx = context.build(db, student)
    cfg = ctx["settings"]
    if not cfg["features"]["advisor"]:
        raise ApiError(403, "AI_DISABLED", "The AI advisor is turned off for your school.")
    limit = cfg["dailyLimit"]
    if quota.remaining_today(db, student, limit) <= 0:
        raise ApiError(429, "DAILY_LIMIT", f"You've used today's {limit} questions. They reset at midnight.")

    thread = threads.get_thread(db, student, thread_id) if thread_id else threads.new_thread(db, student, text)
    past = threads.history(db, thread)
    question = AiMessage(thread_id=thread.id, role="user", text=text, created_at=now())
    db.add(question)
    db.flush()

    result = _answer(db, student, text, ctx, past, f"thread {thread.id}")
    reply = AiMessage(thread_id=thread.id, role="assistant", kind=result.get("kind", "answer"), text=result["text"],
                      payload=result["payload"], engine=result["engine"],
                      input_tokens=result.get("input_tokens"), output_tokens=result.get("output_tokens"),
                      created_at=now())
    db.add(reply)
    thread.updated_at = reply.created_at
    db.flush()
    _auto_flag(db, result, reply, text, student.student_id, student.user_id)
    db.commit()
    return thread, question, reply


def _advisee(db: Session, advisor: Advisor, student_id: int | None) -> Student | None:
    if student_id is None:
        return None
    student = db.get(Student, student_id)
    link = db.get(AdvisorStudentAssignment, student_id) if student else None
    if link is None or link.advisor_id != advisor.advisor_id:
        raise not_found("Student")
    return student


def ask_as_advisor(db: Session, advisor: Advisor, text: str, thread_id: int | None = None,
                   student_id: int | None = None) -> tuple[AiThread, AiMessage, AiMessage]:
    """The advisor assistant (spec 40 §4.5): advisor-audience documents, and the selected advisee's records when the
    thread is about one (an existing thread keeps its advisee)."""
    user = db.get(User, advisor.user_id)
    cfg = ai_config.ai_settings(db)
    if not cfg["features"]["advisorAssistant"]:
        raise ApiError(403, "AI_DISABLED", "The AI assistant is turned off for advisors.")
    limit = cfg["dailyLimitAdvisor"]
    if quota.remaining_today(db, user, limit) <= 0:
        raise ApiError(429, "DAILY_LIMIT", f"You've used today's {limit} questions. They reset at midnight.")

    if thread_id:
        thread = threads.get_thread(db, user, thread_id)
        student = _advisee(db, advisor, thread.student_id) if thread.student_id else None
    else:
        student = _advisee(db, advisor, student_id)
        thread = threads.new_thread(db, user, text, student.student_id if student else None)
    ctx = context.build_advisor(db, user, student, cfg)
    past = threads.history(db, thread)
    question = AiMessage(thread_id=thread.id, role="user", text=text, created_at=now())
    db.add(question)
    db.flush()

    result = _answer(db, student, text, ctx, past, f"advisor thread {thread.id}")
    reply = AiMessage(thread_id=thread.id, role="assistant", kind=result.get("kind", "answer"), text=result["text"],
                      payload=result["payload"], engine=result["engine"],
                      input_tokens=result.get("input_tokens"), output_tokens=result.get("output_tokens"),
                      created_at=now())
    db.add(reply)
    thread.updated_at = reply.created_at
    db.flush()
    _auto_flag(db, result, reply, text, thread.student_id, user.user_id)
    db.commit()
    return thread, question, reply


def test_answer(db: Session, user_id: int, text: str, patch: dict | None, as_role: str = "student") -> dict:
    """Answers `text` as the student with this user id, using the stored settings with `patch` laid over them.
    No thread, no quota, nothing saved; a turned-off advisor still answers and reports advisorOn false."""
    user = db.get(User, user_id)
    student = db.query(Student).filter(Student.user_id == user_id).one_or_none() if user and user.role == "student" else None
    if student is None:
        raise not_found("Student")
    cfg = ai_config.merge(ai_config.ai_settings(db), patch)
    if as_role == "advisor":  # the student's advisor asking about them (or any advisor when unassigned)
        link = db.get(AdvisorStudentAssignment, student.student_id)
        advisor = db.get(Advisor, link.advisor_id) if link else db.query(Advisor).order_by(Advisor.advisor_id).first()
        ctx = context.build_advisor(db, db.get(User, advisor.user_id), student, cfg)
    else:
        ctx = context.build(db, student, cfg)
    result = _answer(db, student, text, ctx, [], "the admin test", test=True)
    db.rollback()  # the engines only read; this guarantees a test never leaves anything behind
    reply = AiMessage(id=0, role="assistant", kind=result.get("kind", "answer"), text=result["text"],
                      payload=result["payload"], engine=result["engine"], created_at=now())
    on = cfg["features"]["advisorAssistant" if as_role == "advisor" else "advisor"]
    return {"engine": result["engine"], "advisorOn": on, "reply": threads.message_out(reply)}
