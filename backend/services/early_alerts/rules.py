"""The early-alert rules (spec 41). Pure functions over facts loaded in batches, shared by the advisor risk level
(services/advisees.risk_for) and the alerts (services/early_alerts/service.evaluate), so the two never disagree.
Thresholds come from settings.get(db, "alerts")."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.orm import Session

from models import Course, Enrollment, GradeItem, GradeSnapshot
from services.academics import letter_for, weighted_score
from services.catalog import current_term

KINDS = ("gpa_drop", "missed_work", "course_failing", "absences", "course_grade_drop")
LABELS = {
    "gpa_drop": "Term GPA drop",
    "missed_work": "Missed work",
    "absences": "Absences",
    "course_grade_drop": "Course grade drop",
    "course_failing": "Low course grade",
}
ADVISOR_ONLY = {"gpa_drop"}  # the advisor raises a GPA drop in person (spec 41 decision)
LEVEL_RANK = {"Medium": 1, "High": 2}
HIGH_ATTENDANCE = 75  # attendance below this % makes an absence alert High
FAILING_GRADED_SHARE = 30  # % of the course weight graded before a low score counts
SNAPSHOT_SLACK = 3  # days around "gradeDropDays ago" a snapshot may come from


@dataclass
class CourseFacts:
    enrollment_id: int
    course_id: int
    code: str
    held: int
    absences: int
    score: float | None
    before: float | None  # the score about gradeDropDays ago (grade_snapshots)
    graded_weight: float


@dataclass
class Condition:
    kind: str
    level: str
    fingerprint: str
    message: str  # the advisor's sentence
    student_text: str | None = None  # the student's notice (None: advisor only)
    enrollment_id: int | None = None
    course_id: int | None = None
    details: dict = field(default_factory=dict)


def window_phrase(days: int) -> str:
    return "in the last two weeks" if days == 14 else "in the last week" if days == 7 else f"in the last {days} days"


def _span(days: int) -> str:
    return "in two weeks" if days == 14 else "in a week" if days == 7 else f"in {days} days"


def _fmt(score: float) -> str:
    return f"{score:.0f}"


def course_facts(db: Session, student_ids: list[int], cfg: dict, day: date) -> dict[int, list[CourseFacts]]:
    """Student id -> facts about each current-term course in progress."""
    term = current_term(db)
    if term is None or not student_ids:
        return {}
    rows = (db.query(Enrollment, Course.course_code)
            .join(Course, Course.course_id == Enrollment.course_id)
            .filter(Enrollment.student_id.in_(student_ids), Enrollment.term == term.name,
                    Enrollment.status == "in_progress")
            .order_by(Enrollment.enrollment_id).all())
    if not rows:
        return {}
    ids = [e.enrollment_id for e, _ in rows]
    items: dict[int, list[GradeItem]] = defaultdict(list)
    for item in db.query(GradeItem).filter(GradeItem.enrollment_id.in_(ids)):
        items[item.enrollment_id].append(item)

    target = day - timedelta(days=cfg["gradeDropDays"])
    before: dict[int, tuple[int, float]] = {}  # enrollment -> (distance in days, score)
    snapshots = db.query(GradeSnapshot).filter(
        GradeSnapshot.enrollment_id.in_(ids),
        GradeSnapshot.day >= target - timedelta(days=SNAPSHOT_SLACK),
        GradeSnapshot.day <= target + timedelta(days=SNAPSHOT_SLACK))
    for snap in snapshots:
        distance = abs((snap.day - target).days)
        if snap.enrollment_id not in before or distance < before[snap.enrollment_id][0]:
            before[snap.enrollment_id] = (distance, float(snap.score))

    result: dict[int, list[CourseFacts]] = defaultdict(list)
    for enrollment, code in rows:
        graded = [i for i in items[enrollment.enrollment_id] if i.score is not None]
        result[enrollment.student_id].append(CourseFacts(
            enrollment_id=enrollment.enrollment_id, course_id=enrollment.course_id, code=code,
            held=enrollment.sessions_held or 0, absences=enrollment.absences or 0,
            score=current_score(enrollment, items[enrollment.enrollment_id]),
            before=before.get(enrollment.enrollment_id, (0, None))[1],
            # A learning-platform score already covers the whole course so far.
            graded_weight=100.0 if enrollment.lms_score is not None else sum(float(i.weight) for i in graded)))
    return result


def current_score(enrollment: Enrollment, items: list[GradeItem]) -> float | None:
    """The course score so far: the learning platform's when synced (spec 41 Phase B), else the grade items'."""
    return float(enrollment.lms_score) if enrollment.lms_score is not None else weighted_score(items)


def _absences(sid: int, first: str, course: CourseFacts, cfg: dict, helper: str) -> Condition | None:
    limit = cfg["absenceCount"]
    if limit <= 0 or course.absences <= 0:
        return None
    pct = round((1 - course.absences / course.held) * 100) if course.held > 0 else None
    low = pct is not None and course.held >= cfg["minSessions"] and pct < cfg["attendancePct"]
    if course.absences < limit and not low:
        return None
    high = course.absences >= 2 * limit or (pct is not None and course.held >= cfg["minSessions"] and pct < HIGH_ATTENDANCE)
    if course.held > 0:
        message = (f"{first} has missed {course.absences} of {course.held} {course.code} classes "
                   f"({pct}% attendance).")
        student = f"Heads up: you've missed {course.absences} of {course.held} {course.code} classes."
    else:
        message = f"{first} has missed {course.absences} {course.code} classes."
        student = f"Heads up: you've missed {course.absences} {course.code} classes."
    return Condition("absences", "High" if high else "Medium", f"absences:{sid}:{course.enrollment_id}", message,
                     f"{student} Missing more can affect your grade. {helper}", course.enrollment_id, course.course_id,
                     {"absences": course.absences, "held": course.held, "attendance": pct, "code": course.code})


def _failing(sid: int, first: str, course: CourseFacts, cfg: dict, helper: str) -> Condition | None:
    if course.score is None or course.score >= cfg["gradeFloor"] or course.graded_weight < FAILING_GRADED_SHARE:
        return None
    score = _fmt(course.score)
    return Condition("course_failing", "High", f"course_failing:{sid}:{course.enrollment_id}",
                     f"{first} is at {score}% ({letter_for(course.score)}) in {course.code}.",
                     f"Heads up: your {course.code} grade is {score}% so far. {helper}",
                     course.enrollment_id, course.course_id, {"score": course.score, "code": course.code})


def _grade_drop(sid: int, first: str, course: CourseFacts, cfg: dict, helper: str) -> Condition | None:
    if course.score is None or course.before is None or course.before - course.score < cfg["gradeDrop"] - 1e-9:
        return None
    before, after, span = _fmt(course.before), _fmt(course.score), _span(cfg["gradeDropDays"])
    return Condition("course_grade_drop", "Medium", f"course_grade_drop:{sid}:{course.enrollment_id}",
                     f"{first}'s {course.code} grade fell from {before}% to {after}% {span}.",
                     f"Heads up: your {course.code} grade went from {before}% to {after}% {span}. {helper}",
                     course.enrollment_id, course.course_id,
                     {"before": course.before, "score": course.score, "code": course.code})


def course_conditions(sid: int, first: str, courses: list[CourseFacts], cfg: dict,
                      helper: str = "Need help? Message your advisor or book a meeting.") -> list[Condition]:
    """Per-course conditions, in rule order: low grade, absences, grade drop (per course)."""
    found = []
    for rule in (_failing, _absences, _grade_drop):
        for course in courses:
            condition = rule(sid, first, course, cfg, helper)
            if condition is not None:
                found.append(condition)
    return found


def conditions(sid: int, first: str, *, gpa_terms: list[tuple[str, float]], missed: int, term_key: object,
               courses: list[CourseFacts], cfg: dict, helper: str = "Need help? Message your advisor or book a meeting."
               ) -> list[Condition]:
    """Every condition that holds for one student, in rule order (spec 41 §4.3)."""
    found = []
    if len(gpa_terms) >= 2 and gpa_terms[-2][1] - gpa_terms[-1][1] >= cfg["gpaDrop"] - 1e-9:
        (_, before), (term, after) = gpa_terms[-2], gpa_terms[-1]
        found.append(Condition("gpa_drop", "High", f"gpa_drop:{sid}:{term}",
                               f"Term GPA fell from {before:.1f} to {after:.1f}.", None,
                               details={"before": before, "after": after, "term": term}))
    if missed >= cfg["missedCount"]:
        phrase = window_phrase(cfg["missedDays"])
        found.append(Condition("missed_work", "High", f"missed_work:{sid}:{term_key}",
                               f"{first} missed {missed} deadlines {phrase}.",
                               f"Heads up: {missed} assignments due {phrase} are still open. "
                               f"Need help catching up? {helper.removeprefix('Need help? ')}",
                               details={"missed": missed, "days": cfg["missedDays"]}))
    found.extend(course_conditions(sid, first, courses, cfg, helper))
    return found
