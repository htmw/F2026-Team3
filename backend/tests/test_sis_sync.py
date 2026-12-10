"""SIS / LMS sync (spec 41 Phase B): the demo provider end to end, Canvas and OneRoster against httpx.MockTransport
(never the network), one run at a time, failed runs, the schedule and permissions. The demo provider reads a
temporary fixture with throwaway students, so the seeded data stays as other tests expect."""
import json
from datetime import datetime, timedelta

import httpx
import pytest

from conftest import login
from core.errors import ApiError
from core.time import local_zone, now
from database import SessionLocal
from models import (Advisor, AdvisorStudentAssignment, Assignment, AssignmentSubmission, AuditEvent, Enrollment,
                    ExternalId, Integration, IntegrationEvent, Student, StudentAlert, SyncRun)
from services import advisees, integrations
from services.sis import base
from services.sis import sync as sis_sync
from services.sis.base import ConnectorError
from services.sis.providers import canvas, demo, oneroster
from test_foundation import assert_envelope

ADMIN = "/api/v1/admin"
JORDAN = "jordan.lee@pac.edu"
DEMO = {"provider": "demo", "schedule": "manual"}


@pytest.fixture
def admin(client):
    assert login(client, JORDAN).status_code == 200
    return client


@pytest.fixture(autouse=True)
def restore_sync(monkeypatch):
    monkeypatch.setattr(base, "RETRIES", 0)
    monkeypatch.setattr(base.clock, "sleep", lambda seconds: None)
    yield
    base.TRANSPORT = None
    with SessionLocal() as db:
        integrations._ensure(db)
        for row in db.query(Integration).filter(Integration.id.in_(integrations.SYNCED)):
            row.enabled, row.config, row.last_error, row.last_sync_at = False, {}, None, None
        db.query(SyncRun).delete()
        db.query(IntegrationEvent).filter(IntegrationEvent.integration_id.in_(integrations.SYNCED)).delete()
        db.query(ExternalId).delete()
        db.query(Assignment).filter(Assignment.source != "acadmate").delete()  # submissions cascade
        db.commit()


@pytest.fixture
def roster(make_user, tmp_path, monkeypatch):
    """Two throwaway advisees of a throwaway advisor and a demo fixture with their CS 608 data, plus an unknown
    student and a course that isn't in the catalog (the 2 records every sync skips)."""
    advisor_user = make_user("advisor")
    users = [make_user("student") for _ in range(2)]
    with SessionLocal() as db:
        advisor = Advisor(user_id=advisor_user.user_id, capacity=40)
        db.add(advisor)
        db.flush()
        ids = []
        for user in users:
            student = Student(user_id=user.user_id, name=user.name, email=user.email, program_id=1)
            db.add(student)
            db.flush()
            db.add(AdvisorStudentAssignment(student_id=student.student_id, advisor_id=advisor.advisor_id))
            ids.append(student.student_id)
        db.commit()
    a, b = (u.email for u in users)
    data = {"updatedAt": "2026-10-01T06:00:00+00:00", "courses": [
        {"id": "x-608", "code": "CS608-01 Algorithms", "term": "Fall 2026", "students": [
            {"email": a, "score": 62, "held": 10, "absences": 5},
            {"email": b.upper(), "score": 91, "held": 10, "absences": 0},  # emails match case-insensitively
            {"email": "nobody.here@pac.edu", "score": 80, "held": 10, "absences": 0}],
         "assignments": [
            {"id": "x-608-ps1", "title": "Problem set 1", "dueAt": "2026-09-28T03:59:00+00:00", "points": 20,
             "submissions": [{"email": a, "missing": True},
                             {"email": b, "submittedAt": "2026-09-27T20:00:00+00:00", "score": 90}]}]},
        {"id": "x-999", "code": "CS 999 Special Topics", "term": "Fall 2026",
         "students": [{"email": a, "score": 95, "held": 4, "absences": 0}]},
    ]}
    path = tmp_path / "sis_demo.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(demo, "FIXTURE", path)
    return {"students": ids, "emails": (a, b)}


def enrollment_of(student_id: int) -> Enrollment:
    with SessionLocal() as db:
        row = db.query(Enrollment).filter_by(student_id=student_id, course_id=18, term="Fall 2026").one_or_none()
        if row is not None:
            db.expunge(row)
        return row


def counts() -> tuple[int, int, int]:
    with SessionLocal() as db:
        return (db.query(ExternalId).count(), db.query(Enrollment).count(),
                db.query(Assignment).filter(Assignment.source == "lms").count())


def row_of(client, integration_id: str) -> dict:
    rows = client.get(f"{ADMIN}/integrations").json()["integrations"]
    return next(r for r in rows if r["id"] == integration_id)


def sync_now(client, integration_id: str = "lms") -> dict:
    response = client.post(f"{ADMIN}/integrations/{integration_id}/sync")
    assert response.status_code == 202, response.text
    run_id = response.json()["runId"]  # TestClient runs the background task before answering
    return next(r for r in client.get(f"{ADMIN}/integrations/{integration_id}/runs").json()["runs"] if r["id"] == run_id)


# --- demo provider end to end -----------------------------------------------------------------------------------

def test_list_has_sis_and_lms_cards(admin):
    rows = {r["id"]: r for r in admin.get(f"{ADMIN}/integrations").json()["integrations"]}
    for key in ("sis", "lms"):
        assert (rows[key]["status"], rows[key]["sync"], rows[key]["syncConfig"]) == ("Off", "Not connected", None)
        assert rows[key]["running"] is False and rows[key]["lastRunId"] is None


def test_demo_sync_end_to_end(admin, roster):
    response = admin.post(f"{ADMIN}/integrations/lms/connect", json=DEMO)
    assert response.status_code == 200, response.text
    row = response.json()
    assert (row["status"], row["sync"]) == ("Connected", "No sync yet · manual only")
    assert row["syncConfig"] == {"provider": "demo", "providerLabel": "Demo data", "baseUrl": None,
                                 "schedule": "manual", "tokenSet": False}

    run = sync_now(admin)
    assert run["status"] == "partial" and run["trigger"] == "manual"
    assert {k: run["counts"][k] for k in ("sections", "enrollments", "grades", "attendance", "assignments",
                                          "submissions")} == {"sections": 1, "enrollments": 2, "grades": 2,
                                                              "attendance": 2, "assignments": 1, "submissions": 2}
    skipped = admin.get(f"{ADMIN}/integrations/runs/{run['id']}/skipped").json()["skipped"]
    assert sorted(s["reason"] for s in skipped) == ["Course CS 999 isn't in the catalog",
                                                    "No Acadmate account for nobody.here@pac.edu"]

    a, b = roster["students"]
    first = enrollment_of(a)
    assert (first.section_id, first.source, first.status) == (501, "lms", "in_progress")
    assert (first.sessions_held, first.absences, float(first.lms_score)) == (10, 5, 62.0)
    assert enrollment_of(b) is not None
    with SessionLocal() as db:
        subs = {s.student_id: s for s in db.query(AssignmentSubmission).join(Assignment)
                .filter(Assignment.source == "lms")}
        assert (subs[a].status, subs[a].lms_missing) == ("todo", True)
        assert (subs[b].status, float(subs[b].score)) == ("graded", 90.0)
        raised = {alert.kind for alert in db.query(StudentAlert).filter(StudentAlert.student_id == a)}
        assert {"absences", "course_failing"} <= raised  # early alerts ran for the touched students
        assert db.query(AuditEvent).filter(AuditEvent.action == "integration.sync").count() >= 1

    row = row_of(admin, "lms")
    assert (row["status"], row["lastRunId"], row["skippedCount"], row["running"]) == ("Connected", run["id"], 2, False)
    assert row["log"][0]["a"].startswith("Skipped 2 records")
    assert row["log"][1]["a"] == ("Synced 1 course, 2 enrollments, 2 grades, 2 submissions, 2 attendance records")
    assert row["sync"].startswith("Last sync today")


def test_second_sync_creates_nothing_new(admin, roster):
    admin.post(f"{ADMIN}/integrations/lms/connect", json=DEMO)
    first = sync_now(admin)
    assert first["counts"]["created"] > 0
    before = counts()
    second = sync_now(admin)
    assert second["counts"]["created"] == 0 and second["counts"]["updated"] == first["counts"]["created"] + first["counts"]["updated"]
    assert counts() == before
    assert second["status"] == "partial"  # the fixture's unmatched records are still there


def test_sis_demo_writes_no_lms_data(admin, roster):
    admin.post(f"{ADMIN}/integrations/sis/connect", json=DEMO)
    run = sync_now(admin, "sis")
    assert run["counts"]["assignments"] == 0 and run["counts"]["attendance"] == 0
    first = enrollment_of(roster["students"][0])
    assert (first.lms_score, first.source) == (None, "sis")


def test_failed_sync_writes_nothing(admin, roster, monkeypatch):
    admin.post(f"{ADMIN}/integrations/lms/connect", json=DEMO)

    def broken(self, terms, cursor):
        raise ConnectorError("Demo data answered 503: Service unavailable")
    monkeypatch.setattr(demo.DemoConnector, "fetch", broken)
    before = counts()
    run = sync_now(admin)
    assert (run["status"], run["error"]) == ("failed", "Demo data answered 503: Service unavailable")
    assert counts() == before
    row = row_of(admin, "lms")
    assert row["status"] == "Error"
    assert row["log"][0]["a"] == "Sync failed: Demo data answered 503: Service unavailable"
    with SessionLocal() as db:
        event = db.query(AuditEvent).filter(AuditEvent.action == "integration.sync").order_by(AuditEvent.id.desc()).first()
        assert event.result == "failed"


def test_one_run_at_a_time(admin, roster):
    admin.post(f"{ADMIN}/integrations/lms/connect", json=DEMO)
    with SessionLocal() as db:
        first_id = sis_sync.start(db, "lms", None).id
        with pytest.raises(ApiError) as err:
            sis_sync.start(db, "lms", None)
        assert (err.value.status, err.value.code) == (409, "SYNC_RUNNING")
    response = admin.post(f"{ADMIN}/integrations/lms/sync")
    assert_envelope(response, 409, "SYNC_RUNNING")
    assert row_of(admin, "lms")["running"] is True
    assert_envelope(admin.post(f"{ADMIN}/integrations/lms/disconnect"), 409, "SYNC_RUNNING")

    with SessionLocal() as db:  # a run that crashed an hour ago no longer blocks
        db.get(SyncRun, first_id).started_at = now() - timedelta(hours=2)
        db.commit()
        second = sis_sync.start(db, "lms", None)
        assert second.id != first_id
        assert db.get(SyncRun, first_id).status == "failed"


def test_sync_needs_a_connection(admin):
    response = admin.post(f"{ADMIN}/integrations/sis/sync")
    assert response.status_code == 409


# --- schedule ---------------------------------------------------------------------------------------------------

def test_schedule_due():
    zone = local_zone()
    at = datetime(2026, 10, 1, 9, 0, tzinfo=zone)
    with SessionLocal() as db:
        rows = integrations._ensure(db)
        row = rows["lms"]
        row.enabled, row.config = True, {"schedule": "manual"}
        assert not sis_sync.due(db, row, at)

        row.config = {"schedule": "hourly"}
        assert sis_sync.due(db, row, at)
        db.add(SyncRun(integration_id="lms", status="succeeded", started_at=at - timedelta(minutes=59)))
        db.flush()
        assert not sis_sync.due(db, row, at)
        assert sis_sync.due(db, row, at + timedelta(minutes=1))
        db.query(SyncRun).delete()

        row.config = {"schedule": "daily"}
        assert not sis_sync.due(db, row, datetime(2026, 10, 1, 5, 59, tzinfo=zone))
        assert sis_sync.due(db, row, datetime(2026, 10, 1, 6, 0, tzinfo=zone))
        db.add(SyncRun(integration_id="lms", status="succeeded", started_at=datetime(2026, 10, 1, 6, 0, tzinfo=zone)))
        db.flush()
        assert not sis_sync.due(db, row, datetime(2026, 10, 1, 18, 0, tzinfo=zone))
        assert sis_sync.due(db, row, datetime(2026, 10, 2, 6, 5, tzinfo=zone))

        row.enabled = False
        assert not sis_sync.due(db, row, datetime(2026, 10, 2, 6, 5, tzinfo=zone))
        db.rollback()


# --- Canvas -----------------------------------------------------------------------------------------------------

def canvas_api(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/api/v1/accounts/1":
        return httpx.Response(200, json={"id": 1, "name": "Pace"})
    if path == "/api/v1/accounts/1/terms":
        return httpx.Response(200, json={"enrollment_terms": [{"id": 7, "name": "Fall 2026"}, {"id": 8, "name": "Later"}]})
    if path == "/api/v1/accounts/1/courses":
        assert request.url.params.get("enrollment_term_id") == "7"
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json=[{"id": 12, "course_code": "CS675", "name": "Data Science"}])
        return httpx.Response(200, json=[{"id": 11, "course_code": "CS608-01", "name": "Algorithms"}], headers={
            "Link": '<https://canvas.test/api/v1/accounts/1/courses?enrollment_term_id=7&page=2&per_page=100>; rel="next"',
            "X-Rate-Limit-Remaining": "700"})
    if path == "/api/v1/courses/11/users":
        return httpx.Response(200, json=[{"id": 1, "email": "a@pac.edu", "enrollments": [{"grades": {"current_score": 72.5}}]},
                                         {"id": 2, "login_id": ""}])
    if path == "/api/v1/courses/11/assignments":
        return httpx.Response(200, json=[{"id": 5, "name": "PS 1", "due_at": "2026-09-20T04:00:00Z", "points_possible": 20}])
    if path == "/api/v1/courses/11/students/submissions":
        return httpx.Response(200, json=[{"user_id": 1, "assignment_id": 5, "score": 15,
                                          "submitted_at": "2026-09-19T12:00:00Z", "missing": False}])
    if path.startswith("/api/v1/courses/12/"):
        return httpx.Response(200, json=[])
    return httpx.Response(404, json={"errors": [{"message": "Not found"}]})


def test_canvas_fetch_follows_pages():
    base.TRANSPORT = httpx.MockTransport(canvas_api)
    batch = canvas.CanvasConnector("lms", {"baseUrl": "https://canvas.test", "token": "t0k"}).fetch(["Fall 2026"], None)
    assert [(c.external_id, c.code, c.term) for c in batch.courses] == [("11", "CS 608", "Fall 2026"),
                                                                       ("12", "CS 675", "Fall 2026")]
    assert batch.courses[0].site_url == "https://canvas.test/courses/11"
    assert [(e.course, e.email, e.score) for e in batch.enrollments] == [("11", "a@pac.edu", 72.5)]
    assert [(a.external_id, a.title, a.points) for a in batch.assignments] == [("11:5", "PS 1", 20)]
    assert [(s.assignment, s.email, s.score, s.missing) for s in batch.submissions] == [("11:5", "a@pac.edu", 75.0, False)]


def test_canvas_bad_token_is_reported_and_never_saved(admin, caplog):
    seen = []

    def refuse(request):
        seen.append(request.headers.get("Authorization"))
        return httpx.Response(401, json={"errors": [{"message": "Invalid access token."}]})
    base.TRANSPORT = httpx.MockTransport(refuse)
    response = admin.post(f"{ADMIN}/integrations/lms/connect",
                          json={"provider": "canvas", "baseUrl": "https://canvas.test", "token": "secret-token-123",
                                "schedule": "hourly"})
    assert_envelope(response, 400, "PROVIDER_UNREACHABLE")
    assert response.json()["error"]["message"] == "Canvas answered 401: Invalid access token."
    assert seen == ["Bearer secret-token-123"]
    assert "secret-token-123" not in response.text and "secret-token-123" not in caplog.text
    row = row_of(admin, "lms")
    assert (row["status"], row["syncConfig"]) == ("Off", None)


def test_canvas_connect_stores_the_token_encrypted(admin):
    base.TRANSPORT = httpx.MockTransport(canvas_api)
    response = admin.post(f"{ADMIN}/integrations/lms/connect",
                          json={"provider": "canvas", "baseUrl": "https://canvas.test", "token": "t0k", "schedule": "daily"})
    assert response.status_code == 200, response.text
    assert response.json()["syncConfig"]["tokenSet"] is True and "t0k" not in response.text
    assert response.json()["sync"] == "No sync yet · daily at 06:00"
    with SessionLocal() as db:
        assert db.get(Integration, "lms").config["token"] != "t0k"
    # A blank token keeps the saved one for the same provider.
    again = admin.post(f"{ADMIN}/integrations/lms/connect",
                       json={"provider": "canvas", "baseUrl": "https://canvas.test", "schedule": "hourly"})
    assert again.status_code == 200, again.text


def test_connect_validation(admin):
    assert_envelope(admin.post(f"{ADMIN}/integrations/lms/connect", json={"provider": "canvas"}), 422, "VALIDATION_ERROR")
    assert_envelope(admin.post(f"{ADMIN}/integrations/lms/connect", json={"provider": "moodle"}), 422, "VALIDATION_ERROR")
    assert_envelope(admin.post(f"{ADMIN}/integrations/lms/connect", json={"provider": "demo", "x": 1}),
                    422, "VALIDATION_ERROR")
    response = admin.post(f"{ADMIN}/integrations/lms/connect", json={"provider": "oneroster", "baseUrl": "https://x.test",
                                                                     "tokenUrl": "https://x.test/t", "clientId": "c",
                                                                     "clientSecret": "s"})
    assert_envelope(response, 400, "PROVIDER_UNREACHABLE")  # OneRoster serves the SIS card only


# --- OneRoster --------------------------------------------------------------------------------------------------

def oneroster_api(secret_ok: bool):
    pages = {
        "academicSessions": [{"sourcedId": "t1", "title": "Fall 2026"}, {"sourcedId": "t0", "title": "Fall 1999"}],
        "users": [{"sourcedId": "u1", "email": "a@pac.edu"}, {"sourcedId": "u2", "email": "b@pac.edu"}],
        "classes": [{"sourcedId": "c1", "classCode": "CS608-01", "title": "Algorithms", "terms": [{"sourcedId": "t1"}]},
                    {"sourcedId": "c0", "classCode": "CS101", "title": "Old", "terms": [{"sourcedId": "t0"}]}],
        "lineItems": [{"sourcedId": "li1", "category": {"title": "Final Grade"}, "class": {"sourcedId": "c1"}}],
        "results": [{"lineItem": {"sourcedId": "li1"}, "student": {"sourcedId": "u1"}, "textScore": "b+"}],
        "enrollments": [{"class": {"sourcedId": "c1"}, "user": {"sourcedId": "u1"}, "status": "active"},
                        {"class": {"sourcedId": "c1"}, "user": {"sourcedId": "u2"}, "status": "tobedeleted"},
                        {"class": {"sourcedId": "c0"}, "user": {"sourcedId": "u1"}, "status": "active"}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return (httpx.Response(200, json={"access_token": "abc"}) if secret_ok
                    else httpx.Response(401, json={"error": "invalid_client"}))
        assert request.headers["Authorization"] == "Bearer abc"
        key = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json={key: pages[key]}, headers={"X-Total-Count": str(len(pages[key]))})
    return handler


ONEROSTER = {"provider": "oneroster", "baseUrl": "https://sis.test", "tokenUrl": "https://sis.test/token",
             "clientId": "acadmate", "clientSecret": "s3cret"}


def test_oneroster_fetch_reads_final_grades():
    base.TRANSPORT = httpx.MockTransport(oneroster_api(True))
    batch = oneroster.OneRosterConnector("sis", ONEROSTER).fetch(["Fall 2026"], None)
    assert [(c.external_id, c.code, c.term) for c in batch.courses] == [("c1", "CS 608", "Fall 2026")]
    assert [(e.email, e.status, e.grade) for e in batch.enrollments] == [("a@pac.edu", "in_progress", "B+"),
                                                                         ("b@pac.edu", "withdrawn", None)]


def test_oneroster_bad_secret(admin):
    base.TRANSPORT = httpx.MockTransport(oneroster_api(False))
    response = admin.post(f"{ADMIN}/integrations/sis/connect", json={**ONEROSTER, "clientSecret": "wrong"})
    assert_envelope(response, 400, "PROVIDER_UNREACHABLE")
    assert response.json()["error"]["message"] == "OneRoster sign-in answered 401: check the client ID and secret."
    assert "wrong" not in response.text


# --- missed work and permissions --------------------------------------------------------------------------------

def test_lms_missing_counts_as_missed_work(admin, roster):
    admin.post(f"{ADMIN}/integrations/lms/connect", json=DEMO)
    sync_now(admin)
    a = roster["students"][0]
    with SessionLocal() as db:
        sub = (db.query(AssignmentSubmission).join(Assignment)
               .filter(Assignment.source == "lms", AssignmentSubmission.student_id == a).one())
        student = db.get(Student, a)
        assert advisees.risk_context(db, [student]).missed.get(a) == 1  # open and past due
        sub.status = "submitted"  # handed in, but the LMS still flags it missing
        db.flush()
        assert advisees.risk_context(db, [student]).missed.get(a) == 1
        sub.lms_missing = False
        db.flush()
        assert advisees.risk_context(db, [student]).missed.get(a) is None
        db.rollback()


def test_sync_routes_need_an_admin(client, as_user):
    for role in ("student", "advisor"):
        as_user(role)
        for response in (client.get(f"{ADMIN}/integrations/lms/runs"),
                         client.get(f"{ADMIN}/integrations/runs/1/skipped"),
                         client.post(f"{ADMIN}/integrations/lms/sync")):
            assert_envelope(response, 403, "FORBIDDEN")


def test_unknown_run_and_integration(admin):
    assert_envelope(admin.get(f"{ADMIN}/integrations/runs/999999/skipped"), 404, "NOT_FOUND")
    assert_envelope(admin.get(f"{ADMIN}/integrations/csv/runs"), 404, "NOT_FOUND")
    assert admin.get(f"{ADMIN}/integrations/lms/runs?limit=21").status_code == 422
