"""Fixed CSV population must remain loadable without a pre-existing seeded database."""
import csv,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]/'data/synthetic'
def rows(name):
    with (ROOT/(name+'.csv')).open(encoding='utf-8-sig',newline='') as stream:return list(csv.DictReader(stream))
def test_fixed_population_and_seed_identities():
    expected={'users':105,'students':100,'advisors':4,'programs':1,'courses':30,'enrollments':800,'advisor_student_assignments':100,'program_requirements':3}
    assert {name:len(rows(name)) for name in expected}==expected
    assert {'1','2'}<={row['user_id'] for row in rows('users')}
    assert any(row['student_id']=='101' and row['advisor_id']=='201' for row in rows('advisor_student_assignments'))
def test_fixed_foreign_keys_and_equal_caseloads():
    from collections import Counter
    users={r['user_id'] for r in rows('users')};students={r['student_id'] for r in rows('students')};advisors={r['advisor_id'] for r in rows('advisors')};programs={r['program_id'] for r in rows('programs')};courses={r['course_id'] for r in rows('courses')}
    assert all(r['user_id'] in users for name in ('students','advisors') for r in rows(name))
    assert all(r['program_id'] in programs for name in ('students','program_requirements') for r in rows(name))
    assignments=rows('advisor_student_assignments')
    assert all(r['student_id'] in students and r['advisor_id'] in advisors for r in assignments)
    assert len({r['student_id'] for r in assignments})==100
    assert sorted(Counter(r['advisor_id'] for r in assignments).values())==[25]*4
    assert all(r['student_id'] in students and r['course_id'] in courses for r in rows('enrollments'))
def test_canonical_requirements_and_statuses():
    courses={r['course_id'] for r in rows('courses')}
    assert all(r['status'] in {'completed','in_progress','failed','withdrawn'} for r in rows('enrollments'))
    for r in rows('program_requirements'):
        assert 'eligible_course_ids' in r and 'course_ids' not in r
        assert all(str(cid) in courses for cid in json.loads(r['eligible_course_ids']))
