"""Read-only credit-pace estimates. These do not confirm degree eligibility or offerings."""
from calendar import monthrange
from datetime import date
from math import ceil

from sqlalchemy.orm import Session

from core.time import today
from models import Course, Enrollment, Program, Student

FUTURE_CREDITS = 9
MONTHS = {'May': 5, 'Aug': 8, 'August': 8, 'Dec': 12, 'December': 12}


def has_graduation_target(student: Student) -> bool:
    parts = (student.expected_graduation or '').split()
    if len(parts) != 2 or parts[0] not in MONTHS or not parts[1].isdigit():
        return False
    year, month = int(parts[1]), MONTHS[parts[0]]
    return 1 <= year <= 9999 and date(year, month, monthrange(year, month)[1]) >= today()


def credit_pace_label(remaining: float, current_credits: float, day: date) -> str:
    """Current enrolled credits count this semester; subsequent Spring/Fall terms use 9.

    May and December are display boundaries, not institutional completion policies.
    Summer is not assumed. No future catalog offerings or prerequisites are guaranteed.
    """
    year = day.year
    month = 5 if day.month <= 5 else 12
    if remaining > 0:
        left = max(0, remaining - max(0, current_credits))
        terms = max(0, ceil(left / FUTURE_CREDITS) - (1 if current_credits <= 0 else 0))
        for _ in range(terms):
            year, month = (year, 12) if month == 5 else (year + 1, 5)
    return f"{'May' if month == 5 else 'December'} {year}"


def graduation_label(db: Session, student: Student) -> str | None:
    if has_graduation_target(student):
        return student.expected_graduation
    program = db.get(Program, student.program_id)
    if program is None or program.total_required_credits is None or program.total_required_credits <= 0:
        return None
    # Same one-course credit semantics as the degree audit: a completed, non-F
    # attempt takes precedence over an in-progress repeat. Never count it twice.
    earned, doing = {}, {}
    for enrollment, course in (db.query(Enrollment, Course).join(Course, Enrollment.course_id == Course.course_id)
                              .filter(Enrollment.student_id == student.student_id)):
        if enrollment.status == 'completed' and (enrollment.grade or '').upper() != 'F':
            earned[course.course_id] = float(course.credits)
        elif enrollment.status == 'in_progress':
            parts = enrollment.term.split()
            if len(parts) == 2 and parts[1] == str(today().year) and parts[0] == ('Spring' if today().month <= 5 else 'Fall'):
                doing[course.course_id] = float(course.credits)
    current = sum(credits for course_id, credits in doing.items() if course_id not in earned)
    return credit_pace_label(max(0, float(program.total_required_credits) - sum(earned.values())), current, today())
