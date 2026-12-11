import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parents[1] / 'backend/.env')
from sqlalchemy import text
from database import engine, SessionLocal
from models import Student, Advisor
from services import dashboard, student_record, degree_audit, advisees
from services.graduation import graduation_label

assert engine.url.host == '127.0.0.1' and engine.url.port == 55439
assert engine.url.database == 'acadmate_sprint3_followup_20261118183805_test'
with SessionLocal() as db:
    db.execute(text('SET TRANSACTION READ ONLY'))
    students = db.query(Student).all()
    assert len(students) == 100
    labels = {}
    for student in students:
        label = graduation_label(db, student)
        assert label
        values = [next(r for r in dashboard.stats(db, student) if r['key'] == 'graduation')['value'],
                  student_record.stats(db, student, False)[-1]['value'],
                  degree_audit.degree_audit(db, student)['graduation']['label']]
        assert values == [label] * 3, (student.student_id, values)
        labels[student.student_id] = label
    count = 0
    for advisor in db.query(Advisor):
        rows, _ = advisees.caseload(db, advisor)
        for row in rows:
            assert row['graduates'] == advisees.grad_label(labels[row['studentId']])
            count += 1
    assert count == 100
    print('PASS: 100 student dashboard, advisor record, degree-audit and caseload graduation labels agree; 4 advisors; read-only transaction.')
    print('Student 101 estimate:', labels[101])
