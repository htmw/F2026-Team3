"""Early alerts (spec 41): the advisor's alerts with acknowledge / resolve, and the admin's "check now"."""
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from core.deps import get_current_advisor, require_role
from database import get_db
from models import Advisor, User
from schemas.alerts import AcknowledgeIn, AlertOut, AlertsOut, EvaluateOut, ResolveIn
from services.audit import request_ip
from services.early_alerts import service as early_alerts

router = APIRouter(prefix="/api/v1", tags=["Early alerts"])


@router.get("/advisor/alerts", response_model=AlertsOut)
def list_alerts(status: Literal["open", "acknowledged", "resolved", "all"] = "open", student_id: int | None = Query(None, alias="studentId"),
                advisor: Advisor = Depends(get_current_advisor), db: Session = Depends(get_db)):
    return early_alerts.list_for(db, advisor, status, student_id)


@router.post("/advisor/alerts/{alert_id}/acknowledge", response_model=AlertOut)
def acknowledge(alert_id: int, request: Request, body: AcknowledgeIn | None = None,
                advisor: Advisor = Depends(get_current_advisor), db: Session = Depends(get_db)):
    return early_alerts.acknowledge(db, advisor, alert_id, body.note if body else None, ip=request_ip(request))


@router.post("/advisor/alerts/{alert_id}/resolve", response_model=AlertOut)
def resolve(alert_id: int, body: ResolveIn, request: Request, advisor: Advisor = Depends(get_current_advisor),
            db: Session = Depends(get_db)):
    return early_alerts.resolve(db, advisor, alert_id, body.resolution, ip=request_ip(request))


@router.post("/admin/alerts/evaluate", response_model=EvaluateOut)
def evaluate(request: Request, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    return early_alerts.evaluate_now(db, user, ip=request_ip(request))
