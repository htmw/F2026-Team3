"""Submission ingestion acceptance on the guarded fresh PostgreSQL test database."""
import csv
import io
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import select, func
from conftest import login
from database import SessionLocal, engine
from models import Course, Enrollment, Student, Integration, IntegrationEvent
from risk_mvp.models import Base, RISK_TABLES, Offering, Link, Assessment, AssessmentVersion, Submission, Coverage, History, Activity
from risk_mvp import service
from services.submission_imports import HEADER
from test_foundation import assert_envelope

URL = "/api/v1/admin/imports/submissions"
START = datetime(2026, 9, 1, tzinfo=timezone.utc)


def stamp(day):
    return (START + timedelta(days=day)).isoformat()


def cutoff(day):
    return START + timedelta(days=day + 1, microseconds=-1)


@pytest.fixture(autouse=True)
def restore_import_integration_state():
    with SessionLocal() as db:
        current = db.get(Integration, "csv")
        saved = {key:getattr(current, key) for key in ("enabled", "config", "last_error", "last_sync_at")}
        last = db.scalar(select(func.max(IntegrationEvent.id))) or 0
    yield
    with SessionLocal() as db:
        current = db.get(Integration, "csv")
        for key, value in saved.items():
            setattr(current, key, value)
        db.query(IntegrationEvent).filter(IntegrationEvent.integration_id == "csv", IntegrationEvent.id > last).delete()
        db.commit()


@pytest.fixture
def source(client, make_user):
    # Only the disposable DB named by guarded conftest; never the application's database.
    Base.metadata.create_all(engine, tables=RISK_TABLES)
    user = make_user("student")
    with SessionLocal() as db:
        course = db.scalar(select(Course).where(Course.course_code == "CS 600"))
        student = Student(user_id=user.user_id, name=user.name, email=user.email, program_id=1)
        db.add(student); db.flush()
        enrollment = Enrollment(student_id=student.student_id, course_id=course.course_id, term="Fall 2026", status="in_progress")
        db.add(enrollment); db.flush()
        offering = db.scalar(select(Offering).where(Offering.course_id == course.course_id, Offering.term == "Fall 2026"))
        if offering is None:
            offering = Offering(course_id=course.course_id, term="Fall 2026", starts_at=START,
                ends_at=START+timedelta(days=120), timezone="UTC", known_at=START)
            db.add(offering); db.flush()
        db.add(Link(enrollment_id=enrollment.enrollment_id, offering_id=offering.id, registered_at=START, known_at=START, pattern="import_acceptance"))
        assessment = Assessment(offering_id=offering.id, label="Import acceptance coursework", kind="TMA")
        db.add(assessment); db.flush()
        db.add(AssessmentVersion(assessment_id=assessment.id, version=1, due_at=START+timedelta(days=6), max_score=100, known_at=START))
        db.add(History(enrollment_id=enrollment.enrollment_id, status="in_progress", effective_at=START, known_at=START))
        db.add(Activity(enrollment_id=enrollment.enrollment_id, source_event_id=f"acceptance-{enrollment.enrollment_id}",
            occurred_at=START+timedelta(days=2), known_at=START+timedelta(days=2), count=3, event_type="synthetic_resource_interaction"))
        db.commit()
        result = {"enrollment_id":enrollment.enrollment_id, "assessment_id":assessment.id}
    assert login(client, "jordan.lee@pac.edu").status_code == 200
    return client, result


def row(ids, **changes):
    value = dict(ids, version=1, submitted_at=stamp(8), known_at=stamp(9), grade_available_at="", score="", status="submitted", is_banked="false")
    value.update(changes)
    return value


def upload(client, rows):
    output = io.StringIO(); writer = csv.DictWriter(output, fieldnames=HEADER)
    writer.writeheader(); writer.writerows(rows)
    return client.post(URL, content=output.getvalue(), headers={"Content-Type":"text/csv"})


def cover(eid, complete=True):
    with SessionLocal() as db:
        for day in (7, 14, 28):
            for name in ("schedule", "activity", "submissions"):
                db.add(Coverage(enrollment_id=eid, source=name, starts_at=START, through_at=cutoff(day), known_at=cutoff(day), complete=complete))
        db.commit()


def test_submission_versions_are_idempotent_and_conflicts_preserve_original(source):
    client, ids = source
    first = row(ids)
    response = upload(client, [first, first]); assert response.status_code == 200, response.text
    assert response.json()["created"] == 1 and response.json()["unchanged"] == 1
    assert upload(client, [row(ids, known_at=stamp(10))]).json()["skipped"]
    assert upload(client, [row(ids, version=2, known_at=stamp(20), grade_available_at=stamp(18), score=0, status="graded")]).json()["created"] == 1
    with SessionLocal() as db:
        versions = db.scalars(select(Submission).where(Submission.enrollment_id == ids["enrollment_id"]).order_by(Submission.version)).all()
        assert len(versions) == 2 and versions[0].known_at == START+timedelta(days=9)
        assert versions[0].score is None and versions[1].score == 0


@pytest.mark.parametrize("changes", [
    {"submitted_at":"2026-09-09"}, {"known_at":stamp(7)}, {"version":3},
    {"version":"9"*100}, {"status":"missed"}, {"is_banked":"maybe"},
    {"score":70}, {"status":"graded", "score":70},
    {"status":"graded", "score":"NaN", "grade_available_at":stamp(9)},
    {"status":"graded", "score":101, "grade_available_at":stamp(9)},
    {"status":"graded", "score":70, "grade_available_at":stamp(10)},
    {"assessment_id":2147483647}, {"enrollment_id":2147483647},
])
def test_invalid_submission_rows_are_reported_without_writes(source, changes):
    client, ids = source
    response = upload(client, [row(ids, **changes)])
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 0
    assert response.json()["skipped"][0]["line"] == 2
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Submission).where(Submission.enrollment_id == ids["enrollment_id"])) == 0


def test_submissions_reach_asof_features_without_future_leakage_or_auto_coverage(source):
    client, ids = source
    assert upload(client, [row(ids)]).json()["created"] == 1
    with SessionLocal() as db:
        snapshot = service.extract(db, ids["enrollment_id"], cutoff(14))
        assert snapshot["status"] == "unavailable" and snapshot["features"] is None
        assert db.scalar(select(func.count()).select_from(Coverage).where(Coverage.enrollment_id == ids["enrollment_id"])) == 0
    cover(ids["enrollment_id"])
    with SessionLocal() as db:
        before = service.extract(db, ids["enrollment_id"], cutoff(7))
        after = service.extract(db, ids["enrollment_id"], cutoff(14))
        assert before["features"]["submissions_so_far"] == 0
        assert after["features"]["submissions_so_far"] == 1
        assert before["features"]["overdue_assessments"] > after["features"]["overdue_assessments"]
        features = after["features"]
    assert upload(client, [row(ids, version=2, known_at=stamp(20), grade_available_at=stamp(18), score=75, status="graded")]).json()["created"] == 1
    with SessionLocal() as db:
        assert service.extract(db, ids["enrollment_id"], cutoff(14))["features"] == features
        assert service.extract(db, ids["enrollment_id"], cutoff(14))["evidence"]["released_scores"] == []
        assert service.extract(db, ids["enrollment_id"], cutoff(28))["evidence"]["released_scores"][0]["score"] == 75


def test_submission_import_invokes_real_frozen_inference(source):
    client, ids = source
    assert upload(client, [row(ids)]).json()["created"] == 1
    cover(ids["enrollment_id"])
    import acadmate_ml.predict as inference
    with SessionLocal() as db, patch('acadmate_ml.predict.predict', wraps=inference.predict) as called, patch('sklearn.pipeline.Pipeline.fit', side_effect=AssertionError("No retraining")):
        result = service.assessment(db, ids["enrollment_id"], cutoff(28))
    assert called.call_count == 1
    assert result["status"] == "scored_research_demo"
    assert 0 <= result["research_risk_probability"] <= 1


def test_submission_excel_uses_same_rules(source):
    from test_integrations import _xlsx
    client, ids = source
    value = row(ids)
    body = _xlsx([HEADER, [value[k] for k in HEADER]])
    response = client.post(URL+"?format=xlsx", content=body, headers={"Content-Type":"application/octet-stream"})
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 1


def test_submission_import_requires_admin(client, as_user):
    assert_envelope(upload(client, []), 401, "UNAUTHENTICATED")
    for role in ("student", "advisor"):
        as_user(role)
        assert_envelope(upload(client, []), 403, "FORBIDDEN")


def test_missing_submission_storage_returns_conflict_without_creating_tables(client, monkeypatch):
    from services import submission_imports
    from types import SimpleNamespace
    assert login(client, "jordan.lee@pac.edu").status_code == 200
    monkeypatch.setattr(submission_imports, "inspect", lambda connection: SimpleNamespace(get_table_names=lambda: []))
    assert_envelope(upload(client, []), 409, "CONFLICT")



def test_latest_sync_does_not_replay_an_older_academic_file(source):
    client, ids = source
    assert upload(client, [row(ids)]).json()["created"] == 1
    error = assert_envelope(client.post("/api/v1/admin/integrations/csv/sync"), 409, "CONFLICT")
    assert "Re-upload" in error["message"]


def test_cross_offering_submission_is_skipped(source):
    client, ids = source
    with SessionLocal() as db:
        linked = db.get(Link, ids["enrollment_id"])
        wrong = Offering(course_id=db.get(Offering, linked.offering_id).course_id, term=f"Other-{ids['enrollment_id']}",
            starts_at=START, ends_at=START+timedelta(days=100), known_at=START, timezone="UTC")
        db.add(wrong); db.flush()
        assessment = Assessment(offering_id=wrong.id, label="Different offering", kind="TMA")
        db.add(assessment); db.commit(); aid = assessment.id
    result = upload(client, [row(ids, assessment_id=aid)]).json()
    assert result["created"] == 0 and "same course offering" in result["skipped"][0]["reason"]
