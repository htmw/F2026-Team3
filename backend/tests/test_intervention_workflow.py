"""Persisted advisor/student support workflow on ephemeral SQLite, without PostgreSQL."""
import unittest
from datetime import timezone
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text, func, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from core.config import settings
from core.errors import register_error_handlers
from database import get_db
from models import (User, Student, Advisor, AdvisorStudentAssignment, AcademicIntervention,
                    AdvisorNote, Conversation, ConversationParticipant, Message, SystemSetting, AuditEvent)
from routers.advisor import router as advisor_router
from routers.students import router as student_router


ADVISOR = '/api/v1/advisor'
STUDENT = '/api/v1/students/me/interventions'


class InterventionWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', poolclass=StaticPool,
                                    connect_args={'check_same_thread': False})
        self.addCleanup(self.engine.dispose)
        for model in (User, Student, Advisor, AdvisorStudentAssignment, AcademicIntervention,
                      AdvisorNote, Conversation, ConversationParticipant, Message, SystemSetting):
            model.__table__.create(self.engine)
        # SQLite requires INTEGER for generated row IDs; the production table is unchanged.
        with self.engine.begin() as connection:
            connection.execute(text('''CREATE TABLE audit_events (
                id INTEGER PRIMARY KEY, at DATETIME NOT NULL, actor_id INTEGER, actor_label TEXT,
                actor_role TEXT, action TEXT, summary TEXT, target_type TEXT, target_id TEXT,
                changes JSON, ip TEXT, result TEXT, error TEXT)'''))
        with Session(self.engine) as db:
            for uid, role in ((1, 'advisor'), (2, 'advisor'), (3, 'student'), (4, 'student'), (5, 'admin')):
                db.add(User(user_id=uid, name=f'Synthetic {uid}', first_name='Synthetic',
                            email=f'synthetic-{uid}@example.test', role=role))
            db.add_all([Advisor(advisor_id=1, user_id=1), Advisor(advisor_id=2, user_id=2),
                        Student(student_id=101, user_id=3, name='Student one', email='s1@example.test', program_id=1),
                        Student(student_id=102, user_id=4, name='Student two', email='s2@example.test', program_id=1)])
            db.flush()
            db.add_all([AdvisorStudentAssignment(student_id=101, advisor_id=1),
                        AdvisorStudentAssignment(student_id=102, advisor_id=2),
                        AdvisorNote(student_id=101, author_id=1, text='PRIVATE NOTE MUST NEVER LEAK')])
            db.commit()
        self.app = FastAPI()
        register_error_handlers(self.app)
        self.app.include_router(advisor_router)
        self.app.include_router(student_router)

        def database():
            with Session(self.engine) as db:
                # SQLite strips offsets; the production PostgreSQL columns retain UTC.
                def restore_utc(session, row):
                    if isinstance(row, Conversation) and row.last_message_at.tzinfo is None:
                        row.last_message_at = row.last_message_at.replace(tzinfo=timezone.utc)
                event.listen(db, 'loaded_as_persistent', restore_utc)
                yield db

        self.app.dependency_overrides[get_db] = database
        identities = {'advisor-one': 1, 'advisor-two': 2, 'student-one': 3, 'student-two': 4, 'admin': 5}
        auth = patch('core.deps.auth.user_from_token', side_effect=lambda db, token: db.get(User, identities[token]) if token in identities else None)
        auth.start()
        self.addCleanup(auth.stop)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)

    def sign_in(self, token):
        self.client.cookies.clear()
        if token:
            self.client.cookies.set(settings.SESSION_COOKIE, token)

    def create(self, **fields):
        self.sign_in('advisor-one')
        response = self.client.post(ADVISOR + '/advisees/101/interventions', json={
            'title': 'Attend a tutoring session', 'description': 'Bring the questions from your last assignment.',
            'dueDate': '2026-12-01', **fields})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_create_student_visibility_and_persisted_progress_with_notices_and_audit(self):
        item = self.create(title='  Attend a tutoring session  ')
        self.assertEqual(item['title'], 'Attend a tutoring session')
        for status in ('open', 'in_progress', 'done'):
            if status != 'open':
                self.sign_in('advisor-one')
                response = self.client.patch(ADVISOR + f"/interventions/{item['id']}", json={'status': status, **({'outcome': 'Reviewed the workload and agreed on the next step.'} if status == 'done' else {})})
                self.assertEqual(response.status_code, 200, response.text)
            self.sign_in('student-one')
            response = self.client.get(STUDENT)
            self.assertEqual(response.status_code, 200, response.text)
            shown = response.json()['interventions']
            self.assertEqual(len(shown), 1)
            self.assertEqual(shown[0]['status'], status)
            self.assertEqual(shown[0]['dueDate'], '2026-12-01')
            self.assertEqual(set(shown[0]), {'id', 'title', 'description', 'dueDate', 'status', 'outcome', 'closedAt'})
            self.assertNotIn('PRIVATE NOTE', response.text)
        with Session(self.engine) as db:
            self.assertEqual(db.get(AcademicIntervention, item['id']).status, 'done')
            self.assertEqual(db.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all(),
                             ['intervention.create', 'intervention.update', 'intervention.update'])
            self.assertEqual(db.scalar(select(func.count()).select_from(Message)), 3)
            self.assertEqual(db.scalars(select(ConversationParticipant.user_id)).all(), [3])

    def test_other_student_cannot_read_or_update_another_students_support(self):
        item = self.create()
        self.sign_in('student-two')
        self.assertEqual(self.client.get(STUDENT).json(), {'interventions': []})
        for path in (STUDENT + f"/{item['id']}", ADVISOR + f"/interventions/{item['id']}"):
            self.assertIn(self.client.patch(path, json={'status': 'done'}).status_code, (403, 404, 405))
        # Neither a query parameter nor a body can select another student's identity.
        self.assertEqual(self.client.get(STUDENT, params={'student_id': 101}).json(), {'interventions': []})

    def test_role_and_session_requirements(self):
        for token, code in ((None, 401), ('expired', 401), ('advisor-one', 403), ('admin', 403)):
            self.sign_in(token)
            self.assertEqual(self.client.get(STUDENT).status_code, code)
        for token, code in ((None, 401), ('student-one', 403), ('admin', 403)):
            self.sign_in(token)
            self.assertEqual(self.client.post(ADVISOR + '/advisees/101/interventions', json={'title': 'Test'}).status_code, code)

    def test_unassigned_advisor_cannot_read_edit_or_create(self):
        item = self.create()
        self.sign_in('advisor-two')
        self.assertEqual(self.client.get(ADVISOR + '/advisees/101/interventions').status_code, 403)
        self.assertEqual(self.client.patch(ADVISOR + f"/interventions/{item['id']}", json={'title': 'Changed'}).status_code, 403)
        self.assertEqual(self.client.post(ADVISOR + '/advisees/101/interventions', json={'title': 'Wrong student'}).status_code, 403)

    def test_reassignment_preserves_support_history_and_revokes_old_advisor(self):
        item = self.create()
        with Session(self.engine) as db:
            db.get(AdvisorStudentAssignment, 101).advisor_id = 2
            db.commit()
        self.sign_in('advisor-one')
        self.assertEqual(self.client.get(ADVISOR + '/advisees/101/interventions').status_code, 403)
        self.assertEqual(self.client.patch(ADVISOR + f"/interventions/{item['id']}", json={'status': 'in_progress'}).status_code, 403)
        self.sign_in('advisor-two')
        self.assertEqual(self.client.get(ADVISOR + '/advisees/101/interventions').json()['interventions'][0]['id'], item['id'])
        changed = self.client.patch(ADVISOR + f"/interventions/{item['id']}", json={'status': 'in_progress'})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()['advisorId'], 1, 'Original authorship must be preserved')
        self.sign_in('student-one')
        self.assertEqual(self.client.get(STUDENT).json()['interventions'][0]['status'], 'in_progress')

    def test_invalid_transitions_do_not_change_status_or_emit_notices(self):
        item = self.create()
        for status, code in (('done', 400), ('invalid', 422), ('', 422)):
            response = self.client.patch(ADVISOR + f"/interventions/{item['id']}", json={'status': status, **({'outcome': 'Reviewed the workload and agreed on the next step.'} if status == 'done' else {})})
            self.assertEqual(response.status_code, code, response.text)
        with Session(self.engine) as db:
            self.assertEqual(db.get(AcademicIntervention, item['id']).status, 'open')
            self.assertEqual(db.scalar(select(func.count()).select_from(Message)), 1)
            self.assertEqual(db.scalar(select(func.count()).select_from(AuditEvent)), 1)

    def test_edits_and_noop_updates_are_consistent_and_do_not_duplicate_notices(self):
        item = self.create()
        path = ADVISOR + f"/interventions/{item['id']}"
        update = {'title': 'Discuss workload', 'description': None, 'dueDate': None}
        self.assertEqual(self.client.patch(path, json=update).status_code, 200)
        self.assertEqual(self.client.patch(path, json=update).status_code, 200)
        self.assertEqual(self.client.patch(path, json={}).status_code, 200)
        self.sign_in('student-one')
        shown = self.client.get(STUDENT).json()['interventions'][0]
        self.assertEqual((shown['title'], shown['description'], shown['dueDate']), ('Discuss workload', None, None))
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(Message)), 2)
            self.assertEqual(db.scalar(select(func.count()).select_from(AuditEvent)), 2)

    def test_input_validation_unknown_ids_and_private_fields(self):
        self.sign_in('advisor-one')
        path = ADVISOR + '/advisees/101/interventions'
        for body in ({'title': '   '}, {'title': ''}, {'title': 'x' * 201}, {'title': 'Valid', 'description': 'x' * 2001},
                     {'title': 'Valid', 'dueDate': 'not-a-date'}):
            self.assertEqual(self.client.post(path, json=body).status_code, 422)
        self.assertEqual(self.client.patch(ADVISOR + '/interventions/999', json={'status': 'in_progress'}).status_code, 404)
        item = self.create()
        self.assertEqual(self.client.patch(ADVISOR + f"/interventions/{item['id']}", json={'title': '  '}).status_code, 422)
        self.sign_in('student-one')
        self.assertEqual(self.client.patch(STUDENT + f"/{item['id']}", json={'status': 'done'}).status_code, 404)

    def test_notification_failure_rolls_back_action_and_audit(self):
        self.sign_in('advisor-one')
        with patch('services.interventions.messages.notify', side_effect=RuntimeError('Synthetic notice failure')), \
                self.assertLogs('acadmate', level='ERROR'):
            response = self.client.post(ADVISOR + '/advisees/101/interventions', json={'title': 'Must roll back'})
        self.assertEqual(response.status_code, 500)
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(AcademicIntervention)), 0)
            self.assertEqual(db.scalar(select(func.count()).select_from(AuditEvent)), 0)

    def test_completed_actions_remain_visible_after_open_actions_and_cannot_reopen(self):
        completed = self.create()
        path = ADVISOR + f"/interventions/{completed['id']}"
        for status in ('in_progress', 'done'):
            self.assertEqual(self.client.patch(path, json={'status': status, **({'outcome': 'Reviewed the workload and agreed on the next step.'} if status == 'done' else {})}).status_code, 200)
        active = self.create(title='Plan the next study session')
        advisor_rows = self.client.get(ADVISOR + '/advisees/101/interventions').json()['interventions']
        self.assertEqual([row['id'] for row in advisor_rows], [active['id'], completed['id']])
        for status in ('open', 'in_progress'):
            self.assertEqual(self.client.patch(path, json={'status': status, **({'outcome': 'Reviewed the workload and agreed on the next step.'} if status == 'done' else {})}).status_code, 400)
        self.sign_in('student-one')
        student_rows = self.client.get(STUDENT).json()['interventions']
        self.assertEqual([row['id'] for row in student_rows], [active['id'], completed['id']])


if __name__ == '__main__':
    unittest.main()
