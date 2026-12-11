import json

import pytest

from models import Course, CourseOffering, CoursePrerequisite, Enrollment, Student, Term
from services.ai import context, guard, plans
from services.ai.advisor_tools import build_tools
from services.graduation import graduation_label


@pytest.mark.parametrize('question', [
    'What is my current grade for CS999?', 'Show my grades and attendance.',
    'What is the university repeat-grade policy?',
])
def test_ordinary_grade_questions_are_not_appeals(question):
    assert guard.check(question, ['Grade appeals']) is None


@pytest.mark.parametrize('question', [
    'How can I appeal my grade?', 'I want to dispute my grade.', 'Explain grade appeals.',
    'Change my grade.',
])
def test_actual_grade_appeals_still_hand_off(question):
    assert guard.check(question, ['Grade appeals'])['kind'] == 'handoff'


def test_degree_tool_uses_displayed_graduation_with_basis(db):
    student = db.get(Student, 101)
    original = student.expected_graduation
    try:
        student.expected_graduation = None
        tools, *_ = build_tools(db, student, context.build(db, student))
        audit = json.loads(next(t for t in tools if t.__name__ == 'get_degree_audit')())
        assert audit['expectedGraduation'] == graduation_label(db, student)
        assert '9 credits' in audit['graduationBasis'] and 'estimate' in audit['graduationBasis']
    finally:
        student.expected_graduation = original
        db.rollback()


def test_catalog_spacing_and_server_enforced_prerequisites(db, make_user):
    user = make_user()
    base = db.get(Student, 101)
    student = Student(user_id=user.user_id, name=user.name, email=user.email, program_id=base.program_id)
    prerequisite = Course(course_code='ZZ901', course_name='Synthetic prerequisite', credits=3)
    course = Course(course_code='ZZ902', course_name='Synthetic advanced course', credits=3)
    db.add_all([student, prerequisite, course])
    db.flush()
    term = db.query(Term).first()
    db.add_all([CourseOffering(course_id=course.course_id, term_id=term.id),
                CoursePrerequisite(course_id=course.course_id, prerequisite_id=prerequisite.course_id)])
    db.flush()
    try:
        assert plans.find_course(db, 'zz 902').course_id == course.course_id
        assert plans.find_course(db, 'ZZ-902').course_id == course.course_id
        assert plans.find_course(db, 'ZZ999') is None
        rows = [{'code': 'ZZ 902'}]
        assert plans.validate(db, rows, term.name, student=student) == []
        db.add(Enrollment(student_id=student.student_id, course_id=prerequisite.course_id,
                          term='Fall 2026', status='completed', grade='A', grade_points=4))
        db.flush()
        valid = plans.validate(db, rows, term.name, student=student)
        assert len(valid) == 1 and valid[0]['code'] == 'ZZ902'
        tools, *_ = build_tools(db, student, context.build(db, student))
        named = {tool.__name__: tool for tool in tools}
        assert json.loads(named['search_catalog']('ZZ 902'))[0]['code'] == 'ZZ902'
        assert json.loads(named['check_prerequisites']('ZZ 902'))['missing'] == []
        db.delete(db.get(CourseOffering, (course.course_id, term.id)))
        db.flush()
        assert plans.validate(db, rows, term.name, student=student) == []
    finally:
        db.rollback()


def test_policy_provider_failure_explains_missing_verified_answer(db):
    from unittest.mock import patch
    from services.ai import _engine_answer, gemini_engine
    student = db.get(Student, 101)
    ctx = context.build(db, student)
    ctx['engine'] = 'Gemini'
    with patch.object(gemini_engine, 'answer', return_value=None):
        result = _engine_answer(db, student, 'test', 'What is the university repeat policy?', ctx, [])
    assert result['engine'] == 'Rules'
    assert 'approved source' in result['text'] and 'advisor' in result['text']


def test_rules_plan_respects_explicit_requested_term(db):
    from services.ai import rules_engine
    student = db.get(Student, 101)
    result = rules_engine.answer(db, student, 'Plan my Fall 2026 courses', context.build(db, student))
    if result['payload'].get('plan'):
        assert result['payload']['planTerm'] == 'Fall 2026'
    else:
        assert 'Fall 2026' in result['text']
