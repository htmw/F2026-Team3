"""Assessment schedule acceptance using guarded disposable PostgreSQL only."""
import csv
import io
from unittest.mock import patch

import pytest
from sqlalchemy import select, func
from database import SessionLocal
from risk_mvp.models import Assessment, AssessmentVersion, Coverage, Link, Activity, Submission
from risk_mvp import service
from services.schedule_imports import HEADER
from test_foundation import assert_envelope
from test_submission_imports import source, restore_import_integration_state, stamp, cutoff, cover, row as submission_row, upload as upload_submission

URL = "/api/v1/admin/imports/schedules"


def row(ids, **changes):
    with SessionLocal() as db:
        oid = db.get(Link, ids["enrollment_id"]).offering_id
    value = dict(offering_id=oid, assessment_id="", label=f"Imported assessment {ids['enrollment_id']}", kind="TMA", version=1,
        due_at=stamp(6), max_score=100, known_at=stamp(0))
    value.update(changes); return value


def upload(client, values):
    output = io.StringIO(); writer = csv.DictWriter(output, fieldnames=HEADER); writer.writeheader(); writer.writerows(values)
    return client.post(URL, content=output.getvalue(), headers={"Content-Type":"text/csv"})


def test_schedule_creates_ids_reuses_identity_and_never_auto_completes(source):
    client, ids = source
    value = row(ids)
    response = upload(client, [value, value]); assert response.status_code == 200, response.text
    data = response.json(); assert (data["created"], data["unchanged"]) == (1, 1)
    aid = data["assessments"][0]["assessmentId"]
    assert aid == data["assessments"][1]["assessmentId"]
    assert data["assessments"][0]["offeringId"] == value["offering_id"]
    again = upload(client, [row(ids, assessment_id=aid)]).json()
    assert (again["created"], again["unchanged"]) == (0, 1)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(AssessmentVersion).where(AssessmentVersion.assessment_id == aid)) == 1
        assert db.scalar(select(func.count()).select_from(Coverage).where(Coverage.enrollment_id == ids["enrollment_id"])) == 0


@pytest.mark.parametrize("changes", [
    {"offering_id":2147483647}, {"assessment_id":2147483647}, {"kind":"quiz"},
    {"label":""}, {"label":"x"*101}, {"version":2}, {"version":"9"*100},
    {"due_at":"2026-09-07"}, {"known_at":stamp(-1)},
    {"max_score":0}, {"max_score":-1}, {"max_score":"NaN"}, {"max_score":"Inf"},
])
def test_invalid_schedule_rows_do_not_create_assessments(source, changes):
    client, ids = source
    value = row(ids, **changes)
    response = upload(client, [value]); assert response.status_code == 200, response.text
    assert response.json()["created"] == 0 and response.json()["skipped"][0]["line"] == 2
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Assessment).where(Assessment.label == value["label"])) == 0


def test_schedule_versions_preserve_earlier_cutoffs_and_types(source):
    client, ids = source
    aid = upload(client, [row(ids)]).json()["assessments"][0]["assessmentId"]
    cover(ids["enrollment_id"])
    with SessionLocal() as db:
        early = service.extract(db, ids["enrollment_id"], cutoff(7))["features"]
        middle = service.extract(db, ids["enrollment_id"], cutoff(14))["features"]
    assert upload(client, [row(ids, assessment_id=aid, due_at=stamp(20))]).json()["skipped"]
    assert upload(client, [row(ids, assessment_id=aid, label="Renamed", version=2, known_at=stamp(10))]).json()["skipped"]
    assert upload(client, [row(ids, assessment_id=aid, kind="Exam", version=2, known_at=stamp(10))]).json()["skipped"]
    assert upload(client, [row(ids, assessment_id=aid, version=2, known_at=stamp(0))]).json()["skipped"]
    response = upload(client, [row(ids, assessment_id=aid, version=2, due_at=stamp(20), known_at=stamp(10))])
    assert response.json()["created"] == 1
    with SessionLocal() as db:
        assert service.extract(db, ids["enrollment_id"], cutoff(7))["features"] == early
        changed = service.extract(db, ids["enrollment_id"], cutoff(14))["features"]
        assert changed["assessments_due"] == middle["assessments_due"] - 1
        assert db.get(Assessment, aid).kind == "TMA"


def test_schedule_maximum_cannot_contradict_known_scores(source):
    client, ids = source
    aid = upload(client, [row(ids)]).json()["assessments"][0]["assessmentId"]
    target = dict(ids, assessment_id=aid)
    assert upload_submission(client, [submission_row(target, status="graded", score=90, grade_available_at=stamp(9))]).json()["created"] == 1
    result = upload(client, [row(ids, assessment_id=aid, version=2, max_score=50, known_at=stamp(10))]).json()
    assert result["created"] == 0 and "submission score" in result["skipped"][0]["reason"]


def test_schedule_excel_returns_worksheet_rows(source):
    from test_integrations import _xlsx
    client, ids = source
    value = row(ids)
    body = _xlsx([HEADER, [], [value[k] for k in HEADER]])
    response = client.post(URL+"?format=xlsx", content=body, headers={"Content-Type":"application/octet-stream"})
    assert response.status_code == 200, response.text
    assert response.json()["assessments"][0]["line"] == 3


def test_imported_exam_is_excluded_from_frozen_coursework_features(source):
    client, ids = source
    cover(ids["enrollment_id"])
    with SessionLocal() as db:
        before = service.extract(db, ids["enrollment_id"], cutoff(7))["features"]
    assert upload(client, [row(ids, kind="Exam")]).json()["created"] == 1
    with SessionLocal() as db:
        assert service.extract(db, ids["enrollment_id"], cutoff(7))["features"] == before


def test_full_imports_use_returned_assessment_id_and_real_model(source):
    from test_source_imports import upload as upload_source, activity, coverage
    client, ids = source
    with SessionLocal() as db:
        for model in (Activity, Coverage, Submission):
            db.query(model).filter(model.enrollment_id == ids["enrollment_id"]).delete()
        db.commit()
    aid = upload(client, [row(ids)]).json()["assessments"][0]["assessmentId"]
    assert upload_submission(client, [submission_row(dict(ids, assessment_id=aid))]).json()["created"] == 1
    assert upload_source(client, "activity", [activity(ids)]).json()["created"] == 1
    assert upload_source(client, "coverage", [coverage(ids, name, 28) for name in ("schedule", "submissions", "activity")], confirmed=True).json()["created"] == 3
    import acadmate_ml.predict as inference
    with SessionLocal() as db, patch('acadmate_ml.predict.predict', wraps=inference.predict) as called, patch('sklearn.pipeline.Pipeline.fit', side_effect=AssertionError("No retraining")):
        result = service.assessment(db, ids["enrollment_id"], cutoff(28))
    assert called.call_count == 1 and result["status"] == "scored_research_demo"
    assert result["evidence"]["submissions"] == 1 and result["top_factors"]


def test_schedule_auth_and_sync_boundaries(source):
    client, ids = source
    assert upload(client, [row(ids)]).status_code == 200
    assert_envelope(client.post('/api/v1/admin/integrations/csv/sync'), 409, "CONFLICT")
    client.post('/api/v1/auth/logout')
    assert_envelope(upload(client, []), 401, "UNAUTHENTICATED")


def test_schedule_rejects_student_and_advisor(client, as_user):
    for role in ("student", "advisor"):
        as_user(role)
        assert_envelope(upload(client, []), 403, "FORBIDDEN")


def test_schedule_missing_storage_returns_conflict(source, monkeypatch):
    from services import schedule_imports
    from types import SimpleNamespace
    client, ids = source
    monkeypatch.setattr(schedule_imports, "inspect", lambda connection: SimpleNamespace(get_table_names=lambda: []))
    assert_envelope(upload(client, [row(ids)]), 409, "CONFLICT")
