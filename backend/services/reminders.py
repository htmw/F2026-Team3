"""Day-before meeting reminders (spec 18). Run by scripts/send_reminders.py (a daily cron job later)."""
from datetime import time, timedelta

from sqlalchemy.orm import Session

from core.time import now, today
from models import Meeting, Student, User
from services import messages
from services.meetings import _at, _hhmm


def send_due_reminders(db: Session) -> int:
    """Notifies both sides of every confirmed meeting tomorrow (school time) that hasn't been reminded yet.
    Returns how many meetings were reminded."""
    tomorrow = today() + timedelta(days=1)
    rows = (db.query(Meeting)
            .filter(Meeting.status == "confirmed", Meeting.reminded_at.is_(None),
                    Meeting.starts_at >= _at(tomorrow, time(0)), Meeting.starts_at < _at(tomorrow + timedelta(days=1), time(0)))
            .order_by(Meeting.starts_at).all())
    for meeting in rows:
        staff = db.get(User, meeting.staff_user_id)
        student = db.get(Student, meeting.student_id)
        at = _hhmm(meeting.starts_at)
        messages.notify(db, student.user_id, f"Reminder: {meeting.topic} with {staff.name} tomorrow at {at}.")
        messages.notify(db, staff.user_id, f"Reminder: {meeting.topic} with {student.name} tomorrow at {at}.")
        meeting.reminded_at = now()
    db.commit()
    return len(rows)


def send_support_reminders(db: Session) -> int:
    """One internal reminder per current due date/advisor, including overdue actions.

    Run daily in school time. The caller commits. Row locks serialize progress
    updates and concurrent workers; notices and deduplication markers commit together.
    A changed due date or reassignment establishes a new reminder context.
    """
    from models import AcademicIntervention, Advisor, AdvisorStudentAssignment
    from services import audit
    tomorrow = today() + timedelta(days=1)
    count = 0
    rows = (db.query(AcademicIntervention)
            .filter(AcademicIntervention.status != 'done', AcademicIntervention.due_date <= tomorrow)
            .order_by(AcademicIntervention.id).populate_existing().with_for_update(skip_locked=True).all())
    for action in rows:
        assignment = db.get(AdvisorStudentAssignment, action.student_id)
        advisor = db.get(Advisor, assignment.advisor_id) if assignment else None
        staff = db.get(User, advisor.user_id) if advisor else None
        student = db.get(Student, action.student_id)
        user = db.get(User, student.user_id) if student else None
        if not staff or not staff.is_active or not user or not user.is_active:
            continue
        if action.reminded_at and action.reminded_due_date == action.due_date and action.reminded_advisor_id == advisor.advisor_id:
            continue
        when = 'tomorrow' if action.due_date == tomorrow else 'today' if action.due_date == today() else 'overdue'
        due = action.due_date.isoformat()
        messages.notify(db, user.user_id, f'Your support action is {when}: {action.title} (due {due}). '
                        'Contact your advisor if you need to adjust the next step.')
        messages.notify(db, staff.user_id, f'Follow up with {student.name}: {action.title} is {when} (due {due}).')
        action.reminded_due_date = action.due_date
        action.reminded_advisor_id = advisor.advisor_id
        action.reminded_at = now()
        audit.record(db, None, 'intervention.reminder', f'Reminded participants about support action {action.id}',
                     target=('academic_intervention', action.id))
        count += 1
    db.flush()
    return count
