"""Verify an additive migration on a NEW clone of the local synthetic demo only.

Never resets, migrates or writes the source database. No provider/network API calls.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone, timedelta

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'acadmate_risk_team_review_sprint2'
CLUSTER = Path(r'C:\Users\nhesv\Documents\AcadMate-Team\ml\outputs\pg-risk-mvp').resolve()
BIN = Path(r'C:\Program Files\PostgreSQL\18\bin')
BASE = 'postgresql://acadmate_demo@127.0.0.1:55439/'
CORE = ('users', 'students', 'advisors', 'programs', 'courses', 'enrollments',
        'advisor_student_assignments', 'program_requirements')
FIELDS = ('outcome', 'closed_at', 'reminded_due_date', 'reminded_at', 'reminded_advisor_id')


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def fingerprint(name, tables=CORE, *, ignore_login_timestamp=False):
    with psycopg.connect(BASE + name, options='-c default_transaction_read_only=on') as db:
        result = {}
        for table in tables:
            rows = db.execute(sql.SQL('SELECT row_to_json(t)::text FROM {} t ORDER BY row_to_json(t)::text').format(sql.Identifier(table))).fetchall()
            if table == 'users' and ignore_login_timestamp:
                normalized = []
                for (raw,) in rows:
                    row = json.loads(raw)
                    row.pop('last_login_at', None)
                    normalized.append(json.dumps(row, sort_keys=True))
                rows = sorted(normalized)
            result[table] = {'count': len(rows), 'sha256': hashlib.sha256(json.dumps(rows).encode()).hexdigest()}
        return result


def main():
    run = datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    target = 'acadmate_sprint3_followup_' + run + '_test'
    check(re.fullmatch(r'acadmate_sprint3_followup_\d{14}_test', target), 'Unexpected target')
    output = ROOT / 'ml/outputs/sprint3-postgres' / run
    output.mkdir(parents=True, exist_ok=False)
    with psycopg.connect(BASE + 'postgres', autocommit=True) as admin:
        actual = Path(admin.execute('SHOW data_directory').fetchone()[0]).resolve()
        check(actual == CLUSTER, 'Refusing an unexpected PostgreSQL cluster')
        check(not admin.execute('SELECT 1 FROM pg_database WHERE datname=%s', (target,)).fetchone(), 'Target already exists; refusing reuse')
        before = fingerprint(SOURCE)
        check(before['students']['count'] == 100 and before['enrollments']['count'] == 800,
              'Source is not the verified full-population synthetic demo')
        dump = output / 'synthetic-source.dump'
        subprocess.run([str(BIN/'pg_dump.exe'), '-h','127.0.0.1','-p','55439','-U','acadmate_demo',
                        '-Fc','--no-owner','--no-acl','-f',str(dump),SOURCE], check=True)
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(target)))
    subprocess.run([str(BIN/'pg_restore.exe'),'-h','127.0.0.1','-p','55439','-U','acadmate_demo',
                    '--no-owner','--no-acl','--single-transaction','-d',target,str(dump)], check=True)
    check(fingerprint(target) == before, 'Clone does not match the source population')
    url = BASE + target
    os.environ.update(DATABASE_URL=url.replace('postgresql://','postgresql+psycopg://'),
                      ACADMATE_TODAY='2027-02-16', ACADMATE_RISK_MVP_ENABLED='true')
    sys.path[:0] = [str(ROOT/'backend'), str(ROOT/'ml/src')]
    from sqlalchemy import create_engine, select, func
    from sqlalchemy.dialects.postgresql import ENUM
    from sqlalchemy.orm import Session
    from models import (AcademicIntervention, AdvisorStudentAssignment, Advisor, Student, User, Message, AuditEvent)
    from services import reminders
    from core.time import today
    engine = create_engine(os.environ['DATABASE_URL'])

    # Reproduce the pre-Sprint-3 intervention table in this NEW clone only.
    # If the source already has that old table, preserve it exactly.
    with engine.connect() as db:
        exists = db.exec_driver_sql("SELECT to_regclass('public.academic_interventions')").scalar()
    if not exists:
        ENUM('open', 'in_progress', 'done', name='academic_intervention_status').create(engine, checkfirst=True)
        with engine.begin() as db:
            db.exec_driver_sql('''CREATE TABLE academic_interventions (
                id SERIAL PRIMARY KEY,
                student_id INTEGER NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
                advisor_id INTEGER REFERENCES advisors(advisor_id) ON DELETE SET NULL,
                title VARCHAR(200) NOT NULL, description TEXT, due_date DATE,
                status academic_intervention_status NOT NULL,
                created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL)''')
    with psycopg.connect(url) as db:
        columns = {row[0] for row in db.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='academic_interventions'")}
        check(not columns.intersection(FIELDS), 'Source is already migrated; use a separately reviewed legacy baseline')
        sid, aid = db.execute('SELECT student_id, advisor_id FROM advisor_student_assignments ORDER BY student_id LIMIT 1').fetchone()
        legacy_id = db.execute("INSERT INTO academic_interventions(student_id,advisor_id,title,description,due_date,status,created_at,updated_at) VALUES (%s,%s,%s,%s,NULL,'done',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP) RETURNING id",
                              (sid, aid, 'Legacy completed support', 'Existing record must survive unchanged')).fetchone()[0]
    legacy_before = fingerprint(target, ('academic_interventions',))
    migration = (ROOT/'backend/migrations/proposed/002_support_followup.sql').read_text()

    # Prove transaction rollback independently before committing the real migration.
    with psycopg.connect(url, autocommit=True) as db:
        db.execute('BEGIN')
        db.execute(migration.replace('BEGIN;', '').replace('COMMIT;', ''), prepare=False)
        db.execute('ROLLBACK')
        columns = {r[0] for r in db.execute("SELECT column_name FROM information_schema.columns WHERE table_name='academic_interventions'")}
        check(not columns.intersection(FIELDS), 'Migration rollback did not restore the legacy columns')
        db.execute(migration, prepare=False)
        db.execute(migration, prepare=False)  # Safe repeat does not rewrite historical data.
        columns = {r[0] for r in db.execute("SELECT column_name FROM information_schema.columns WHERE table_name='academic_interventions'")}
        check(set(FIELDS) <= columns, 'Missing migrated columns')
        row = db.execute('SELECT outcome,closed_at,reminded_at FROM academic_interventions WHERE id=%s', (legacy_id,)).fetchone()
        check(row == (None, None, None), 'Historical outcomes must not be invented')
        projection = db.execute('SELECT student_id,advisor_id,title,description,due_date,status FROM academic_interventions WHERE id=%s', (legacy_id,)).fetchone()
        check(projection == (sid, aid, 'Legacy completed support', 'Existing record must survive unchanged', None, 'done'), 'Legacy support record changed')
    check(fingerprint(target) == before, 'Migration changed academic records')

    # Real session-cookie authentication through the current main application.
    from main import app
    from fastapi.testclient import TestClient
    from seed_data import DEMO_PASSWORD
    with Session(engine) as db:
        links = db.scalars(select(AdvisorStudentAssignment).order_by(AdvisorStudentAssignment.student_id)).all()
        selected = None
        for link in links:
            advisor = db.get(Advisor, link.advisor_id)
            student = db.get(Student, link.student_id)
            au, su = db.get(User, advisor.user_id), db.get(User, student.user_id)
            if au.is_active and su.is_active and not au.must_change_password and not su.must_change_password:
                selected = (student.student_id, advisor.advisor_id, au.email, su.email)
                break
        check(selected is not None, 'No eligible synthetic advisor/student pair')
    sid, aid, advisor_email, student_email = selected
    with TestClient(app) as client:
        def login(email):
            client.cookies.clear()
            response = client.post('/api/v1/auth/login', json={'email': email, 'password': DEMO_PASSWORD})
            check(response.status_code == 200, 'Synthetic login failed: HTTP ' + str(response.status_code))
            check(not response.json().get('mustChangePassword'), 'Password challenge is not authenticated login')
        login(advisor_email)
        response = client.post(f'/api/v1/advisor/advisees/{sid}/interventions', json={
            'title':'PostgreSQL verification follow-up', 'description':'Review the assignment workload together.',
            'dueDate': (today()+timedelta(days=1)).isoformat()})
        check(response.status_code == 201, 'Create failed: ' + response.text)
        iid = response.json()['id']
        login(student_email)
        response = client.get('/api/v1/students/me/interventions')
        check(response.status_code == 200 and any(r['id']==iid for r in response.json()['interventions']), 'Student cannot see assigned support')
        # Two separate runs, actual PostgreSQL commits and actual internal notices.
        with Session(engine) as db:
            messages_before = db.scalar(select(func.count()).select_from(Message))
            first = reminders.send_support_reminders(db); db.commit()
            middle = db.scalar(select(func.count()).select_from(Message))
        with Session(engine) as db:
            second = reminders.send_support_reminders(db); db.commit()
            messages_after = db.scalar(select(func.count()).select_from(Message))
            check(first >= 1 and second == 0 and middle == messages_after and middle > messages_before, 'Duplicate or missing reminder')
        login(advisor_email)
        path = f'/api/v1/advisor/interventions/{iid}'
        check(client.patch(path,json={'status':'in_progress'}).status_code==200, 'Start failed')
        check(client.patch(path,json={'status':'done'}).status_code==400, 'Missing closure outcome accepted')
        response = client.patch(path,json={'status':'done','outcome':'Reviewed the workload and agreed on a manageable next step.'})
        check(response.status_code==200 and response.json()['closedAt'], 'Closure failed')
        login(student_email)
        shown = next(r for r in client.get('/api/v1/students/me/interventions').json()['interventions'] if r['id']==iid)
        check(shown['status']=='done' and shown['outcome'].startswith('Reviewed the workload'), 'Student closure result differs')
        check(set(shown)=={'id','title','description','dueDate','status','outcome','closedAt'}, 'Unexpected private response fields')
    check(fingerprint(SOURCE) == before, 'Working demo source changed during verification; investigate external writes')
    check(fingerprint(target, ignore_login_timestamp=True) == fingerprint(SOURCE, ignore_login_timestamp=True),
          'Support workflow changed fields other than the expected user login timestamp')
    report = {'source_database': SOURCE, 'test_database': target, 'source_read_only': True,
        'population': before, 'migration_sha256': hashlib.sha256(migration.encode()).hexdigest(),
        'migration_rollback': 'passed', 'migration_repeat': 'passed', 'legacy_record_preserved': True,
        'migration_academic_fingerprints_preserved': True, 'real_cookie_workflow': 'passed',
        'workflow_academic_fields_preserved': True, 'expected_user_mutation': 'last_login_at only',
        'reminder_first_run': first, 'reminder_second_run': second, 'duplicate_notices': 0,
        'shared_database_access': False, 'live_llm_calls': 0}
    (output/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'status':'passed','test_database':target,'students':before['students']['count'],
                     'enrollments':before['enrollments']['count'],'report':str(output/'verification.json')},indent=2))
    engine.dispose()


if __name__ == '__main__':
    main()
