from datetime import date, datetime
from typing import Literal

from pydantic import ConfigDict, Field, field_validator

from schemas.base import ApiModel


InterventionStatus = Literal["open", "in_progress", "done"]


class InterventionTitle(ApiModel):
    @field_validator('title', 'outcome', mode='before', check_fields=False)
    @classmethod
    def trim_title(cls, value):
        return value.strip() if isinstance(value, str) else value


class InterventionCreateIn(InterventionTitle):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    due_date: date | None = None


class InterventionPatchIn(InterventionTitle):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    due_date: date | None = None
    status: InterventionStatus | None = None
    outcome: str | None = Field(default=None, max_length=2000)


class InterventionOut(ApiModel):
    id: int
    student_id: int
    advisor_id: int | None
    title: str
    description: str | None
    due_date: date | None
    status: InterventionStatus
    outcome: str | None = None
    closed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class InterventionsOut(ApiModel):
    interventions: list[InterventionOut]

class StudentInterventionOut(ApiModel):
    """Shared support fields only; private notes and advisor identity are excluded."""
    id: int
    title: str
    description: str | None
    due_date: date | None
    status: InterventionStatus
    outcome: str | None = None
    closed_at: datetime | None = None


class StudentInterventionsOut(ApiModel):
    interventions: list[StudentInterventionOut]


class SupportDraftOut(ApiModel):
    title: str
    description: str
    rationale: str
    sources: list[str]
    requires_review: Literal[True] = True
    provider: Literal['Gemini'] = 'Gemini'


class SupportConcernIn(ApiModel):
    model_config = ConfigDict(extra='forbid')
    enrollment_id: int = Field(gt=0)
    kind: Literal['engagement_decline', 'missed_submissions', 'insufficient_data']
    cutoff: datetime

    @field_validator('cutoff')
    @classmethod
    def aware_cutoff(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('Review date must include a timezone.')
        return value


class SupportDraftIn(ApiModel):
    model_config = ConfigDict(extra='forbid')
    concern: SupportConcernIn | None = None
