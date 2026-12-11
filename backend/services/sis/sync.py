"""SIS / LMS sync (spec 41 Phase B). start() records a run (one at a time per integration: the integration row is
locked while checking); run() fetches everything from the provider first, then writes it record by record (a
savepoint each, so one bad record is skipped, not the run), stores the counts, audits integration.sync and
re-checks early alerts for the students it touched. A provider error writes nothing."""
import logging
from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.errors import ApiError, conflict, not_found
from core.security import decrypt
from core.time import now
from database import SessionLocal
from models import (Assignment, AssignmentSubmission, Course, CourseSection, Enrollment, ExternalId, Integration,
                    Student, SyncRun, Term, User)
from services import audit, integrations
from services.academics import POINTS
from services.sis.base import Batch, ConnectorError
from services.sis.providers import canvas, demo, oneroster

logger = logging.getLogger("acadmate.sis")

KINDS = {"sis": "sis", "lms": "lms"}  # integration id -> what it may write
PROVIDERS = {  # provider -> (connector class, integration ids it serves, label)
    "demo": (demo.DemoConnector, ("sis", "lms"), demo.NAME),
    "canvas": (canvas.CanvasConnector, ("lms",), canvas.NAME),
    "oneroster": (oneroster.OneRosterConnector, ("sis",), oneroster.NAME),
}
SECRETS = ("token", "clientSecret")
STALE = timedelta(hours=1)  # a run still "running" after this crashed; it no longer blocks a new one
MAX_SKIPPED = 100
SCHEDULES = ("hourly", "daily", "manual")
DAILY_HOUR = 6


def build(integration_id: str, config: dict):
    """The connector for a saved (encrypted) or just-entered (plain) config."""
    provider = config.get("provider")
    if provider not in PROVIDERS or integration_id not in PROVIDERS[provider][1]:
        raise ConnectorError("Choose one of the listed providers.")
    plain = {k: (decrypt(v) if k in SECRETS and v and config.get("encrypted") else v) for k, v in config.items()}
    return PROVIDERS[provider][0](KINDS[integration_id], plain)


def provider_label(config: dict | None) -> str | None:
    provider = (config or {}).get("provider")
    return PROVIDERS[provider][2] if provider in PROVIDERS else None


# --- runs -------------------------------------------------------------------------------------------------------

def running(db: Session, integration_id: str) -> SyncRun | None:
    return (db.query(SyncRun)
            .filter(SyncRun.integration_id == integration_id, SyncRun.status == "running",
                    SyncRun.started_at >= now() - STALE)
            .order_by(SyncRun.id.desc()).first())


def start(db: Session, integration_id: str, actor: User | None, trigger: str = "manual") -> SyncRun:
    """Creates the run, or 409 SYNC_RUNNING while another one is going. Commits."""
    row = db.query(Integration).filter(Integration.id == integration_id).with_for_update().one_or_none()
    if row is None or not row.enabled:
        raise conflict(f"Connect {integrations.CARDS[integration_id][0]} first.")
    if running(db, integration_id) is not None:
        db.rollback()
        raise ApiError(409, "SYNC_RUNNING", "A sync is already running. Try again when it finishes.")
    stale = db.query(SyncRun).filter(SyncRun.integration_id == integration_id, SyncRun.status == "running")
    for old in stale:
        old.status, old.error, old.finished_at = "failed", "Stopped without finishing.", now()
    run = SyncRun(integration_id=integration_id, status="running", trigger=trigger,
                  actor_id=actor.user_id if actor else None, started_at=now(), counts={}, skipped=[])
    db.add(run)
    db.commit()
    return run


def run(run_id: int) -> None:
    """Runs a started sync in its own session (a background task or the scheduler)."""
    with SessionLocal() as db:
        execute(db, run_id)


def execute(db: Session, run_id: int) -> SyncRun:
    run_row = db.get(SyncRun, run_id)
    integration = db.get(Integration, run_row.integration_id)
    actor = db.get(User, run_row.actor_id) if run_row.actor_id else None
    name = integrations.CARDS[integration.id][0]
    terms = [t.name for t in db.query(Term).order_by(Term.start_date)]
    try:
        batch = build(integration.id, integration.config or {}).fetch(terms, (integration.config or {}).get("cursor"))
    except ConnectorError as err:
        return _fail(db, run_row, integration, actor, str(err))
    except Exception as err:  # a provider sent something unexpected: report it, never crash the worker
        logger.exception("Sync %s failed", integration.id)
        return _fail(db, run_row, integration, actor, f"Unexpected answer from the provider ({err.__class__.__name__}).")

    writer = _Writer(db, integration.config.get("provider"), KINDS[integration.id])
    writer.apply(batch)
    counts, skipped = writer.counts, writer.skipped[:MAX_SKIPPED]
    run_row.counts, run_row.skipped = counts, skipped
    run_row.status, run_row.finished_at = ("partial" if skipped else "succeeded"), now()
    config = dict(integration.config or {})
    if batch.cursor:
        config["cursor"] = batch.cursor
    integration.config, integration.last_sync_at, integration.last_error = config, now(), None
    summary = (f"Synced {counts['sections']} course{'' if counts['sections'] == 1 else 's'}, "
               f"{counts['enrollments']} enrollments, {counts['grades']} grades, {counts['submissions']} submissions, "
               f"{counts['attendance']} attendance records")
    integrations.event(db, integration.id, summary)
    if skipped:
        integrations.event(db, integration.id, f"Skipped {len(writer.skipped)} record{'' if len(writer.skipped) == 1 else 's'}"
                                               " (see Unmatched records)")
    audit.record(db, actor, "integration.sync", f"Synced {name}", ("integration", integration.id),
                 {"run": [None, run_row.id]})
    db.commit()

    from services.ai import recommend
    from services.early_alerts import service as early_alerts  # imported here: it imports the advisor modules
    recommend._cache.clear()
    if writer.touched:
        try:
            early_alerts.snapshot(db, student_ids=sorted(writer.touched))
            db.commit()
            early_alerts.evaluate(db, student_ids=sorted(writer.touched))
        except Exception:
            db.rollback()
            logger.exception("Early alerts failed after a sync")
    return run_row


def _fail(db: Session, run_row: SyncRun, integration: Integration, actor: User | None, message: str) -> SyncRun:
    db.rollback()
    run_row.status, run_row.error, run_row.finished_at = "failed", message[:500], now()
    integration.last_error = message[:500]
    integrations.event(db, integration.id, f"Sync failed: {message}")
    audit.record(db, actor, "integration.sync", f"Sync of {integrations.CARDS[integration.id][0]} failed",
                 ("integration", integration.id), result="failed", error=message)
    db.commit()
    return run_row


def runs(db: Session, integration_id: str, limit: int = 10) -> list[dict]:
    """The newest runs of an integration (the admin's run history)."""
    if integration_id not in integrations.SYNCED:
        raise not_found("Integration")
    rows = (db.query(SyncRun).filter(SyncRun.integration_id == integration_id)
            .order_by(SyncRun.id.desc()).limit(max(1, min(limit, 20))))
    return [run_out(row) for row in rows]


def run_out(row: SyncRun) -> dict:
    return {"id": row.id, "status": row.status, "trigger": row.trigger, "counts": row.counts or {},
            "skippedCount": len(row.skipped or []), "startedAt": row.started_at, "finishedAt": row.finished_at,
            "error": row.error}


def latest(db: Session, integration_id: str) -> SyncRun | None:
    return db.query(SyncRun).filter(SyncRun.integration_id == integration_id).order_by(SyncRun.id.desc()).first()


def skipped(db: Session, run_id: int) -> list[dict]:
    row = db.get(SyncRun, run_id)
    if row is None:
        raise not_found("Sync run")
    return list(row.skipped or [])


# --- writing ----------------------------------------------------------------------------------------------------

class _Skip(Exception):
    pass


class _Quiet(_Skip):
    """A record whose parent (course or assignment) was already skipped: not listed again."""


class _Writer:
    """Maps a fetched batch onto Acadmate's tables. Sync never creates users, courses or terms."""

    def __init__(self, db: Session, provider: str, kind: str):
        self.db, self.provider, self.kind = db, provider, kind
        self.counts = {"sections": 0, "enrollments": 0, "grades": 0, "assignments": 0, "submissions": 0, "attendance": 0,
                       "created": 0, "updated": 0}
        self.skipped: list[dict] = []
        self._reasons: set[str] = set()
        self.touched: set[int] = set()
        self.courses = {c.course_code.upper(): c for c in db.query(Course)}
        self.terms = {t.name: t for t in db.query(Term)}
        self.sections: dict[str, CourseSection] = {}  # external course id -> section
        self.assignments: dict[str, Assignment] = {}
        self._students: dict[str, Student | None] = {}

    def _skip(self, record: str, reason: str) -> None:
        if reason not in self._reasons:  # one line per problem (an unknown student shows up in several lists)
            self._reasons.add(reason)
            self.skipped.append({"record": record[:120], "reason": reason[:200]})

    def _each(self, rows, handler) -> None:
        for row in rows:
            try:
                with self.db.begin_nested():
                    handler(row)
            except _Quiet:
                continue
            except _Skip as reason:
                self._skip(getattr(row, "email", "") or getattr(row, "code", "") or getattr(row, "external_id", ""),
                           str(reason))

    def apply(self, batch: Batch) -> None:
        self._each(batch.courses, self._course)
        self._each(batch.enrollments, self._enrollment)
        self._each(batch.attendance, self._attendance)
        if self.kind == "lms":
            self._each(batch.assignments, self._assignment)
            self._each(batch.submissions, self._submission)

    def _count(self, created: bool) -> None:
        self.counts["created" if created else "updated"] += 1

    # lookups ------------------------------------------------------------------------------------------------------

    def _external(self, kind: str, external_id: str) -> int | None:
        row = (self.db.query(ExternalId.local_id)
               .filter_by(provider=self.provider, kind=kind, external_id=external_id).one_or_none())
        return row[0] if row else None

    def _link(self, kind: str, external_id: str, local_id: int) -> None:
        row = self.db.query(ExternalId).filter_by(provider=self.provider, kind=kind, external_id=external_id).one_or_none()
        if row is None:
            self.db.add(ExternalId(provider=self.provider, kind=kind, external_id=external_id, local_id=local_id))
        else:
            row.local_id = local_id

    def _student(self, email: str) -> Student:
        key = (email or "").strip().lower()
        if key not in self._students:
            self._students[key] = (self.db.query(Student).join(User, User.user_id == Student.user_id)
                                   .filter(func.lower(User.email) == key).one_or_none()) if key else None
        student = self._students[key]
        if student is None:
            raise _Skip(f"No Acadmate account for {email or 'a record without an email'}")
        self.touched.add(student.student_id)
        return student

    def _section(self, course_ext: str) -> CourseSection:
        section = self.sections.get(course_ext)
        if section is None:
            raise _Quiet()
        return section

    def _enrollment_for(self, student: Student, section: CourseSection) -> Enrollment | None:
        term = self.db.get(Term, section.term_id)
        return (self.db.query(Enrollment)
                .filter(Enrollment.student_id == student.student_id, Enrollment.course_id == section.course_id,
                        Enrollment.term == term.name)
                .order_by(Enrollment.enrollment_id).first())

    # records ------------------------------------------------------------------------------------------------------

    def _course(self, row) -> None:
        if not row.code:
            raise _Skip(f"No course code in {row.name or row.external_id}")
        course = self.courses.get(row.code.upper())
        if course is None:
            raise _Skip(f"Course {row.code} isn't in the catalog")
        term = self.terms.get(row.term)
        if term is None:
            raise _Skip(f"Term {row.term} isn't in Acadmate")
        local = self._external("section", row.external_id)
        section = self.db.get(CourseSection, local) if local else None
        if section is None:
            section = (self.db.query(CourseSection).filter(CourseSection.course_id == course.course_id,
                                                           CourseSection.term_id == term.id)
                       .order_by(CourseSection.id).first())
        self._count(section is None)
        if section is None:
            section = CourseSection(course_id=course.course_id, term_id=term.id, source=self.kind)
            self.db.add(section)
            self.db.flush()
        if row.site_url and section.site_url != row.site_url:
            section.site_url = row.site_url
        self._link("section", row.external_id, section.id)
        self.sections[row.external_id] = section
        self.counts["sections"] += 1

    def _enrollment(self, row) -> None:
        section = self._section(row.course)
        student = self._student(row.email)
        enrollment = self._enrollment_for(student, section)
        self._count(enrollment is None)
        if enrollment is None:
            term = self.db.get(Term, section.term_id)
            enrollment = Enrollment(student_id=student.student_id, course_id=section.course_id, term=term.name,
                                    status="in_progress", section_id=section.id, source=self.kind)
            self.db.add(enrollment)
        if enrollment.section_id is None:
            enrollment.section_id = section.id
        if row.status == "withdrawn":
            enrollment.status = "withdrawn"
        if row.grade:
            grade = row.grade.upper()
            if grade not in POINTS:
                raise _Skip(f"Unknown grade {row.grade} for {row.email}")
            enrollment.status = "failed" if grade == "F" else "completed"
            enrollment.grade, enrollment.grade_points = grade, POINTS[grade]
            self.counts["grades"] += 1
        if row.score is not None:
            enrollment.lms_score = max(0.0, min(float(row.score), 999.0))
            self.counts["grades"] += 1
        self.db.flush()
        self._link("enrollment", f"{row.course}:{row.email.lower()}", enrollment.enrollment_id)
        self.counts["enrollments"] += 1

    def _attendance(self, row) -> None:
        section = self._section(row.course)
        student = self._student(row.email)
        enrollment = self._enrollment_for(student, section)
        if enrollment is None:
            raise _Skip(f"{row.email} isn't enrolled in this course")
        if row.held < 0 or row.absences < 0 or row.absences > row.held:
            raise _Skip(f"Attendance for {row.email} doesn't add up")
        enrollment.sessions_held, enrollment.absences = int(row.held), int(row.absences)
        self.counts["attendance"] += 1

    def _assignment(self, row) -> None:
        section = self._section(row.course)
        if row.due_at is None:
            raise _Skip(f"{row.title} has no due date")
        local = self._external("assignment", row.external_id)
        item = self.db.get(Assignment, local) if local else None
        self._count(item is None)
        if item is None:
            item = Assignment(section_id=section.id, type="Individual", default_steps=[], source=self.kind,
                              title=row.title[:120], due_at=row.due_at, weight_text="—")
            self.db.add(item)
        item.title, item.due_at = row.title[:120], row.due_at
        item.weight_text = f"{row.points:g} pts"[:20] if row.points else "—"
        self.db.flush()
        self._link("assignment", row.external_id, item.id)
        self.assignments[row.external_id] = item
        self.counts["assignments"] += 1

    def _submission(self, row) -> None:
        item = self.assignments.get(row.assignment)
        if item is None:
            raise _Quiet()
        student = self._student(row.email)
        sub = (self.db.query(AssignmentSubmission)
               .filter_by(assignment_id=item.id, student_id=student.student_id).one_or_none())
        self._count(sub is None)
        if sub is None:
            sub = AssignmentSubmission(assignment_id=item.id, student_id=student.student_id, status="todo", steps_done=[])
            self.db.add(sub)
        if row.submitted_at is not None and sub.status in ("todo", "in_progress"):
            sub.status, sub.submitted_at = "submitted", row.submitted_at
        if row.score is not None:
            sub.score, sub.status = row.score, "graded"
        sub.lms_missing = bool(row.missing)
        self.counts["submissions"] += 1


# --- schedule ---------------------------------------------------------------------------------------------------

def due(db: Session, integration: Integration, at=None) -> bool:
    """Whether the scheduler should run this integration now (school time)."""
    from core.time import local_zone

    at = at or now()
    schedule = (integration.config or {}).get("schedule", "manual")
    if not integration.enabled or schedule == "manual":
        return False
    last = (db.query(func.max(SyncRun.started_at)).filter(SyncRun.integration_id == integration.id).scalar())
    if schedule == "hourly":
        return last is None or at - last >= timedelta(minutes=60)
    local = at.astimezone(local_zone())
    if local.hour < DAILY_HOUR:
        return False
    return last is None or last.astimezone(local_zone()).date() < local.date()
