"""Re-read selected course evidence; never accept browser-supplied risk facts."""
from datetime import timezone
import math
import os

from sqlalchemy import text
from sqlalchemy.orm import Session

from core.errors import ApiError, forbidden, not_found
from core.time import today
from models import Course, Enrollment


def read_snapshot(db, enrollment_id, cutoff):
    from risk_mvp.service import extract
    with Session(db.get_bind()) as source:
        if source.bind.dialect.name == 'postgresql':
            source.connection(execution_options={'isolation_level': 'REPEATABLE READ'})
            source.execute(text('SET TRANSACTION READ ONLY'))
        return extract(source, enrollment_id, cutoff)


def selected_evidence(db, student_id, selected):
    enrollment = db.get(Enrollment, selected.enrollment_id)
    if enrollment is None:
        raise not_found('Enrollment')
    if enrollment.student_id != student_id:
        raise forbidden('This enrollment does not belong to the selected student.')
    cutoff = selected.cutoff.astimezone(timezone.utc)
    if cutoff.date() > today() or cutoff.time().isoformat() != '23:59:59.999999':
        raise ApiError(422, 'INVALID_CONCERN_CUTOFF', 'Choose an end-of-day UTC review date that is not in the future.')
    if os.getenv('ACADMATE_RISK_MVP_ENABLED', '').lower() != 'true':
        raise ApiError(503, 'SUPPORT_CONCERN_UNAVAILABLE', 'Course evidence is unavailable. You can write a support action yourself.')
    try:
        snapshot = read_snapshot(db, enrollment.enrollment_id, cutoff)
    except Exception:
        raise ApiError(503, 'SUPPORT_CONCERN_UNAVAILABLE', 'The selected course evidence could not be checked. Try again or write an action yourself.') from None
    if snapshot['status'] != 'ready':
        raise ApiError(409, 'SUPPORT_CONCERN_INCOMPLETE',
            'There is not enough observed course data to draft a next step for this concern. Review the available records or write an action yourself.')
    evidence = snapshot.get('evidence') or {}
    if selected.kind == 'engagement_decline':
        value = evidence.get('engagement_change')
        supported = isinstance(value, (int, float)) and math.isfinite(value) and value < 0
        fact = 'Recorded course activity was lower than in the preceding week at the selected review date.'
        facts = {k: evidence.get(k) for k in ('engagement_change', 'clicks_7d', 'active_days_7d')}
        label = 'Declining course activity'
    elif selected.kind == 'missed_submissions':
        value = evidence.get('overdue_assignments')
        supported = isinstance(value, (int, float)) and math.isfinite(value) and value > 0
        fact = 'Recorded assessments were overdue at the selected review date.'
        facts = {k: evidence.get(k) for k in ('overdue_assignments', 'assessments_due', 'submissions')}
        label = 'Missed submissions'
    else:
        supported = False
        fact, facts, label = '', {}, 'Incomplete course data'
    if not supported:
        raise ApiError(409, 'SUPPORT_CONCERN_CHANGED', 'The selected concern is not supported by the course records for that review date. Refresh the assessment before drafting.')
    course = db.get(Course, enrollment.course_id)
    return {'id': 'selected_course_concern', 'label': label,
            'records': {'course': course.course_code, 'review_date': cutoff.date().isoformat(), 'fact': fact, 'observed': facts,
                        'instruction': 'This is observed course evidence, not proof of why the model predicted risk. Do not diagnose a cause or claim this is the current state after the review date.'}}
