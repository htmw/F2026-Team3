"""/students/me/ai/* (spec 13)."""
from typing import Literal

from pydantic import Field, StringConstraints
from typing_extensions import Annotated

from schemas.base import ApiModel

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Issue = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class AdvisorRef(ApiModel):
    id: int
    name: str


class NextMeetingOut(ApiModel):
    date: str
    time: str


class KnowledgeInfoOut(ApiModel):
    on: bool
    documents: int


class AiContextOut(ApiModel):
    enabled: bool
    engine: Literal["Claude","Gemini", "Rules"]
    daily_limit: int
    remaining_today: int
    prompts: list[str]
    program: str
    progress: str
    goal: str
    preferences: list[str]
    sources: list[str]
    advisor: AdvisorRef | None
    next_meeting: NextMeetingOut | None
    retention: str
    knowledge: KnowledgeInfoOut


class AdvisorAiContextOut(ApiModel):
    enabled: bool
    engine: Literal["Claude", "Gemini", "Rules"]
    daily_limit: int
    remaining_today: int
    prompts: list[str]
    sources: list[str]
    retention: str
    knowledge: KnowledgeInfoOut


class AdvisorAskIn(ApiModel):
    text: Question
    student_id: int | None = None  # the advisee the new thread is about


class ThreadOut(ApiModel):
    id: int
    title: str
    updated_at: str
    student_id: int | None = None  # advisor threads: the advisee the thread is about


class ThreadListOut(ApiModel):
    threads: list[ThreadOut]


class PlanRowOut(ApiModel):
    code: str
    name: str
    meta: str
    fulfills: str
    why: str | None = None
    on_plan: bool = False


class ActionOut(ApiModel):
    label: str
    to: str


class CitationOut(ApiModel):
    """A cited knowledge base passage, snapshotted when the answer was written (spec 40)."""
    n: int
    chunk_id: int
    document_id: int
    title: str
    category: str
    heading: str | None = None
    page_number: int | None = None
    version: int | None = None
    source_url: str | None = None
    audience: str = "all"
    effective_from: str | None = None
    quote: str
    outdated: bool = False


class RetrievedOut(ApiModel):
    n: int
    title: str
    heading: str | None = None
    score: float


class MessageOut(ApiModel):
    id: int
    role: Literal["user", "assistant"]
    kind: Literal["answer", "handoff", "limit"]
    text: str
    created_at: str
    plan_term: str | None
    plan: list[PlanRowOut]
    follow: str | None
    actions: list[ActionOut]
    sources: list[str]
    citations: list[dict] = Field(default_factory=list)
    ungrounded: bool = False
    retrieved: list[RetrievedOut] = []  # only in the admin test box
    rating: int | None


class ThreadDetailOut(ApiModel):
    thread: ThreadOut
    messages: list[MessageOut]


class AskIn(ApiModel):
    text: Question


class CreateThreadOut(ApiModel):
    thread: ThreadOut
    messages: list[MessageOut]


class ReplyOut(ApiModel):
    user_message: MessageOut
    reply: MessageOut


class RatingIn(ApiModel):
    helpful: bool | None = Field(...)


class FlagIn(ApiModel):
    issue: Issue


class FlagOut(ApiModel):
    id: int


# --- admin flags (/admin/ai/flags, specs 30 and 34) ----------------------------------------------------------------

Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class FlagRowOut(ApiModel):
    id: int
    q: str
    why: str
    answer: str
    when: str
    student: str | None
    source: str
    status: Literal["Open", "Resolved", "Dismissed"]


class FlagCountsOut(ApiModel):
    open: int
    resolved: int
    dismissed: int


class FlagsOut(ApiModel):
    flags: list[FlagRowOut]
    counts: FlagCountsOut


class ResolveIn(ApiModel):
    resolution: Literal["Resolved", "Dismissed"]
    note: Note | None = None


class FlagResultOut(ApiModel):
    flag: FlagRowOut


# --- admin AI settings and test box (spec 34) ----------------------------------------------------------------------

Style = Literal["Concise", "Balanced", "Detailed"]
Engine = Literal["Claude", "Gemini", "Rules"]
Topic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class AiFeatures(ApiModel):
    advisor: bool
    plan_suggestions: bool
    grade_insights: bool
    proactive_tips: bool
    advisor_assistant: bool


class AiSources(ApiModel):
    catalog: bool
    audits: bool
    grades: bool
    schedules: bool
    knowledge: bool


class AiGrounding(ApiModel):
    mode: Literal["strict", "flexible"]
    passages: Literal[3, 5, 8]


class AiSettingsOut(ApiModel):
    features: AiFeatures
    sources: AiSources
    style: Style
    blocked_topics: list[str]
    engine: Engine
    daily_limit: int
    daily_limit_advisor: int
    grounding: AiGrounding
    claude_available: bool
    gemini_available: bool
    knowledge_documents: int


class AiFeaturesPatch(ApiModel):
    advisor: bool = None
    plan_suggestions: bool = None
    grade_insights: bool = None
    proactive_tips: bool = None
    advisor_assistant: bool = None


class AiSourcesPatch(ApiModel):
    catalog: bool = None
    audits: bool = None
    grades: bool = None
    schedules: bool = None
    knowledge: bool = None


class AiGroundingPatch(ApiModel):
    mode: Literal["strict", "flexible"] = None
    passages: Literal[3, 5, 8] = None


class AiSettingsPatch(ApiModel):
    """Any subset of the settings; only the fields sent are applied and an explicit null is a 422."""
    features: AiFeaturesPatch = None
    sources: AiSourcesPatch = None
    style: Style = None
    blocked_topics: Annotated[list[Topic], Field(max_length=30)] = None
    engine: Engine = None
    daily_limit: Annotated[int, Field(ge=1, le=500)] = None
    daily_limit_advisor: Annotated[int, Field(ge=1, le=500)] = None
    grounding: AiGroundingPatch = None


class AiTestIn(ApiModel):
    question: Question
    student_id: int  # a student's user id (the /admin/users row id)
    ask_as: Literal["student", "advisor"] = "student"  # spec 40: the advisor assistant about this student
    settings: AiSettingsPatch = AiSettingsPatch()


class AiTestOut(ApiModel):
    engine: Engine
    advisor_on: bool
    reply: MessageOut
