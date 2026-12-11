"""Early alerts (spec 41): /advisor/alerts and the alerts on the advisor dashboard, student record and student
dashboard."""
from datetime import datetime
from typing import Literal

from pydantic import ConfigDict, Field

from schemas.base import ApiModel

AlertStatus = Literal["open", "acknowledged", "resolved"]
Resolution = Literal["talked", "data_wrong", "other"]


class AlertCourse(ApiModel):
    id: int
    code: str


class AlertOut(ApiModel):
    id: int
    student_id: int
    student_name: str
    initials: str
    kind: str
    label: str
    level: Literal["High", "Medium"]
    message: str
    course: AlertCourse | None
    status: AlertStatus
    created_at: datetime
    escalated_at: datetime | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    resolution: str | None
    resolution_label: str | None


class AlertCounts(ApiModel):
    open: int
    acknowledged: int


class AlertsOut(ApiModel):
    alerts: list[AlertOut]
    counts: AlertCounts


class StudentAlertOut(ApiModel):
    id: int
    tone: Literal["pink", "amber"]
    text: str


class _StrictIn(ApiModel):
    model_config = ConfigDict(extra="forbid")


class AcknowledgeIn(_StrictIn):
    note: str | None = Field(default=None, max_length=500)


class ResolveIn(_StrictIn):
    resolution: Resolution


class EvaluateOut(ApiModel):
    created: int
    escalated: int
    resolved: int
    notified: int
