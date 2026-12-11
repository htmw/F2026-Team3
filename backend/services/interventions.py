"""Shared support actions. Private advising notes are a separate data model."""
from sqlalchemy.orm import Session

from core.time import now
from core.deps import advisor_can_see
from core.errors import bad_request, not_found
from models import AcademicIntervention, Advisor, Student, User
from services import audit, messages


ALLOWED_TRANSITIONS = {'open': {'in_progress'}, 'in_progress': {'done'}, 'done': set()}
STATUS_LABELS = {'open': 'Open', 'in_progress': 'In progress', 'done': 'Completed'}


def _ordered(query):
    return query.order_by((AcademicIntervention.status == 'done').asc(),
                          AcademicIntervention.created_at.desc(), AcademicIntervention.id.desc()).all()


def list_for(db: Session, advisor: Advisor, student_id: int):
    advisor_can_see(db, advisor.advisor_id, student_id)
    # The current advisor inherits shared support history, not authorship.
    return _ordered(db.query(AcademicIntervention).filter(AcademicIntervention.student_id == student_id))


def list_for_student(db: Session, student: Student):
    return _ordered(db.query(AcademicIntervention).filter(
        AcademicIntervention.student_id == student.student_id))


def _title(value):
    value = value.strip()
    if not value or len(value) > 200:
        raise bad_request('Enter a support action title of 1 to 200 characters.')
    return value


def _record(db, advisor, intervention, action, changes):
    actor = db.get(User, advisor.user_id)
    verb = 'Added' if action == 'intervention.create' else 'Updated'
    audit.record(db, actor, action, f'{verb} shared support action {intervention.id}',
                 target=('academic_intervention', intervention.id), changes=changes)


def create(db: Session, advisor: Advisor, student_id: int, *, title: str,
           description: str | None, due_date):
    advisor_can_see(db, advisor.advisor_id, student_id)
    intervention = AcademicIntervention(student_id=student_id, advisor_id=advisor.advisor_id,
        title=_title(title), description=description.strip() or None if description else None,
        due_date=due_date, status='open')
    db.add(intervention)
    db.flush()
    student = db.get(Student, student_id)
    messages.notify(db, student.user_id, f'Your advisor added a support action: {intervention.title}. '
                    'You can find it under Support from your advisor on your dashboard.')
    _record(db, advisor, intervention, 'intervention.create', {'status': [None, 'open']})
    db.flush()
    return intervention


def get(db: Session, advisor: Advisor, intervention_id: int):
    # Serialize state changes so concurrent requests cannot skip a transition.
    intervention = (db.query(AcademicIntervention).filter(AcademicIntervention.id == intervention_id)
                    .with_for_update().one_or_none())
    if intervention is None:
        raise not_found('Academic intervention')
    advisor_can_see(db, advisor.advisor_id, intervention.student_id)
    return intervention


def update(db: Session, advisor: Advisor, intervention_id: int, data: dict):
    intervention = get(db, advisor, intervention_id)
    values = {}
    if data.get('status') is not None:
        new_status = data['status']
        if new_status != intervention.status and new_status not in ALLOWED_TRANSITIONS.get(intervention.status, set()):
            raise bad_request(f'Intervention cannot move from {intervention.status} to {new_status}.')
        values['status'] = new_status
    if data.get('title') is not None:
        values['title'] = _title(data['title'])
    if 'description' in data:
        values['description'] = data['description'].strip() or None if data['description'] else None
    if 'due_date' in data:
        values['due_date'] = data['due_date']
    final_status = values.get('status', intervention.status)
    if 'outcome' in data:
        outcome = (data['outcome'] or '').strip()
        if final_status != 'done' or not outcome or len(outcome) > 2000:
            raise bad_request('Record an outcome of 1 to 2000 characters when completing a support action.')
        values['outcome'] = outcome
    if final_status == 'done' and values.get('status') == 'done':
        if not values.get('outcome', intervention.outcome):
            raise bad_request('Describe what happened before marking this support action completed.')
    if final_status == 'done' and (values.get('outcome') or intervention.outcome) and intervention.closed_at is None:
        values['closed_at'] = now()
    changes = {}
    for field, value in values.items():
        before = getattr(intervention, field)
        if before != value:
            changes[field] = [before.isoformat() if hasattr(before, 'isoformat') else before,
                              value.isoformat() if hasattr(value, 'isoformat') else value]
            setattr(intervention, field, value)
    if changes:
        student = db.get(Student, intervention.student_id)
        status = STATUS_LABELS[intervention.status]
        messages.notify(db, student.user_id,
                        f'Your advisor updated your support action: {intervention.title}. Status: {status}.')
        _record(db, advisor, intervention, 'intervention.update', changes)
    db.flush()
    return intervention
