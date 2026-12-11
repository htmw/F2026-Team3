"""Shared tool interface from Lyno's design, retaining enhanced Sprint 3 builders."""
from dataclasses import dataclass, field
from typing import Callable
from core.time import today
from services.ai.advisor_tools import build_tools, SYSTEM_PROMPT, STYLE
from services.ai.rules_engine import ACTIONS

@dataclass
class Toolbox:
    functions: list[Callable[..., str]] = field(default_factory=list)
    used: list[str] = field(default_factory=list)
    proposal: dict = field(default_factory=dict)
    citations: dict = field(default_factory=dict)

    def payload(self):
        payload = {"sources": self.used}
        if self.citations:
            payload["citations"] = list(self.citations.values())
        if self.proposal.get("rows"):
            payload.update(planTerm=self.proposal["term"], plan=self.proposal["rows"],
                           follow=self.proposal["notes"], actions=ACTIONS)
        return payload


def build(db, student, ctx):
    return Toolbox(*build_tools(db, student, ctx))


def instructions(ctx):
    return [SYSTEM_PROMPT, STYLE.get(ctx["settings"]["style"], STYLE["Balanced"])]


def question(ctx, student, text):
    first_name = ctx["user"].first_name or student.name.split()[0]
    return f"{text}\n\n(Today is {today().isoformat()}. Student first name: {first_name}.)"
