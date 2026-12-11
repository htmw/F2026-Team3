"""Risk authorization regressions using only ephemeral SQLite and synthetic identities.

Run with unittest discovery to avoid the PostgreSQL suite's conftest/database reset.
"""
import os
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from core.errors import forbidden, register_error_handlers
from database import get_db
from models import Advisor
from risk_mvp.router import read_db, router


PREFIX = '/api/v1/research/database'
CUTOFF = {'cutoff': '2027-02-08T23:59:59.999999Z'}


class RiskAccessTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', poolclass=StaticPool,
                                    connect_args={'check_same_thread': False})
        self.addCleanup(self.engine.dispose)
        Advisor.__table__.create(self.engine)
        with self.engine.begin() as connection:
            for statement in (
                'CREATE TABLE students (student_id INTEGER PRIMARY KEY, name TEXT)',
                'CREATE TABLE enrollments (enrollment_id INTEGER PRIMARY KEY, student_id INTEGER)',
                'CREATE TABLE advisor_student_assignments (student_id INTEGER PRIMARY KEY, advisor_id INTEGER, updated_at DATETIME)',
                "INSERT INTO students VALUES (1, 'Assigned student'), (2, 'Other student'), (3, 'Unassigned student')",
                'INSERT INTO enrollments VALUES (101, 1), (102, 2), (103, 3)',
                'INSERT INTO advisor_student_assignments VALUES (1, 1, NULL), (2, 2, NULL)',
                'INSERT INTO advisors (advisor_id, user_id, capacity) VALUES (1, 11, 40), (2, 12, 40), (3, 13, 40)',
            ):
                connection.execute(text(statement))
        self.db = Session(self.engine)
        self.addCleanup(self.db.close)
        self.app = FastAPI()
        register_error_handlers(self.app)
        self.app.include_router(router)
        self.app.dependency_overrides[get_db] = lambda: self.db
        self.read_calls = 0

        def read():
            self.read_calls += 1
            return self.db

        self.app.dependency_overrides[read_db] = read
        identities = {
            'advisor-one': ('advisor', 11, True),
            'advisor-two': ('advisor', 12, True),
            'empty-advisor': ('advisor', 13, True),
            'student': ('student', 21, True),
            'admin': ('admin', 31, True),
            'inactive': ('advisor', 11, False),
        }

        def identity(db, token):
            values = identities.get(token)
            return SimpleNamespace(role=values[0], user_id=values[1], is_active=values[2]) if values else None

        auth_patch = patch('core.deps.auth.user_from_token', side_effect=identity)
        self.auth = auth_patch.start()
        self.addCleanup(auth_patch.stop)
        inference_patch = patch('risk_mvp.router.assessment', return_value={
            'status': 'unavailable', 'research_risk_probability': None})
        self.inference = inference_patch.start()
        self.addCleanup(inference_patch.stop)
        insights_patch = patch('risk_mvp.router.insights', side_effect=lambda db, sid: {'student_id': sid})
        self.insights = insights_patch.start()
        self.addCleanup(insights_patch.stop)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def sign_in(self, token='advisor-one'):
        from core.config import settings
        self.client.cookies.set(settings.SESSION_COOKIE, token)

    def test_anonymous_and_invalid_sessions_are_denied_before_source_reads(self):
        for token in (None, 'expired', 'inactive'):
            self.client.cookies.clear()
            if token:
                self.sign_in(token)
            for path in ('/students', '/students/1/insights', '/enrollments/101/risk-assessment'):
                with self.subTest(token=token, path=path):
                    response = self.client.get(PREFIX + path, params=CUTOFF)
                    self.assertEqual(response.status_code, 401, response.text)
                    self.assertEqual(response.json()['error']['code'], 'UNAUTHENTICATED')
        self.assertEqual(self.read_calls, 0)
        self.inference.assert_not_called()
        self.insights.assert_not_called()

    def test_student_and_admin_cannot_use_advisor_risk_routes(self):
        for role in ('student', 'admin'):
            self.sign_in(role)
            for path in ('/students', '/students/1/insights', '/enrollments/101/risk-assessment'):
                with self.subTest(role=role, path=path):
                    response = self.client.get(PREFIX + path, params=CUTOFF)
                    self.assertEqual(response.status_code, 403, response.text)
                    self.assertEqual(response.json()['error']['code'], 'FORBIDDEN')
        self.assertEqual(self.read_calls, 0)
        self.inference.assert_not_called()

    def test_each_advisor_sees_only_assigned_students(self):
        for token, students in (
            ('advisor-one', [{'student_id': 1, 'name': 'Assigned student'}]),
            ('advisor-two', [{'student_id': 2, 'name': 'Other student'}]),
            ('empty-advisor', []),
        ):
            self.sign_in(token)
            response = self.client.get(PREFIX + '/students')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), {'students': students})

    def test_assigned_student_insights_and_assessment_preserve_response(self):
        self.sign_in()
        self.assertEqual(self.client.get(PREFIX + '/students/1/insights').json(), {'student_id': 1})
        response = self.client.get(PREFIX + '/enrollments/101/risk-assessment', params=CUTOFF)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['status'], 'unavailable')
        self.assertIsNone(response.json()['research_risk_probability'])
        self.inference.assert_called_once()

    def test_foreign_and_unassigned_records_are_denied_without_inference(self):
        self.sign_in()
        for sid, eid in ((2, 102), (3, 103)):
            for path in (f'/students/{sid}/insights', f'/enrollments/{eid}/risk-assessment'):
                response = self.client.get(PREFIX + path, params=CUTOFF)
                self.assertEqual(response.status_code, 403, response.text)
                self.assertEqual(response.json()['error']['code'], 'FORBIDDEN')
        self.inference.assert_not_called()
        self.insights.assert_not_called()

    def test_reassignment_revokes_old_advisor_access(self):
        self.sign_in()
        self.assertEqual(self.client.get(PREFIX + '/students/1/insights').status_code, 200)
        self.db.execute(text('UPDATE advisor_student_assignments SET advisor_id=2 WHERE student_id=1'))
        self.db.commit()
        self.db.expire_all()
        self.assertEqual(self.client.get(PREFIX + '/students/1/insights').status_code, 403)
        self.assertEqual(self.client.get(PREFIX + '/enrollments/101/risk-assessment', params=CUTOFF).status_code, 403)
        self.sign_in('advisor-two')
        self.assertEqual(self.client.get(PREFIX + '/enrollments/101/risk-assessment', params=CUTOFF).status_code, 200)

    def test_unknown_ids_and_invalid_parameters_keep_existing_error_status(self):
        self.sign_in()
        for path in ('/students/999/insights', '/enrollments/999/risk-assessment'):
            response = self.client.get(PREFIX + path, params=CUTOFF)
            self.assertEqual(response.status_code, 404, response.text)
            self.assertEqual(response.json()['error']['code'], 'NOT_FOUND')
        for eid in ('zero', '0', '-1'):
            self.assertEqual(self.client.get(PREFIX + f'/enrollments/{eid}/risk-assessment', params=CUTOFF).status_code, 422)
        self.assertEqual(self.client.get(PREFIX + '/enrollments/101/risk-assessment').status_code, 422)
        self.inference.assert_not_called()

    def test_disabled_feature_and_missing_artifacts_stay_unavailable(self):
        self.sign_in()
        del self.app.dependency_overrides[read_db]
        with patch.dict(os.environ, {'ACADMATE_RISK_MVP_ENABLED': 'false'}):
            self.assertEqual(self.client.get(PREFIX + '/students').status_code, 503)
        self.app.dependency_overrides[read_db] = lambda: self.db
        self.inference.side_effect = FileNotFoundError('test-only missing artifact')
        with self.assertLogs('risk_mvp.router', level='ERROR'):
            self.assertEqual(self.client.get(PREFIX + '/enrollments/101/risk-assessment', params=CUTOFF).status_code, 503)

    def test_read_only_dependency_preserves_authorization_and_validation_errors(self):
        from fastapi.exceptions import RequestValidationError
        for error in (forbidden(), RequestValidationError([])):
            dependency = read_db()
            with patch.dict(os.environ, {'ACADMATE_RISK_MVP_ENABLED': 'true'}), patch('risk_mvp.router.SessionLocal'):
                next(dependency)
                with self.assertRaises(type(error)):
                    dependency.throw(error)

    def test_risk_reads_use_a_separate_read_only_repeatable_snapshot(self):
        del self.app.dependency_overrides[read_db]
        self.sign_in()
        risk_db = MagicMock()
        risk_db.execute.return_value.mappings.return_value = iter([])
        with patch.dict(os.environ, {'ACADMATE_RISK_MVP_ENABLED': 'true'}), patch('risk_mvp.router.SessionLocal') as sessions:
            sessions.return_value.__enter__.return_value = risk_db
            response = self.client.get(PREFIX + '/students')
        self.assertEqual(response.status_code, 200, response.text)
        risk_db.connection.assert_called_once_with(execution_options={'isolation_level': 'REPEATABLE READ'})
        self.assertEqual(str(risk_db.execute.call_args_list[0].args[0]), 'SET TRANSACTION READ ONLY')
        sessions.return_value.__exit__.assert_called_once()

    @unittest.skipUnless(os.getenv('ACADMATE_ARTIFACT_ROOT'), 'Verified local artifact root opt-in')
    def test_authorized_http_invokes_frozen_model_and_shap_without_training(self):
        from risk_mvp import service
        from services.research_predictions import PredictionService
        from acadmate_ml.simulated_lms import build
        from acadmate_ml.predict import predict
        artifact_root = Path(os.environ['ACADMATE_ARTIFACT_ROOT'])
        source = Path(__file__).resolve().parents[2]
        self.assertEqual(
            json.loads((source / 'ml/configs/FINAL_EXPERIMENT_V1.json').read_text()),
            json.loads((artifact_root / 'ml/configs/FINAL_EXPERIMENT_V1.json').read_text()))
        document = build(json.loads((artifact_root / 'ml/fixtures/simulated_lms/events.json').read_text()),
                         artifact_root / 'data/synthetic')
        features = next(row for row in document['rows'] if row['enrollment_id'] == '20014')
        features = dict(features, student_id=1)
        self.sign_in()
        with patch.object(service, 'MODEL', PredictionService(artifact_root)), \
                patch.object(service, 'extract', return_value=features), \
                patch('risk_mvp.router.assessment', wraps=service.assessment), \
                patch('acadmate_ml.predict.predict', wraps=predict) as actual_predict, \
                patch('sklearn.pipeline.Pipeline.fit', side_effect=AssertionError('No retraining')):
            response = self.client.get(PREFIX + '/enrollments/101/risk-assessment', params=CUTOFF)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result['status'], 'scored_research_demo')
        self.assertAlmostEqual(result['research_risk_probability'], 0.3783828964249184, places=12)
        self.assertEqual(len(result['top_factors']), 3)
        self.assertTrue(all(factor['explanation_method'] == 'shap_linear' for factor in result['top_factors']))
        actual_predict.assert_called_once()


class MainRouteRegistrationTests(unittest.TestCase):
    def test_existing_and_risk_routes_remain_registered_without_duplicates(self):
        from main import app
        from fastapi.routing import APIRoute
        operations = [(route.path, method) for route in app.routes if isinstance(route, APIRoute)
                      for method in route.methods]
        self.assertEqual(len(operations), len(set(operations)), 'Duplicate route registration')
        paths = app.openapi()['paths']
        for path in ('/api/v1/students/me/dashboard', '/api/v1/advisor/dashboard',
                     '/api/v1/admin/knowledge', PREFIX + '/students',
                     PREFIX + '/students/{student_id}/insights',
                     PREFIX + '/enrollments/{enrollment_id}/risk-assessment'):
            self.assertIn(path, paths)


if __name__ == '__main__':
    unittest.main()
