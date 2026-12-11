"""Activity and coverage acceptance; only guarded disposable PostgreSQL tests."""
import csv
import io
from unittest.mock import patch

import pytest
from sqlalchemy import select, func
from database import SessionLocal
from models import AuditEvent
from risk_mvp import service
from risk_mvp.models import Activity, Coverage, Submission
from services.source_imports import ACTIVITY_HEADER, COVERAGE_HEADER
from test_foundation import assert_envelope
from test_submission_imports import source, restore_import_integration_state, stamp, cutoff, row as submission_row, upload as upload_submission

BASE = "/api/v1/admin/imports/"
HEADERS = {"activity":ACTIVITY_HEADER, "coverage":COVERAGE_HEADER}


@pytest.fixture
def empty_source(source):
    client, ids = source
    with SessionLocal() as db:
        for model in (Activity, Coverage, Submission):
            db.query(model).filter(model.enrollment_id == ids["enrollment_id"]).delete()
        db.commit()
    return client, ids


def activity(ids, **changes):
    data = dict(enrollment_id=ids["enrollment_id"], source_event_id=f"activity-import-{ids['enrollment_id']}",
        occurred_at=stamp(2), known_at=stamp(2), count=5, event_type="synthetic_resource_interaction")
    data.update(changes); return data


def coverage(ids, source="activity", day=7, **changes):
    data = dict(enrollment_id=ids["enrollment_id"], source=source, starts_at=stamp(0), through_at=cutoff(day).isoformat(),
        known_at=cutoff(day).isoformat(), complete="true", evidence_reference=f"synthetic-manifest:{ids['enrollment_id']}:{source}:{day}")
    data.update(changes); return data


def upload(client, kind, rows, confirmed=False):
    output = io.StringIO(); writer = csv.DictWriter(output, fieldnames=HEADERS[kind]); writer.writeheader(); writer.writerows(rows)
    return client.post(BASE+kind, params={"confirmed":str(confirmed).lower()}, content=output.getvalue(), headers={"Content-Type":"text/csv"})


def test_activity_duplicate_and_conflicting_ids_do_not_double_count(empty_source):
    client, ids = empty_source
    data = activity(ids)
    response = upload(client, "activity", [data, data]); assert response.status_code == 200, response.text
    assert (response.json()["created"], response.json()["unchanged"]) == (1, 1)
    conflict = upload(client, "activity", [activity(ids, count=8)]).json()
    assert conflict["created"] == 0 and conflict["skipped"]
    with SessionLocal() as db:
        records = db.scalars(select(Activity).where(Activity.enrollment_id == ids["enrollment_id"])).all()
        assert len(records) == 1 and records[0].count == 5
        assert db.scalar(select(func.count()).select_from(Coverage).where(Coverage.enrollment_id == ids["enrollment_id"])) == 0


@pytest.mark.parametrize("changes", [
    {"count":""}, {"count":-1}, {"count":1.5}, {"count":"9"*100},
    {"known_at":stamp(1)}, {"occurred_at":"2026-09-03"}, {"occurred_at":stamp(-1)},
    {"event_type":"login"}, {"source_event_id":""}, {"enrollment_id":2147483647},
])
def test_invalid_activity_is_skipped(empty_source, changes):
    client, ids = empty_source
    response = upload(client, "activity", [activity(ids, **changes)])
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 0 and response.json()["skipped"][0]["line"] == 2


def test_coverage_requires_attestation_and_records_source_references(empty_source):
    client, ids = empty_source
    value = coverage(ids)
    assert_envelope(upload(client, "coverage", [value]), 400, "BAD_REQUEST")
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Coverage).where(Coverage.enrollment_id == ids["enrollment_id"])) == 0
    response = upload(client, "coverage", [value, value], confirmed=True)
    assert response.status_code == 200, response.text
    assert (response.json()["created"], response.json()["unchanged"]) == (1, 1)
    with SessionLocal() as db:
        audit = db.scalar(select(AuditEvent).where(AuditEvent.action == "import.coverage").order_by(AuditEvent.id.desc()))
        assert audit.changes["confirmed"] is True
        assert audit.changes["evidence_references"] == [value["evidence_reference"]]


@pytest.mark.parametrize("changes", [
    {"source":"attendance"}, {"through_at":stamp(-1)}, {"known_at":stamp(1)},
    {"complete":""}, {"complete":"yes"}, {"evidence_reference":""},
    {"starts_at":"2026-09-01"}, {"enrollment_id":2147483647},
])
def test_invalid_coverage_is_skipped(empty_source, changes):
    client, ids = empty_source
    response = upload(client, "coverage", [coverage(ids, **changes)], confirmed=True)
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 0 and response.json()["skipped"][0]["line"] == 2


def test_coverage_corrections_are_immutable_and_asof(empty_source):
    client, ids = empty_source
    initial = [coverage(ids, name) for name in ("activity", "schedule", "submissions")]
    assert upload(client, "coverage", initial, confirmed=True).json()["created"] == 3
    assert upload(client, "coverage", [coverage(ids, complete="false")], confirmed=True).json()["skipped"]
    assert upload(client, "coverage", [coverage(ids, day=14, complete="false")], confirmed=True).json()["created"] == 1
    assert upload(client, "coverage", [coverage(ids, day=6)], confirmed=True).json()["skipped"]
    with SessionLocal() as db:
        assert service.extract(db, ids["enrollment_id"], cutoff(7))["status"] == "ready"
        later = service.extract(db, ids["enrollment_id"], cutoff(14))
        assert later["status"] == "unavailable" and later["features"] is None


def test_verified_zero_activity_is_distinct_from_missing_feed(empty_source):
    client, ids = empty_source
    with SessionLocal() as db:
        assert service.extract(db, ids["enrollment_id"], cutoff(7))["features"] is None
    assert upload(client, "coverage", [coverage(ids, name) for name in ("activity", "schedule", "submissions")], confirmed=True).json()["created"] == 3
    with SessionLocal() as db:
        data = service.extract(db, ids["enrollment_id"], cutoff(7))
        assert data["status"] == "ready" and data["features"]["clicks_7d"] == 0
        assert data["features"]["no_activity"] == 1


def test_full_import_to_real_inference_and_cutoff_exclusion(empty_source):
    client, ids = empty_source
    assert upload(client, "activity", [activity(ids)]).json()["created"] == 1
    assert upload_submission(client, [submission_row(ids)]).json()["created"] == 1
    with SessionLocal() as db:
        assert service.extract(db, ids["enrollment_id"], cutoff(14))["features"] is None
    declarations = [coverage(ids, name, day) for day in (7, 14, 28) for name in ("activity", "submissions", "schedule")]
    assert upload(client, "coverage", declarations, confirmed=True).json()["created"] == 9
    with SessionLocal() as db:
        early = service.extract(db, ids["enrollment_id"], cutoff(7))
        middle = service.extract(db, ids["enrollment_id"], cutoff(14))
        assert early["features"]["clicks_7d"] == 5
        assert early["features"]["submissions_so_far"] == 0
        assert middle["features"]["submissions_so_far"] == 1
        old_features = middle["features"]
    assert upload(client, "activity", [activity(ids, source_event_id=f"future-{ids['enrollment_id']}", occurred_at=stamp(20), known_at=stamp(20), count=100)]).json()["created"] == 1
    import acadmate_ml.predict as inference
    with SessionLocal() as db, patch('acadmate_ml.predict.predict', wraps=inference.predict) as called, patch('sklearn.pipeline.Pipeline.fit', side_effect=AssertionError("No retraining")):
        assert service.extract(db, ids["enrollment_id"], cutoff(14))["features"] == old_features
        result = service.assessment(db, ids["enrollment_id"], cutoff(28))
    assert called.call_count == 1
    assert result["status"] == "scored_research_demo" and 0 <= result["research_risk_probability"] <= 1
    assert result["top_factors"]


def test_activity_excel_retains_sheet_rows_and_accepts_explicit_zero(empty_source):
    from test_integrations import _xlsx
    client, ids = empty_source
    good = activity(ids, count=0)
    bad = activity(ids, event_type="page_view")
    payload = _xlsx([ACTIVITY_HEADER, [], [good[k] for k in ACTIVITY_HEADER], [bad[k] for k in ACTIVITY_HEADER]])
    response = client.post(BASE+"activity?format=xlsx", content=payload, headers={"Content-Type":"application/octet-stream"})
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 1 and response.json()["skipped"][0]["line"] == 4


@pytest.mark.parametrize("kind", ["activity", "coverage"])
def test_source_routes_require_admin_and_cannot_sync_older_file(empty_source, kind):
    client, ids = empty_source
    value = activity(ids) if kind == "activity" else coverage(ids)
    assert upload(client, kind, [value], confirmed=True).status_code == 200
    assert_envelope(client.post('/api/v1/admin/integrations/csv/sync'), 409, "CONFLICT")
    client.post('/api/v1/auth/logout')
    assert_envelope(upload(client, kind, [value], confirmed=True), 401, "UNAUTHENTICATED")


@pytest.mark.parametrize("kind", ["activity", "coverage"])
def test_source_imports_forbid_advisor_and_student(client, as_user, kind):
    for role in ("student", "advisor"):
        as_user(role)
        assert_envelope(upload(client, kind, [], confirmed=True), 403, "FORBIDDEN")


def test_source_imports_report_missing_storage(empty_source, monkeypatch):
    from services import source_imports
    from types import SimpleNamespace
    client, ids = empty_source
    monkeypatch.setattr(source_imports, "inspect", lambda connection: SimpleNamespace(get_table_names=lambda: []))
    assert_envelope(upload(client, "activity", [activity(ids)]), 409, "CONFLICT")
