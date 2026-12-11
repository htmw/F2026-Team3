"""Assessment identities and append-only schedule versions; no automatic coverage."""
import math
from sqlalchemy import inspect, select

from core.errors import conflict
from core.time import now
from models import Integration
from risk_mvp.models import Offering, Assessment, AssessmentVersion, Submission
from services import audit, imports, integrations
from services.submission_imports import _integer, _timestamp

HEADER = ["offering_id", "assessment_id", "label", "kind", "version", "due_at", "max_score", "known_at"]


def _row(db, row, line):
    oid = _integer(row["offering_id"], "offering_id")
    offering = db.scalar(select(Offering).where(Offering.id == oid).with_for_update())
    if offering is None:
        raise imports.Skip("Unknown dated course offering")
    label, kind = row["label"], row["kind"]
    if not label or len(label) > 100 or any(ord(c) < 32 for c in label):
        raise imports.Skip("label must contain 1 to 100 characters without control characters")
    if kind not in ("TMA", "CMA", "Exam"):
        raise imports.Skip("kind must be TMA, CMA or Exam using the agreed synthetic assessment semantics")
    version = _integer(row["version"], "version")
    due, known = _timestamp(row["due_at"], "due_at"), _timestamp(row["known_at"], "known_at")
    if known < offering.known_at:
        raise imports.Skip("known_at cannot precede offering availability")
    try:
        maximum = float(row["max_score"])
    except ValueError:
        raise imports.Skip("max_score must be a positive finite number") from None
    if not math.isfinite(maximum) or maximum <= 0:
        raise imports.Skip("max_score must be a positive finite number")
    assessment = None
    if row["assessment_id"]:
        aid = _integer(row["assessment_id"], "assessment_id")
        assessment = db.get(Assessment, aid)
        if assessment is None or assessment.offering_id != oid:
            raise imports.Skip("assessment_id must identify an existing assessment in this offering; leave it blank for a new assessment")
        if (assessment.label, assessment.kind) != (label, kind):
            raise imports.Skip("Existing assessment label and kind cannot be changed by a schedule version")
    else:
        matches = db.scalars(select(Assessment).where(Assessment.offering_id == oid, Assessment.label == label)).all()
        if len(matches) > 1:
            raise imports.Skip("This offering has duplicate labels; supply the existing assessment_id")
        assessment = matches[0] if matches else None
        if assessment is not None and assessment.kind != kind:
            raise imports.Skip("Existing assessment kind cannot be changed")
    values = dict(version=version, due_at=due, max_score=maximum, known_at=known)
    if assessment is not None:
        versions = db.scalars(select(AssessmentVersion).where(AssessmentVersion.assessment_id == assessment.id)
            .order_by(AssessmentVersion.version.desc())).all()
        existing = next((v for v in versions if v.version == version), None)
        if existing is not None:
            if any(getattr(existing, k) != v for k, v in values.items()):
                raise imports.Skip("This schedule version already exists with different values; append a new version")
            return False, dict(line=line, assessment_id=assessment.id, offering_id=oid, label=label, version=version)
    else:
        versions = []
    if version != (versions[0].version + 1 if versions else 1):
        raise imports.Skip("Schedule versions must start at 1 and increase without gaps")
    if versions and known <= versions[0].known_at:
        raise imports.Skip("A new schedule version must have a strictly later known_at")
    if assessment is not None:
        # Keep descriptive released-score evidence coherent with the revised maximum.
        latest = {}
        for submission in db.scalars(select(Submission).where(Submission.assessment_id == assessment.id,
                Submission.known_at <= known).order_by(Submission.known_at, Submission.version)):
            latest[submission.enrollment_id] = submission
        if any(s.score is not None and s.score > maximum for s in latest.values()):
            raise imports.Skip("max_score is below a known submission score; reconcile submission versions first")
    if assessment is None:
        assessment = Assessment(offering_id=oid, label=label, kind=kind)
        db.add(assessment); db.flush()
    db.add(AssessmentVersion(assessment_id=assessment.id, **values))
    return True, dict(line=line, assessment_id=assessment.id, offering_id=oid, label=label, version=version)


def run(db, admin, text, source_rows=None, ip=None):
    integration = db.get(Integration, "csv")
    if integration is None or not integration.enabled:
        raise conflict("Connect CSV data import first.")
    required = {m.__tablename__ for m in (Offering, Assessment, AssessmentVersion, Submission)}
    if not required.issubset(inspect(db.connection()).get_table_names()):
        raise conflict("Assessment schedule storage is not installed. No tables were created.")
    _, rows = imports._parse("schedules", text)
    if source_rows is not None:
        if len(source_rows) != len(rows):
            raise imports.bad_request("The workbook rows could not be reconciled.")
        rows = [(number, row) for number, (_, row) in zip(source_rows, rows)]
    created = unchanged = 0
    skipped, assessments = [], []
    for line, row in rows:
        try:
            if row is None:
                raise imports.Skip("Too many columns")
            with db.begin_nested():
                added, identity = _row(db, row, line)
            created += int(added); unchanged += int(not added)
            assessments.append(identity)
        except imports.Skip as exc:
            skipped.append({"line":line, "reason":str(exc)})
    message = f"Imported {created} schedule version{'s' if created != 1 else ''}; {unchanged} unchanged"
    audit.record(db, admin, "import.schedules", message, ("import", "schedules"),
        {"created":created, "unchanged":unchanged, "skipped":len(skipped)}, ip=ip)
    integration.config = {**(integration.config or {}), "latestImportKind":"schedules"}
    integration.last_sync_at, integration.last_error = now(), None
    integrations.event(db, "csv", message)
    db.commit()
    return {"created":created, "unchanged":unchanged, "skipped":skipped, "message":message, "assessments":assessments}
