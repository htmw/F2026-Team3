from datetime import date

import pytest

from models import Student
from services.graduation import credit_pace_label, graduation_label, has_graduation_target


@pytest.mark.parametrize('remaining,current,day,expected', [
    (9, 3, date(2027, 2, 16), 'December 2027'),
    (3, 3, date(2027, 2, 16), 'May 2027'),
    (18, 0, date(2027, 2, 16), 'December 2027'),
    (9, 0, date(2027, 7, 1), 'December 2027'),
    (12, 3, date(2027, 10, 1), 'May 2028'),
    (0, 0, date(2027, 2, 16), 'May 2027'),
])
def test_credit_pace(remaining, current, day, expected):
    assert credit_pace_label(remaining, current, day) == expected


def test_missing_target_is_consistent_across_student_advisor_and_audit(db):
    from services import dashboard, student_record, degree_audit, advisees
    from models import Advisor, AdvisorStudentAssignment
    student = db.get(Student, 101)
    original = student.expected_graduation
    try:
        student.expected_graduation = None
        db.flush()
        label = graduation_label(db, student)
        assert label and label.split()[0] in ('May', 'December')
        assert next(row for row in dashboard.stats(db, student) if row['key'] == 'graduation')['value'] == label
        assert student_record.stats(db, student, False)[-1]['value'] == label
        assert degree_audit.degree_audit(db, student)['graduation']['label'] == label
        assignment = db.get(AdvisorStudentAssignment, student.student_id)
        advisor = db.get(Advisor, assignment.advisor_id)
        rows, _ = advisees.caseload(db, advisor)
        assert next(row for row in rows if row['studentId'] == student.student_id)['graduates'] == advisees.grad_label(label)
        assert student.expected_graduation is None  # projection is read-only
    finally:
        student.expected_graduation = original
        db.rollback()


def test_valid_target_is_preserved_and_past_or_invalid_target_is_estimated(db):
    student = db.get(Student, 101)
    original = student.expected_graduation
    try:
        student.expected_graduation = 'May 2028'
        assert has_graduation_target(student)
        assert graduation_label(db, student) == 'May 2028'
        for value in ('May 2020', 'bad date', None):
            student.expected_graduation = value
            assert not has_graduation_target(student)
            assert graduation_label(db, student)
    finally:
        student.expected_graduation = original
        db.rollback()
