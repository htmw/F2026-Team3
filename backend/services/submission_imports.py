"""Append-only submission ingestion into existing risk sidecar tables."""
from datetime import datetime, timezone
import math

from sqlalchemy import inspect, select

from core.errors import conflict
from core.time import now
from models import Enrollment
from risk_mvp.models import Assessment, AssessmentVersion, Link, Offering, Submission
from services import audit, integrations, imports

HEADER = ["enrollment_id", "assessment_id", "version", "submitted_at", "known_at",
          "grade_available_at", "score", "status", "is_banked"]


def _integer(value, name):
    if not value.isascii() or not value.isdigit() or len(value) > 10 or not 1 <= int(value) <= 2147483647:
        raise imports.Skip(f"{name} must be a positive integer")
    return int(value)


def _timestamp(value, name):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError()
        return result.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise imports.Skip(f"{name} must be an ISO 8601 timestamp with a timezone") from None


def _row(db, row):
    eid = _integer(row["enrollment_id"], "enrollment_id")
    aid = _integer(row["assessment_id"], "assessment_id")
    version = _integer(row["version"], "version")
    # Serialize version checks for this enrollment without modifying the link.
    link = db.scalar(select(Link).where(Link.enrollment_id == eid).with_for_update())
    enrollment = db.execute(select(Enrollment.course_id, Enrollment.term).where(Enrollment.enrollment_id == eid)).first()
    if link is None or enrollment is None:
        raise imports.Skip("Enrollment needs an existing dated offering link")
    offering = db.get(Offering, link.offering_id)
    assessment = db.get(Assessment, aid)
    if assessment is None or assessment.offering_id != link.offering_id or offering.course_id != enrollment.course_id or offering.term != enrollment.term:
        raise imports.Skip("Assessment and enrollment must belong to the same course offering")
    submitted = _timestamp(row["submitted_at"], "submitted_at")
    known = _timestamp(row["known_at"], "known_at")
    released = _timestamp(row["grade_available_at"], "grade_available_at") if row["grade_available_at"] else None
    if known < submitted or known < max(link.known_at, offering.known_at):
        raise imports.Skip("known_at must not precede submission or offering/enrollment availability")
    if row["is_banked"].lower() not in ("true", "false"):
        raise imports.Skip("is_banked must be true or false")
    banked = row["is_banked"].lower() == "true"
    if not banked and submitted < max(link.registered_at, offering.starts_at):
        raise imports.Skip("Submission precedes registration or course start")
    status = row["status"].lower()
    if status not in ("submitted", "graded"):
        raise imports.Skip("status must be submitted or graded; missing work is not a submission")
    definition = db.scalar(select(AssessmentVersion).where(AssessmentVersion.assessment_id == aid,
        AssessmentVersion.known_at <= known).order_by(AssessmentVersion.known_at.desc(), AssessmentVersion.version.desc()))
    if definition is None:
        raise imports.Skip("No assessment definition was available at known_at")
    score = None
    if row["score"]:
        try:
            score = float(row["score"])
        except ValueError:
            raise imports.Skip("score must be a finite number") from None
        if not math.isfinite(score) or not 0 <= score <= definition.max_score:
            raise imports.Skip("score must be between zero and the assessment maximum")
    if status == "submitted" and (score is not None or released is not None):
        raise imports.Skip("Use graded status for a released score; leave score and grade_available_at blank for submitted")
    if status == "graded" and (score is None or released is None):
        raise imports.Skip("A graded submission requires score and grade_available_at")
    if released is not None and not submitted <= released <= known:
        raise imports.Skip("grade_available_at must be between submitted_at and known_at")
    values = dict(enrollment_id=eid, assessment_id=aid, version=version, submitted_at=submitted,
        known_at=known, grade_available_at=released, score=score, status=status, is_banked=banked)
    previous = db.scalars(select(Submission).where(Submission.enrollment_id == eid, Submission.assessment_id == aid)
        .order_by(Submission.version.desc())).all()
    existing = next((r for r in previous if r.version == version), None)
    if existing:
        if any(getattr(existing, key) != value for key, value in values.items()):
            raise imports.Skip("This version already exists with different values; append a new version")
        return False
    if version != (previous[0].version + 1 if previous else 1):
        raise imports.Skip("Versions must start at 1 and increase without gaps")
    if previous and (known <= previous[0].known_at or submitted < previous[0].submitted_at):
        raise imports.Skip("A new version must have a later known_at and must not move submitted_at backward")
    db.add(Submission(**values))
    return True


def run(db, admin, text, source_rows=None, ip=None):
    integration = db.get(imports.Integration, "csv")
    if integration is None or not integration.enabled:
        raise conflict("Connect CSV data import first.")
    required = [m.__tablename__ for m in (Offering, Link, Assessment, AssessmentVersion, Submission)]
    if not set(required).issubset(inspect(db.connection()).get_table_names()):
        raise conflict("Submission storage is not installed in this database. No tables were created.")
    _, rows = imports._parse("submissions", text)
    if source_rows is not None:
        if len(source_rows) != len(rows):
            raise imports.bad_request("The workbook rows could not be reconciled.")
        rows = [(n, row) for n, (_, row) in zip(source_rows, rows)]
    created = unchanged = 0
    skipped = []
    for line, row in rows:
        try:
            if row is None:
                raise imports.Skip("Too many columns")
            with db.begin_nested():
                inserted = _row(db, row)
            if inserted:
                created += 1
            else:
                unchanged += 1
        except imports.Skip as exc:
            skipped.append({"line": line, "reason": str(exc)})
    message = f"Imported {created} submission versions; {unchanged} unchanged"
    audit.record(db, admin, "import.submissions", message, ("import", "submissions"),
                 {"created": created, "unchanged": unchanged, "skipped": len(skipped)}, ip=ip)
    integration.config = {**(integration.config or {}), "latestImportKind": "submissions"}
    integration.last_sync_at, integration.last_error = now(), None
    integrations.event(db, "csv", message)
    db.commit()
    return {"created": created, "unchanged": unchanged, "skipped": skipped, "message": message}
