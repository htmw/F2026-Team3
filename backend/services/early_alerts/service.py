"""Early alerts (spec 41): daily grade snapshots, the alert lifecycle (raise, escalate, auto-resolve, cool-down),
notifications and the advisor's acknowledge / resolve actions.

evaluate() runs from scripts/evaluate_alerts.py (daily), after CSV imports (spec 35) and after each SIS / LMS sync.
Emails carry no grades, scores or GPA (FERPA): only the student's name, the kind of alert and a link."""
import logging
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from core.config import settings as env
from core.errors import conflict, not_found
from core.time import local_zone, now, today
from models import (Advisor, AdvisorStudentAssignment, Course, Enrollment, GradeItem, GradeSnapshot, Student,
                    StudentAlert, User)
from services import advisees, audit, mailer, messages, preferences, settings
from services.catalog import current_term
from services.early_alerts import rules

logger = logging.getLogger("acadmate.alerts")

COOL_DOWN = timedelta(days=7)
DASHBOARD_LIMIT = 5
RECORD_CLOSED = 5
STUDENT_LIMIT = 2
RESOLUTIONS = ("talked", "data_wrong", "other")
RESOLUTION_LABELS = {"auto": "Cleared on its own", "talked": "Talked with the student", "data_wrong": "Data was wrong",
                     "other": "Resolved"}
UNRESOLVED = ("open", "acknowledged")


# --- snapshots --------------------------------------------------------------------------------------------------

def snapshot(db: Session, day: date | None = None, student_ids: list[int] | None = None) -> int:
    """Stores today's course score for every current-term enrollment in progress that has one. Upserts, so running it
    twice a day keeps the latest score. The caller commits."""
    day = day or today()
    term = current_term(db)
    if term is None:
        return 0
    query = db.query(Enrollment).filter(Enrollment.term == term.name, Enrollment.status == "in_progress")
    if student_ids is not None:
        if not student_ids:
            return 0
        query = query.filter(Enrollment.student_id.in_(student_ids))
    enrollments = query.all()
    if not enrollments:
        return 0
    items: dict[int, list[GradeItem]] = defaultdict(list)
    for item in db.query(GradeItem).filter(GradeItem.enrollment_id.in_([e.enrollment_id for e in enrollments])):
        items[item.enrollment_id].append(item)
    count = 0
    for enrollment in enrollments:
        score = rules.current_score(enrollment, items[enrollment.enrollment_id])
        if score is None:
            continue
        statement = insert(GradeSnapshot).values(enrollment_id=enrollment.enrollment_id, day=day, score=score)
        db.execute(statement.on_conflict_do_update(constraint="uq_grade_snapshots_enrollment_day",
                                                   set_={"score": statement.excluded.score}))
        count += 1
    return count


def prune_snapshots(db: Session, days: int = 180) -> int:
    cutoff = today() - timedelta(days=days)
    return db.query(GradeSnapshot).filter(GradeSnapshot.day < cutoff).delete(synchronize_session=False)


# --- evaluation -------------------------------------------------------------------------------------------------

def _first(user: User | None, student: Student) -> str:
    return (user.preferred_name or user.first_name) if user and (user.preferred_name or user.first_name) \
        else student.name.split()[0]


def _advisors(db: Session, student_ids: list[int]) -> tuple[dict[int, int], dict[int, User]]:
    """Student id -> advisor id, and advisor id -> the advisor's user."""
    rows = (db.query(AdvisorStudentAssignment.student_id, Advisor.advisor_id, User)
            .join(Advisor, Advisor.advisor_id == AdvisorStudentAssignment.advisor_id)
            .join(User, User.user_id == Advisor.user_id)
            .filter(AdvisorStudentAssignment.student_id.in_(student_ids)))
    by_student, users = {}, {}
    for student_id, advisor_id, user in rows:
        by_student[student_id] = advisor_id
        users[advisor_id] = user
    return by_student, users


def _helper(advisor: User | None) -> str:
    who = advisor.name if advisor is not None else "your advisor"
    return f"Need help? Message {who} or book a meeting."


def _students(db: Session, student_ids: list[int] | None) -> list[Student]:
    query = db.query(Student).join(User, User.user_id == Student.user_id).filter(User.is_active.is_(True))
    if student_ids is not None:
        query = query.filter(Student.student_id.in_(student_ids))
    return query.order_by(Student.student_id).all()


def _support_admins(db: Session) -> list[User]:
    return db.query(User).filter(User.role == "admin", User.is_support.is_(True), User.is_active.is_(True)).all()


def _label(alert: StudentAlert | rules.Condition, code: str | None) -> str:
    label = rules.LABELS.get(alert.kind, "Academic alert")
    return f"{label} in {code}" if code else label


def _notify(db: Session, cfg: dict, student: Student, student_user: User, alert: StudentAlert,
            advisor_user: User | None, escalated: bool, mails: list[mailer.Mail]) -> None:
    """In-app notices (and emails per the preferences) for a new or escalated alert. The caller commits."""
    code = (alert.details or {}).get("code")
    label = _label(alert, code)
    record_link = f"{env.FRONTEND_ORIGIN}/advisor/advisees/{student.student_id}"
    prefix = "Alert raised to High" if escalated else f"New {alert.level.lower()} alert"
    notice = f"{prefix} for {student.name}: {alert.message}"
    recipients = [advisor_user] if advisor_user is not None and advisor_user.is_active else _support_admins(db)
    for user in recipients:
        messages.notify(db, user.user_id, notice)
        if advisor_user is None or not cfg["emailAdvisors"]:
            continue
        if preferences.get(db, user).get("advisorNotify", {}).get("alerts", "instant") == "instant":
            mails.append(mailer.Mail(user.email, "New academic alert in Acadmate",
                                     f"A new academic alert needs your attention in Acadmate.\n\n"
                                     f"Student: {student.name}\nAlert: {label}\n\n"
                                     f"Open the student's record: {record_link}"))
    student_text = (alert.details or {}).get("studentText")
    if cfg["notifyStudents"] and student_text and alert.kind not in rules.ADVISOR_ONLY:
        messages.notify(db, student_user.user_id, student_text)
        if preferences.get(db, student_user).get("notify", {}).get("alerts", True):
            mails.append(mailer.Mail(student_user.email, "A note about your courses in Acadmate",
                                     "There's a new note about your courses in Acadmate.\n\n"
                                     f"Sign in to read it: {env.FRONTEND_ORIGIN}/student/messages"))
    alert.notified_at = now()


def evaluate(db: Session, *, student_ids: list[int] | None = None, day: date | None = None, notify: bool = True,
             commit: bool = True) -> dict:
    """Brings student_alerts in line with the rules for the given (else every active) students: raises new alerts,
    escalates Medium -> High, refreshes the numbers and resolves alerts whose condition is gone. Notifies on new and
    escalated alerts (unless the fingerprint was resolved in the last 7 days). Emails go out after the commit."""
    counts = {"created": 0, "escalated": 0, "resolved": 0, "notified": 0}
    cfg = settings.get(db, "alerts")
    if not cfg["enabled"]:
        return counts
    day = day or today()
    students = _students(db, student_ids)
    if not students:
        return counts
    ids = [s.student_id for s in students]
    ctx = advisees.risk_context(db, students, cfg, day)
    advisor_of, advisor_users = _advisors(db, ids)
    current = now()

    existing: dict[str, StudentAlert] = {a.fingerprint: a for a in db.query(StudentAlert).filter(
        StudentAlert.student_id.in_(ids), StudentAlert.status.in_(UNRESOLVED))}
    seen: set[str] = set()
    to_notify: list[tuple[StudentAlert, Student, bool]] = []

    for student in students:
        user = ctx.users.get(student.student_id)
        advisor_user = advisor_users.get(advisor_of.get(student.student_id))
        found = rules.conditions(student.student_id, _first(user, student),
                                 gpa_terms=ctx.gpa_terms.get(student.student_id, []),
                                 missed=ctx.missed.get(student.student_id, 0), term_key=ctx.term_key,
                                 courses=ctx.courses.get(student.student_id, []), cfg=cfg, helper=_helper(advisor_user))
        for cond in found:
            seen.add(cond.fingerprint)
            details = {**cond.details, "studentText": cond.student_text}
            alert = existing.get(cond.fingerprint)
            if alert is not None:
                rose = rules.LEVEL_RANK[cond.level] > rules.LEVEL_RANK.get(alert.level, 0)
                alert.level, alert.message, alert.details, alert.updated_at = cond.level, cond.message, details, current
                if rose:
                    alert.status, alert.escalated_at = "open", current
                    counts["escalated"] += 1
                    to_notify.append((alert, student, True))
                    audit.record(db, None, "alert.raise", f"Raised the {rules.LABELS[cond.kind].lower()} alert for "
                                 f"{student.name} to High", ("student", student.student_id), {"level": ["Medium", "High"]})
                continue
            recent = (db.query(StudentAlert)
                      .filter(StudentAlert.fingerprint == cond.fingerprint, StudentAlert.status == "resolved",
                              StudentAlert.resolved_at >= current - COOL_DOWN)
                      .order_by(StudentAlert.resolved_at.desc()).first())
            if recent is not None:  # flapping around a threshold: reopen quietly
                recent.status, recent.resolved_at, recent.resolution = "open", None, None
                recent.level, recent.message, recent.details, recent.updated_at = cond.level, cond.message, details, current
                existing[cond.fingerprint] = recent
                continue
            alert = StudentAlert(student_id=student.student_id, advisor_id=advisor_of.get(student.student_id),
                                 kind=cond.kind, level=cond.level, fingerprint=cond.fingerprint,
                                 course_id=cond.course_id, enrollment_id=cond.enrollment_id, message=cond.message,
                                 details=details, status="open", created_at=current, updated_at=current)
            db.add(alert)
            existing[cond.fingerprint] = alert
            counts["created"] += 1
            to_notify.append((alert, student, False))
            audit.record(db, None, "alert.raise", f"Raised a {cond.level.lower()} {rules.LABELS[cond.kind].lower()} "
                         f"alert for {student.name}", ("student", student.student_id), {"level": [None, cond.level]})

    for fingerprint, alert in existing.items():
        if fingerprint not in seen and alert.status in UNRESOLVED:
            alert.status, alert.resolved_at, alert.resolution, alert.updated_at = "resolved", current, "auto", current
            counts["resolved"] += 1
    db.flush()

    mails: list[mailer.Mail] = []
    if notify:
        for alert, student, escalated in to_notify:
            advisor_user = advisor_users.get(advisor_of.get(student.student_id))
            _notify(db, cfg, student, ctx.users[student.student_id], alert, advisor_user, escalated, mails)
            counts["notified"] += 1
    if commit:
        db.commit()
        mailer.send_all(mails)
    return counts


def daily_digest(db: Session, day: date | None = None) -> int:
    """One email per advisor who chose "Daily summary" for the alerts raised or escalated on `day`."""
    day = day or today()
    if not settings.get(db, "alerts")["emailAdvisors"]:
        return 0
    start = datetime.combine(day, time(0), local_zone()).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    mails = []
    for advisor, user in db.query(Advisor, User).join(User, User.user_id == Advisor.user_id).filter(User.is_active.is_(True)):
        if preferences.get(db, user).get("advisorNotify", {}).get("alerts") != "daily":
            continue
        ids = [s.student_id for s in advisees.advisees(db, advisor)]
        if not ids:
            continue
        alerts = (db.query(StudentAlert)
                  .filter(StudentAlert.student_id.in_(ids), StudentAlert.status != "resolved",
                          ((StudentAlert.created_at >= start) & (StudentAlert.created_at < end))
                          | ((StudentAlert.escalated_at >= start) & (StudentAlert.escalated_at < end)))
                  .order_by(StudentAlert.id).all())
        if not alerts:
            continue
        names = {s.student_id: s.name for s in db.query(Student).filter(Student.student_id.in_({a.student_id for a in alerts}))}
        lines = "\n".join(f"- {names.get(a.student_id, 'A student')}: {_label(a, (a.details or {}).get('code'))}"
                          for a in alerts)
        mails.append(mailer.Mail(user.email, f"{len(alerts)} new academic alert{'' if len(alerts) == 1 else 's'} in Acadmate",
                                 f"New academic alerts today:\n\n{lines}\n\nOpen Acadmate: {env.FRONTEND_ORIGIN}/advisor"))
    mailer.send_all(mails)
    return len(mails)


# --- reads ------------------------------------------------------------------------------------------------------

def _rows(db: Session, alerts: list[StudentAlert]) -> list[dict]:
    if not alerts:
        return []
    students = {s.student_id: s for s in db.query(Student).filter(Student.student_id.in_({a.student_id for a in alerts}))}
    course_ids = {a.course_id for a in alerts if a.course_id}
    courses = {c.course_id: c for c in db.query(Course).filter(Course.course_id.in_(course_ids))} if course_ids else {}
    return [out(a, students.get(a.student_id), courses.get(a.course_id)) for a in alerts]


def out(alert: StudentAlert, student: Student | None, course: Course | None) -> dict:
    return {
        "id": alert.id, "studentId": alert.student_id, "studentName": student.name if student else "",
        "initials": advisees.initials(student.name) if student else "", "kind": alert.kind,
        "label": rules.LABELS.get(alert.kind, "Academic alert"), "level": alert.level, "message": alert.message,
        "course": {"id": course.course_id, "code": course.course_code} if course else None, "status": alert.status,
        "createdAt": alert.created_at, "escalatedAt": alert.escalated_at, "acknowledgedAt": alert.acknowledged_at,
        "resolvedAt": alert.resolved_at, "resolution": alert.resolution,
        "resolutionLabel": RESOLUTION_LABELS.get(alert.resolution) if alert.resolution else None,
    }


def _latest():
    return func.coalesce(StudentAlert.escalated_at, StudentAlert.created_at).desc()


def _advisee_ids(db: Session, advisor: Advisor) -> list[int]:
    return [s.student_id for s in advisees.advisees(db, advisor)]


def list_for(db: Session, advisor: Advisor, status: str = "open", student_id: int | None = None) -> dict:
    ids = _advisee_ids(db, advisor)
    if student_id is not None:
        ids = [i for i in ids if i == student_id]
    if not ids:
        return {"alerts": [], "counts": {"open": 0, "acknowledged": 0}}
    base = db.query(StudentAlert).filter(StudentAlert.student_id.in_(ids))
    counts = dict(base.with_entities(StudentAlert.status, func.count()).group_by(StudentAlert.status).all())
    query = base if status == "all" else base.filter(StudentAlert.status == status)
    return {"alerts": _rows(db, query.order_by(_latest(), StudentAlert.id.desc()).limit(200).all()),
            "counts": {"open": counts.get("open", 0), "acknowledged": counts.get("acknowledged", 0)}}


def for_dashboard(db: Session, advisor: Advisor, limit: int = DASHBOARD_LIMIT) -> list[dict]:
    ids = _advisee_ids(db, advisor)
    if not ids:
        return []
    alerts = (db.query(StudentAlert).filter(StudentAlert.student_id.in_(ids), StudentAlert.status == "open")
              .order_by(_latest(), StudentAlert.id.desc()).limit(limit).all())
    return _rows(db, alerts)


def for_record(db: Session, student: Student) -> list[dict]:
    """Unresolved alerts first (newest first), then the last few resolved ones."""
    unresolved = (db.query(StudentAlert)
                  .filter(StudentAlert.student_id == student.student_id, StudentAlert.status.in_(UNRESOLVED))
                  .order_by(StudentAlert.status, _latest(), StudentAlert.id.desc()).all())
    closed = (db.query(StudentAlert)
              .filter(StudentAlert.student_id == student.student_id, StudentAlert.status == "resolved")
              .order_by(StudentAlert.resolved_at.desc(), StudentAlert.id.desc()).limit(RECORD_CLOSED).all())
    return _rows(db, unresolved + closed)


def student_alerts(db: Session, student: Student) -> list[dict]:
    """The student's own open alerts for their dashboard (never GPA drops; none when students aren't told)."""
    if not settings.get(db, "alerts")["notifyStudents"]:
        return []
    alerts = (db.query(StudentAlert)
              .filter(StudentAlert.student_id == student.student_id, StudentAlert.status.in_(UNRESOLVED),
                      StudentAlert.kind.notin_(rules.ADVISOR_ONLY))
              .order_by(_latest(), StudentAlert.id.desc()).limit(STUDENT_LIMIT).all())
    return [{"id": a.id, "tone": "pink" if a.level == "High" else "amber",
             "text": (a.details or {}).get("studentText") or a.message} for a in alerts if (a.details or {}).get("studentText")]


# --- advisor actions --------------------------------------------------------------------------------------------

def _scoped(db: Session, advisor: Advisor, alert_id: int) -> StudentAlert:
    alert = db.get(StudentAlert, alert_id)
    if alert is None or alert.student_id not in _advisee_ids(db, advisor):
        raise not_found("Alert")
    return alert


def _one(db: Session, alert: StudentAlert) -> dict:
    return _rows(db, [alert])[0]


def acknowledge(db: Session, advisor: Advisor, alert_id: int, note: str | None = None, ip: str | None = None) -> dict:
    from services import student_record  # imported here: student_record imports advisor-side modules

    alert = _scoped(db, advisor, alert_id)
    if alert.status == "resolved":
        raise conflict("This alert is already resolved.")
    actor = db.get(User, advisor.user_id)
    student = db.get(Student, alert.student_id)
    if note and note.strip():
        student_record.add_note(db, advisor, alert.student_id, note.strip())
    before = alert.status
    alert.status, alert.acknowledged_by, alert.acknowledged_at, alert.updated_at = "acknowledged", actor.user_id, now(), now()
    audit.record(db, actor, "alert.acknowledge", f"Acknowledged the {rules.LABELS.get(alert.kind, 'academic').lower()} "
                 f"alert for {student.name}", ("student", alert.student_id), {"status": [before, "acknowledged"]}, ip=ip)
    db.commit()
    return _one(db, alert)


def resolve(db: Session, advisor: Advisor, alert_id: int, resolution: str, ip: str | None = None) -> dict:
    alert = _scoped(db, advisor, alert_id)
    if alert.status == "resolved":
        raise conflict("This alert is already resolved.")
    actor = db.get(User, advisor.user_id)
    student = db.get(Student, alert.student_id)
    before = alert.status
    alert.status, alert.resolution, alert.resolved_at, alert.updated_at = "resolved", resolution, now(), now()
    audit.record(db, actor, "alert.resolve", f"Resolved the {rules.LABELS.get(alert.kind, 'academic').lower()} alert "
                 f"for {student.name} ({RESOLUTION_LABELS[resolution].lower()})", ("student", alert.student_id),
                 {"status": [before, "resolved"]}, ip=ip)
    db.commit()
    return _one(db, alert)


def evaluate_now(db: Session, admin: User, ip: str | None = None) -> dict:
    """POST /admin/alerts/evaluate: snapshot + evaluate for everyone, audited."""
    snapshot(db)
    counts = evaluate(db)  # commits and mails
    audit.record(db, admin, "alert.evaluate", f"Checked early alerts: {counts['created']} new, "
                 f"{counts['escalated']} escalated, {counts['resolved']} resolved", None, counts, ip=ip)
    db.commit()
    return counts
