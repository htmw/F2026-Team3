import json, os, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, InternalError
from sqlalchemy.orm import Session
from fastapi import FastAPI
from fastapi.testclient import TestClient

from risk_mvp.models import (
    Base,
    Offering,
    Activity,
    Coverage,
    Submission,
    AssessmentVersion,
    Link,
)
from risk_mvp.generate import generate
from risk_mvp.database import engine
from risk_mvp.service import (
    extract,
    assessment,
    insights,
    normalize,
    model_factors,
    InvalidCutoff,
)
from risk_mvp.router import router, read_db
from core.deps import get_current_advisor
from core.errors import register_error_handlers
from models import AdvisorStudentAssignment
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[2]
CUT = datetime.fromisoformat(
    '2027-02-08T23:59:59.999999+00:00'
)


class GeneratorTests(unittest.TestCase):

    def test_determinism_valid_links_and_original_hashes(self):
        import csv

        a = generate()
        b = generate()

        self.assertEqual(a, b)

        source_file = (
            ROOT
            / 'data'
            / 'synthetic'
            / 'enrollments.csv'
        )

        with source_file.open(
            encoding='utf-8-sig',
            newline=''
        ) as file:
            source_rows = list(
                csv.DictReader(file)
            )

            source_ids = {
                int(row['enrollment_id'])
                for row in source_rows
            }

            generated_ids = {
                row['enrollment_id']
                for row in
                a["tables"]["risk_enrollment_offerings"]
            }

            covered_ids = {
                row['enrollment_id']
                for row in
                a["tables"]["risk_source_coverage"]
            }

            self.assertEqual(
                len(source_ids),
                len(source_rows)
            )

            self.assertEqual(
                a["manifest"]["counts"][
                    "risk_enrollment_offerings"
                ],
                len(source_rows),
            )

            self.assertEqual(
                source_ids,
                generated_ids
            )

            self.assertTrue(
                covered_ids
            )

            self.assertTrue(
                covered_ids.issubset(source_ids)
            )

            self.assertGreater(
                a["manifest"]["counts"][
                    "risk_activity_events"
                ],
                1000
            )

    def test_cutoff_validation(self):
        with self.assertRaises(
            InvalidCutoff
        ):
            normalize(
                datetime(
                    2027,
                    2,
                    8
                )
            )

        with self.assertRaises(
            InvalidCutoff
        ):
            normalize(
                CUT.replace(
                    hour=12
                )
            )

    def test_shap_model_explanation(self):
        features = {
            "course_day": 28,
            "course_progress": 0.25,
            "window_days_28d": 28,
            "clicks_7d": 84,
            "clicks_28d": 518,
            "active_days_7d": 4,
            "active_days_28d": 18,
            "engagement_change": -90,
            "days_since_activity": 0,
            "no_activity": 0,
            "assessments_due": 3,
            "submissions_so_far": 3,
            "overdue_assessments": 0,
            "late_submission_rate": 0,
            "days_since_submission": 0,
            "no_submission": 0,
        }

        factors = model_factors(features)

        self.assertEqual(len(factors), 3)

        for factor in factors:
            self.assertIn("feature", factor)
            self.assertIn("label", factor)
            self.assertIn("direction", factor)
            self.assertIn("shap_value", factor)
            self.assertIn("base_value", factor)
            self.assertIn("value", factor)

            self.assertEqual(
                factor["explanation_method"],
                "shap_linear",
            )

            self.assertNotIn(
                "contribution",
                factor,
            )

            self.assertIn(
                factor["direction"],
                (
                    "increases risk",
                    "reduces risk",
                ),
            )

            self.assertIsInstance(
                factor["shap_value"],
                (int, float),
            )

            self.assertIsInstance(
                factor["base_value"],
                (int, float),
            )


@unittest.skipUnless(
    os.getenv('RUN_RISK_DB_TESTS') == 'true',
    'Disposable PostgreSQL test opt-in'
)
class DatabaseTests(unittest.TestCase):

    def setUp(self):
        self.db = Session(
            engine()
        )

        self.eligible = next(
            link.enrollment_id
            for link in self.db.scalars(
                select(Link).where(
                    Link.pattern != 'feed_gap'
                )
            )
            if extract(
                self.db,
                link.enrollment_id,
                CUT
            )['status'] == 'ready'
        )

    def authorized_app(self, student_id):
        """Route/inference fixture: use an existing assignment and this test's session.

        Transaction setup and unauthenticated/foreign access are covered separately.
        """
        advisor_id = self.db.scalar(select(AdvisorStudentAssignment.advisor_id).where(
            AdvisorStudentAssignment.student_id == student_id))
        self.assertIsNotNone(advisor_id, 'The test student needs a canonical advisor assignment')
        app = FastAPI()
        app.include_router(router)
        register_error_handlers(app)
        app.dependency_overrides[get_current_advisor] = lambda: SimpleNamespace(advisor_id=advisor_id)
        app.dependency_overrides[read_db] = lambda: self.db
        return app, advisor_id

    def tearDown(self):
        self.db.rollback()
        self.db.close()

    def test_real_inference_and_descriptive_evidence(self):
        with patch(
            'sklearn.pipeline.Pipeline.fit',
            side_effect=AssertionError(
                'No retraining'
            )
        ):
            result = assessment(
                self.db,
                self.eligible,
                CUT
            )

        # Frozen model should produce
        # a scored research result.
        self.assertEqual(
            result['status'],
            'scored_research_demo'
        )

        # Probability remains valid.
        self.assertTrue(
            0
            <= result[
                'research_risk_probability'
            ]
            <= 1
        )

        # -------------------------
        # SHAP explainability checks
        # -------------------------

        self.assertIn(
            'top_factors',
            result
        )

        top_factors = result[
            'top_factors'
        ]

        # The API exposes the
        # three strongest SHAP factors.
        self.assertEqual(
            len(top_factors),
            3
        )

        for factor in top_factors:
            self.assertIn(
                'feature',
                factor
            )

            self.assertIn(
                'label',
                factor
            )

            self.assertIn(
                'direction',
                factor
            )

            self.assertIn(
                'shap_value',
                factor
            )

            self.assertIn(
                'base_value',
                factor
            )

            self.assertIn(
                'explanation_method',
                factor
            )

            self.assertEqual(
                factor[
                    'explanation_method'
                ],
                'shap_linear'
            )

            # Confirm the previous
            # manually calculated
            # contribution field is gone.
            self.assertNotIn(
                'contribution',
                factor
            )

            self.assertIn(
                factor['direction'],
                (
                    'increases risk',
                    'reduces risk',
                )
            )

            self.assertIsInstance(
                factor['shap_value'],
                (int, float)
            )

            self.assertIsInstance(
                factor['base_value'],
                (int, float)
            )

        # Recommendations should
        # still be generated from
        # the SHAP-ranked factors.
        self.assertIn(
            'recommendations',
            result
        )

        self.assertGreater(
            len(
                result[
                    'recommendations'
                ]
            ),
            0
        )

        # Existing feature checks.
        self.assertEqual(
            extract(
                self.db,
                self.eligible,
                CUT
            )['features']['course_day'],
            (CUT.date() - self.db.get(
                Offering,
                self.db.get(Link, self.eligible).offering_id
            ).starts_at.astimezone(timezone.utc).date()).days
        )

        from services.students import (
            get_student_profile
        )

        self.assertEqual(
            insights(
                self.db,
                101
            )['recorded_gpa'],
            get_student_profile(
                self.db,
                101
            )['student']['gpa']
        )

        self.assertEqual(
            insights(
                self.db,
                101
            )['completed_credits'],
            get_student_profile(
                self.db,
                101
            )['student'][
                'completed_credits'
            ]
        )

    def test_future_events_late_arrivals_grades_and_schedule_revisions_do_not_leak(self):
        before = extract(
            self.db,
            self.eligible,
            CUT
        )['features']

        self.db.add(
            Activity(
                enrollment_id=self.eligible,
                source_event_id='testfuture',
                occurred_at=(
                    CUT
                    + timedelta(days=1)
                ),
                known_at=(
                    CUT
                    + timedelta(days=1)
                ),
                count=999999,
                event_type=(
                    'synthetic_resource_interaction'
                ),
            )
        )

        self.db.add(
            Activity(
                enrollment_id=self.eligible,
                source_event_id='testlate',
                occurred_at=(
                    CUT
                    - timedelta(days=1)
                ),
                known_at=(
                    CUT
                    + timedelta(days=1)
                ),
                count=999999,
                event_type=(
                    'synthetic_resource_interaction'
                ),
            )
        )

        submission = self.db.scalar(
            select(
                Submission
            ).where(
                Submission.enrollment_id
                == self.eligible
            )
        )

        if submission:
            submission.score = 0

        assessment_model = __import__(
            'risk_mvp.models',
            fromlist=['Assessment']
        ).Assessment

        assessment_row = self.db.scalar(
            select(
                AssessmentVersion
            )
            .join(
                assessment_model
            )
            .where(
                assessment_model.offering_id
                == self.db.get(
                    Link,
                    self.eligible
                ).offering_id
            )
        )

        self.db.add(
            AssessmentVersion(
                assessment_id=(
                    assessment_row.assessment_id
                ),
                version=999,
                due_at=(
                    CUT
                    + timedelta(days=100)
                ),
                max_score=100,
                known_at=(
                    CUT
                    + timedelta(days=1)
                ),
            )
        )

        self.db.flush()

        self.assertEqual(
            before,
            extract(
                self.db,
                self.eligible,
                CUT
            )['features']
        )

    def test_missing_feed_preserves_summary_without_scoring(self):
        # Explicitly construct the missing-feed case; the current full-population
        # demo no longer includes a scenario named feed_gap. tearDown rolls back.
        link = self.db.get(Link, self.eligible)
        coverage = self.db.scalar(select(Coverage).where(
            Coverage.enrollment_id == link.enrollment_id,
            Coverage.source == 'activity', Coverage.known_at <= CUT
        ).order_by(Coverage.known_at.desc(), Coverage.id.desc()))
        self.assertIsNotNone(coverage)
        coverage.complete = False
        self.db.flush()

        with patch(
            'risk_mvp.service.MODEL._load',
            side_effect=AssertionError(
                'No model load'
            )
        ):
            result = assessment(
                self.db,
                link.enrollment_id,
                CUT
            )

        self.assertEqual(
            result['status'],
            'unavailable'
        )

        self.assertIsNone(
            result[
                'research_risk_probability'
            ]
        )

        self.assertIsNone(
            result[
                'evidence'
            ]['clicks_7d']
        )

        self.assertIsNotNone(
            result[
                'evidence'
            ]['assessments_due']
        )

    def test_hand_calculated_7_14_28_day_features(self):
        from risk_mvp.models import (
            Offering,
            Assessment,
            History,
        )
        from datetime import timezone

        start = datetime(
            2028,
            1,
            1,
            tzinfo=timezone.utc
        )

        old = self.db.get(
            Link,
            self.eligible
        )

        original = self.db.get(
            Offering,
            old.offering_id
        )

        offering = Offering(
            course_id=original.course_id,
            term='Synthetic test only',
            starts_at=start,
            ends_at=(
                start
                + timedelta(days=112)
            ),
            timezone='UTC',
            known_at=start,
        )

        self.db.add(offering)
        self.db.flush()

        old.offering_id = offering.id
        old.registered_at = start
        old.known_at = start

        self.db.add(
            History(
                enrollment_id=(
                    self.eligible
                ),
                status='in_progress',
                effective_at=start,
                known_at=start,
            )
        )

        assessment_ids = []

        for due in [
            7,
            14,
            35,
        ]:
            row = Assessment(
                offering_id=offering.id,
                label='Test task',
                kind='TMA',
            )

            self.db.add(row)
            self.db.flush()

            self.db.add(
                AssessmentVersion(
                    assessment_id=row.id,
                    version=1,
                    due_at=(
                        start
                        + timedelta(
                            days=due
                        )
                    ),
                    max_score=100,
                    known_at=start,
                )
            )

            assessment_ids.append(
                row.id
            )

        for event_day, count in [
            (1, 1),
            (7, 2),
            (8, 3),
            (14, 4),
            (28, 5),
        ]:
            when = (
                start
                + timedelta(
                    days=event_day,
                    hours=12
                )
            )

            self.db.add(
                Activity(
                    enrollment_id=(
                        self.eligible
                    ),
                    source_event_id=(
                        f'golden-{event_day}'
                    ),
                    occurred_at=when,
                    known_at=when,
                    count=count,
                    event_type=(
                        'synthetic_resource_interaction'
                    ),
                )
            )

        for assessment_id, day in zip(
            assessment_ids,
            [
                7,
                17,
            ]
        ):
            when = (
                start
                + timedelta(
                    days=day,
                    hours=12
                )
            )

            self.db.add(
                Submission(
                    enrollment_id=(
                        self.eligible
                    ),
                    assessment_id=(
                        assessment_id
                    ),
                    version=1,
                    submitted_at=when,
                    known_at=when,
                    status='submitted',
                    is_banked=False,
                )
            )

        for checkpoint in [
            7,
            14,
            28,
        ]:
            cutoff = (
                start
                + timedelta(
                    days=checkpoint + 1
                )
                - timedelta(
                    microseconds=1
                )
            )

            for source in [
                'activity',
                'schedule',
                'submissions',
            ]:
                self.db.add(
                    Coverage(
                        enrollment_id=(
                            self.eligible
                        ),
                        source=source,
                        starts_at=start,
                        through_at=cutoff,
                        known_at=cutoff,
                        complete=True,
                    )
                )

        self.db.flush()

        # Isolate the new offering:
        # prior old-offering submissions
        # are outside its time span.
        from sqlalchemy import delete

        self.db.execute(
            delete(
                Submission
            ).where(
                Submission.enrollment_id
                == self.eligible,
                Submission.assessment_id.not_in(
                    assessment_ids
                )
            )
        )

        def features(day):
            return extract(
                self.db,
                self.eligible,
                start
                + timedelta(
                    days=day + 1
                )
                - timedelta(
                    microseconds=1
                )
            )['features']

        day7 = features(7)
        day14 = features(14)
        day28 = features(28)

        self.assertEqual(
            day7['clicks_7d'],
            3
        )

        self.assertEqual(
            day14['clicks_7d'],
            7
        )

        self.assertEqual(
            day28['clicks_7d'],
            5
        )

        self.assertEqual(
            day28['clicks_28d'],
            15
        )

        self.assertEqual(
            day28[
                'active_days_28d'
            ],
            5
        )

        self.assertEqual(
            day28[
                'engagement_change'
            ],
            5
        )

        self.assertEqual(
            day28[
                'days_since_submission'
            ],
            11
        )

        self.assertEqual(
            day28[
                'late_submission_rate'
            ],
            .5
        )

        self.assertEqual(
            day14[
                'overdue_assessments'
            ],
            1
        )

        self.assertEqual(
            day28[
                'overdue_assessments'
            ],
            0
        )

    def test_fk_and_database_read_only(self):
        with self.assertRaises(
            IntegrityError
        ):
            with self.db.begin_nested():
                self.db.add(
                    Activity(
                        enrollment_id=99999999,
                        source_event_id='orphan',
                        occurred_at=CUT,
                        known_at=CUT,
                        count=1,
                        event_type=(
                            'synthetic_resource_interaction'
                        ),
                    )
                )

                self.db.flush()

        self.db.rollback()

        self.db.execute(
            text(
                'SET TRANSACTION READ ONLY'
            )
        )

        with self.assertRaises(
            InternalError
        ):
            self.db.execute(
                text(
                    "DELETE FROM "
                    "risk_activity_events "
                    "WHERE id=-1"
                )
            )

    def test_api_student_selection_insights_cutoffs_and_actual_model(self):
        enrollments = Base.metadata.tables['enrollments'].c
        student_id = self.db.scalar(select(enrollments.student_id).where(
            enrollments.enrollment_id == self.eligible))
        app, advisor_id = self.authorized_app(student_id)
        expected_students = list(self.db.scalars(select(AdvisorStudentAssignment.student_id).where(
            AdvisorStudentAssignment.advisor_id == advisor_id).order_by(AdvisorStudentAssignment.student_id)))

        with (
            patch.dict(
                os.environ,
                {
                    'ACADMATE_RISK_MVP_ENABLED':
                    'true'
                }
            ),
            TestClient(app) as client
        ):
            response = client.get(
                '/api/v1/research/database/students'
            )

            self.assertEqual(
                response.status_code,
                200
            )

            self.assertEqual(
                [row['student_id'] for row in response.json()['students']],
                expected_students
            )

            response = client.get(
                f'/api/v1/research/database/students/{student_id}/insights'
            )

            self.assertEqual(
                response.status_code,
                200
            )

            response = client.get(
                (
                    '/api/v1/research/database/'
                    f'enrollments/{self.eligible}/'
                    'risk-assessment'
                ),
                params={
                    'cutoff':
                    CUT.isoformat()
                }
            )

            self.assertEqual(
                response.status_code,
                200,
                response.text
            )

            self.assertEqual(
                response.json()[
                    'status'
                ],
                'scored_research_demo'
            )

            self.assertEqual(
                client.get(
                    (
                        '/api/v1/research/database/'
                        'enrollments/999999/'
                        'risk-assessment'
                    ),
                    params={
                        'cutoff':
                        CUT.isoformat()
                    }
                ).status_code,
                404
            )

            self.assertEqual(
                client.get(
                    (
                        '/api/v1/research/database/'
                        f'enrollments/{self.eligible}/'
                        'risk-assessment'
                    ),
                    params={
                        'cutoff':
                        '2027-02-08T12:00:00Z'
                    }
                ).status_code,
                422
            )

    def test_schedule_gap_masks_dependent_evidence(self):
        row = self.db.scalar(
            select(
                Coverage
            ).where(
                Coverage.enrollment_id
                == self.eligible,
                Coverage.source
                == 'schedule',
                Coverage.known_at
                == CUT
            )
        )

        row.complete = False
        self.db.flush()

        result = extract(
            self.db,
            self.eligible,
            CUT
        )

        self.assertEqual(
            result['status'],
            'unavailable'
        )

        for field in [
            'submissions',
            'late_submission_rate',
            'assessment_completion_rate',
            'overdue_assignments',
        ]:
            self.assertIsNone(
                result[
                    'evidence'
                ][field]
            )

        self.assertIsNotNone(
            result[
                'evidence'
            ]['clicks_7d']
        )

        self.assertIn(
            'schedule',
            result['reason']
        )

    def test_ineligible_cutoff_does_not_calculate_features(self):
        from risk_mvp.models import Offering
        from datetime import timezone

        offering = self.db.get(
            Offering,
            self.db.get(
                Link,
                self.eligible
            ).offering_id
        )

        for day, reason in [
            (2, 'day 7'),
            ((offering.ends_at.astimezone(timezone.utc).date() -
              offering.starts_at.astimezone(timezone.utc).date()).days, 'ended'),
        ]:
            cutoff = (
                offering.starts_at
                .astimezone(
                    timezone.utc
                )
                + timedelta(
                    days=day + 1
                )
                - timedelta(
                    microseconds=1
                )
            )

            with patch(
                'acadmate_ml.features.snapshot',
                side_effect=AssertionError(
                    'Must not extract'
                )
            ):
                result = extract(
                    self.db,
                    self.eligible,
                    cutoff
                )

            self.assertEqual(
                result['status'],
                'unavailable'
            )

            self.assertIn(
                reason,
                result['reason']
            )

            self.assertEqual(
                result['evidence'],
                {}
            )

    def test_multiple_active_courses_through_api(self):
        from sqlalchemy import func
        from risk_mvp.models import Offering

        enrollments = (
            Base.metadata.tables[
                'enrollments'
            ]
        )

        student = self.db.scalar(
            select(
                enrollments.c.student_id
            )
            .join(
                Link,
                enrollments.c.enrollment_id
                == Link.enrollment_id
            )
            .where(
                enrollments.c.status
                == 'in_progress',
                Link.pattern
                != 'feed_gap'
            )
            .group_by(
                enrollments.c.student_id
            )
            .having(
                func.count() > 1
            )
        )

        self.assertIsNotNone(
            student
        )

        app, _ = self.authorized_app(student)

        with (
            patch.dict(
                os.environ,
                {
                    'ACADMATE_RISK_MVP_ENABLED':
                    'true'
                }
            ),
            TestClient(app) as client
        ):
            summary = client.get(
                (
                    '/api/v1/research/database/'
                    f'students/{student}/insights'
                )
            ).json()

            self.assertGreater(
                len(
                    summary[
                        'active_enrollments'
                    ]
                ),
                1
            )

            for enrollment in (
                summary[
                    'active_enrollments'
                ]
            ):
                response = client.get(
                    (
                        '/api/v1/research/database/'
                        f'enrollments/'
                        f'{enrollment["enrollment_id"]}/'
                        'risk-assessment'
                    ),
                    params={
                        'cutoff':
                        CUT.isoformat()
                    }
                )

                self.assertEqual(
                    response.status_code,
                    200,
                    response.text
                )

                self.assertEqual(
                    response.json()[
                        'status'
                    ],
                    'scored_research_demo'
                )

    def test_completion_rate_excludes_work_not_yet_due(self):
        from risk_mvp.models import Assessment

        before = extract(
            self.db,
            self.eligible,
            CUT
        )

        assessment_id = (
            self.db.scalar(
                select(
                    AssessmentVersion.assessment_id
                )
                .join(
                    Assessment
                )
                .where(
                    Assessment.offering_id
                    == self.db.get(
                        Link,
                        self.eligible
                    ).offering_id,
                    AssessmentVersion.due_at
                    > CUT
                )
                .order_by(
                    AssessmentVersion.due_at
                )
            )
        )

        self.db.add(
            Submission(
                enrollment_id=(
                    self.eligible
                ),
                assessment_id=(
                    assessment_id
                ),
                version=999,
                submitted_at=CUT,
                known_at=CUT,
                status='submitted',
                is_banked=False,
            )
        )

        self.db.flush()

        after = extract(
            self.db,
            self.eligible,
            CUT
        )

        self.assertEqual(
            before[
                'evidence'
            ][
                'assessment_completion_rate'
            ],
            after[
                'evidence'
            ][
                'assessment_completion_rate'
            ]
        )

        self.assertEqual(
            after[
                'features'
            ][
                'submissions_so_far'
            ],
            before[
                'features'
            ][
                'submissions_so_far'
            ] + 1
        )