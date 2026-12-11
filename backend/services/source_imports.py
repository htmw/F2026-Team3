"""Immutable synthetic LMS activity and explicitly attested source coverage imports."""
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from core.errors import bad_request, conflict
from core.time import now
from models import Enrollment, Integration
from risk_mvp.models import Activity, Coverage, Link, Offering
from services import audit, imports, integrations
from services.submission_imports import _integer, _timestamp

ACTIVITY_HEADER = ["enrollment_id", "source_event_id", "occurred_at", "known_at", "count", "event_type"]
COVERAGE_HEADER = ["enrollment_id", "source", "starts_at", "through_at", "known_at", "complete", "evidence_reference"]


def _link(db, row):
    eid = _integer(row["enrollment_id"], "enrollment_id")
    link = db.scalar(select(Link).where(Link.enrollment_id == eid).with_for_update())
    enrollment = db.execute(select(Enrollment.course_id, Enrollment.term).where(Enrollment.enrollment_id == eid)).first()
    if link is None or enrollment is None:
        raise imports.Skip("Enrollment needs an existing dated offering link")
    offering = db.get(Offering, link.offering_id)
    if offering is None or (offering.course_id, offering.term) != (enrollment.course_id, enrollment.term):
        raise imports.Skip("Enrollment and course offering do not match")
    return eid, link, offering


def _activity(db, row):
    eid, link, offering = _link(db, row)
    event_id = row["source_event_id"]
    if not event_id or len(event_id) > 100 or any(ord(c) < 32 for c in event_id):
        raise imports.Skip("source_event_id must contain 1 to 100 characters without control characters")
    occurred = _timestamp(row["occurred_at"], "occurred_at")
    known = _timestamp(row["known_at"], "known_at")
    if known < max(occurred, link.known_at, offering.known_at):
        raise imports.Skip("known_at must not precede the event or offering/enrollment availability")
    if occurred < max(offering.starts_at, link.registered_at):
        raise imports.Skip("Activity precedes course start or registration")
    raw = row["count"]
    if not raw.isascii() or not raw.isdigit() or len(raw) > 10 or int(raw) > 2147483647:
        raise imports.Skip("count must be a nonnegative whole number within integer limits")
    if row["event_type"] != "synthetic_resource_interaction":
        raise imports.Skip("Only synthetic_resource_interaction is supported; other LMS events are not equivalent model inputs")
    values = dict(enrollment_id=eid, source_event_id=event_id, occurred_at=occurred, known_at=known,
                  count=int(raw), event_type=row["event_type"])
    existing = db.scalar(select(Activity).where(Activity.source_event_id == event_id))
    if existing is not None:
        if any(getattr(existing, k) != v for k, v in values.items()):
            raise imports.Skip("This source_event_id already exists with different values; existing events cannot be overwritten")
        return False
    db.add(Activity(**values))
    return True


def _coverage(db, row):
    eid, link, offering = _link(db, row)
    source = row["source"]
    if source not in ("activity", "submissions", "schedule"):
        raise imports.Skip("source must be activity, submissions or schedule")
    start = _timestamp(row["starts_at"], "starts_at")
    through = _timestamp(row["through_at"], "through_at")
    known = _timestamp(row["known_at"], "known_at")
    if through < start or known < max(through, link.known_at, offering.known_at):
        raise imports.Skip("Coverage requires starts_at <= through_at <= known_at and an available offering/enrollment")
    if row["complete"] not in ("true", "false"):
        raise imports.Skip("complete must be text true or false")
    evidence = row["evidence_reference"]
    if not evidence or len(evidence) > 200 or any(ord(c) < 32 for c in evidence):
        raise imports.Skip("A source evidence_reference of 1 to 200 characters is required")
    values = dict(enrollment_id=eid, source=source, starts_at=start, through_at=through,
                  known_at=known, complete=row["complete"] == "true")
    latest = db.scalar(select(Coverage).where(Coverage.enrollment_id == eid, Coverage.source == source)
                       .order_by(Coverage.known_at.desc(), Coverage.id.desc()))
    existing = db.scalar(select(Coverage).where(Coverage.enrollment_id == eid, Coverage.source == source,
                                                Coverage.known_at == known))
    if existing is not None:
        if any(getattr(existing, k) != v for k, v in values.items()):
            raise imports.Skip("This coverage version already exists with different values; append a later known_at correction")
        return False
    if latest is not None and known <= latest.known_at:
        raise imports.Skip("A coverage correction must have a later known_at; earlier history cannot be backfilled")
    db.add(Coverage(**values))
    return True


def run(db, admin, kind, text, source_rows=None, ip=None, confirmed=False):
    if kind not in ("activity", "coverage"):
        raise bad_request("Choose activity or coverage.")
    if kind == "coverage" and not confirmed:
        raise bad_request("Confirm that you checked source completeness and the evidence references. An uploaded file alone does not prove coverage.")
    integration = db.get(Integration, "csv")
    if integration is None or not integration.enabled:
        raise conflict("Connect CSV data import first.")
    model = Activity if kind == "activity" else Coverage
    required = {m.__tablename__ for m in (Link, Offering, model)}
    if not required.issubset(inspect(db.connection()).get_table_names()):
        raise conflict("Source storage is not installed in this database. No tables were created.")
    _, rows = imports._parse(kind, text)
    if source_rows is not None:
        if len(source_rows) != len(rows):
            raise bad_request("The workbook rows could not be reconciled.")
        rows = [(number, row) for number, (_, row) in zip(source_rows, rows)]
    created = unchanged = 0
    skipped = []
    references = set()
    for line, row in rows:
        try:
            if row is None:
                raise imports.Skip("Too many columns")
            with db.begin_nested():
                added = (_activity if kind == "activity" else _coverage)(db, row)
            created += int(added)
            unchanged += int(not added)
            if kind == "coverage":
                references.add(row["evidence_reference"])
        except imports.Skip as exc:
            skipped.append({"line": line, "reason": str(exc)})
        except IntegrityError:
            skipped.append({"line": line, "reason": "A record conflicts with a concurrent import. Re-upload to reconcile it."})
    message = f"Imported {created} {kind} records; {unchanged} unchanged"
    changes = {"created": created, "unchanged": unchanged, "skipped": len(skipped)}
    if kind == "coverage":
        changes.update(confirmed=True, evidence_references=sorted(references))
    audit.record(db, admin, "import." + kind, message, ("import", kind), changes, ip=ip)
    integration.config = {**(integration.config or {}), "latestImportKind": kind}
    integration.last_sync_at, integration.last_error = now(), None
    integrations.event(db, "csv", message)
    db.commit()
    return {"created": created, "unchanged": unchanged, "skipped": skipped, "message": message}
