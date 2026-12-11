from test_submission_imports import restore_import_integration_state  # noqa: F401; isolate attendance import status
"""Early alerts (spec 41): the rules, the alert lifecycle, notifications, the advisor API, settings and the
attendance import. Tests that change data use a throwaway advisor with throwaway advisees, so the seeded caseloads
stay as other tests expect."""
from datetime import timedelta

import pytest

from conftest import login
from core.time import now, today
from database import SessionLocal
from models import (Advisor, AdvisorNote, AdvisorStudentAssignment, AuditEvent, Conversation, ConversationParticipant,
                    Enrollment, GradeItem, GradeSnapshot, Message, Student, StudentAlert, User)
from services import advisees, mailer, settings
from services.early_alerts import rules
from services.early_alerts import service as early_alerts

CFG = dict(settings.DEFAULTS["alerts"])
SARAH = "sarah.smith@pac.edu"


def facts(**overrides) -> rules.CourseFacts:
    base = dict(enrollment_id=1, course_id=18, code="CS 608", held=10, absences=0, score=85.0, before=None,
                graded_weight=40.0)
    return rules.CourseFacts(**{**base, **overrides})


def kinds(courses, cfg=CFG):
    return [(c.kind, c.level) for c in rules.course_conditions(1, "Test", courses, cfg)]


# --- rules ------------------------------------------------------------------------------------------------------

def test_absence_rule_thresholds():
    assert kinds([facts(absences=2, held=20)]) == []                      # 90% and under the count
    assert kinds([facts(absences=3, held=30)]) == [("absences", "Medium")]  # count reached
    assert kinds([facts(absences=2, held=10)]) == [("absences", "Medium")]  # 80% < 85%
    assert kinds([facts(absences=6, held=30)]) == [("absences", "High")]    # twice the count
    assert kinds([facts(absences=3, held=10)]) == [("absences", "High")]    # 70% < 75%
    assert kinds([facts(absences=1, held=3)]) == []                       # too few classes held for the %
    assert kinds([facts(absences=6, held=10)], {**CFG, "absenceCount": 0}) == []  # rule off
    message = rules.course_conditions(1, "Marcus", [facts(absences=4, held=10)], CFG)[0].message
    assert message == "Marcus has missed 4 of 10 CS 608 classes (60% attendance)."


def test_course_grade_rules():
    assert kinds([facts(score=69.0, graded_weight=30.0)]) == [("course_failing", "High")]
    assert kinds([facts(score=69.0, graded_weight=20.0)]) == []           # too little graded yet
    assert kinds([facts(score=76.0, before=88.0)]) == [("course_grade_drop", "Medium")]
    assert kinds([facts(score=80.0, before=88.0)]) == []                  # an 8-point drop
    drop = rules.course_conditions(1, "Lina", [facts(code="CS 630", score=76.0, before=88.0)], CFG)[0]
    assert drop.message == "Lina's CS 630 grade fell from 88% to 76% in two weeks."
    assert drop.fingerprint == "course_grade_drop:1:1" and "88% to 76%" in drop.student_text


def test_gpa_and_missed_rules_and_who_sees_them():
    found = rules.conditions(7, "Marcus", gpa_terms=[("Fall 2025", 3.43), ("Spring 2026", 2.9)], missed=3,
                             term_key=4, courses=[], cfg=CFG)
    gpa, missed = found
    assert (gpa.kind, gpa.fingerprint, gpa.message, gpa.student_text) == (
        "gpa_drop", "gpa_drop:7:Spring 2026", "Term GPA fell from 3.4 to 2.9.", None)
    assert (missed.kind, missed.fingerprint, missed.message) == (
        "missed_work", "missed_work:7:4", "Marcus missed 3 deadlines in the last two weeks.")
    assert rules.conditions(7, "Marcus", gpa_terms=[("Fall 2025", 3.43), ("Spring 2026", 2.9)], missed=3,
                            term_key=4, courses=[], cfg={**CFG, "gpaDrop": 0.6, "missedCount": 4}) == []


def test_risk_for_uses_course_rules():
    student = Student(student_id=1, user_id=1, name="Test Person", program_id=1)
    ctx = advisees.RiskContext(users={1: User(first_name="Test", name="Test Person")}, term_gpas={1: [3.6, 3.7]},
                               cumulative={1: 3.65}, last_sign_in={1: now()}, has_next_plan={1}, cfg=CFG)
    assert advisees.risk_for(student, ctx) == ("Low", None)
    ctx.courses = {1: [facts(absences=2, held=10)]}
    assert advisees.risk_for(student, ctx) == ("Medium", "Test has missed 2 of 10 CS 608 classes (80% attendance).")
    ctx.courses = {1: [facts(score=60.0)]}
    assert advisees.risk_for(student, ctx) == ("High", "Test is at 60% (D) in CS 608.")


# --- lifecycle --------------------------------------------------------------------------------------------------

@pytest.fixture
def caseload(make_user):
    """A throwaway advisor with two advisees, each in CS 608 this term (10 classes held, no absences)."""
    advisor_user = make_user("advisor")
    students = [make_user("student") for _ in range(2)]
    with SessionLocal() as db:
        advisor = Advisor(user_id=advisor_user.user_id, capacity=40)
        db.add(advisor)
        db.flush()
        rows = []
        for user in students:
            student = Student(user_id=user.user_id, name=user.name, email=user.email, program_id=1)
            db.add(student)
            db.flush()
            db.add(AdvisorStudentAssignment(student_id=student.student_id, advisor_id=advisor.advisor_id))
            enrollment = Enrollment(student_id=student.student_id, course_id=18, term="Fall 2026",
                                    status="in_progress", sessions_held=10, absences=0)
            db.add(enrollment)
            db.flush()
            rows.append((student.student_id, user.user_id, enrollment.enrollment_id))
        db.commit()
        yield {"advisor_id": advisor.advisor_id, "advisor_user": advisor_user, "students": rows}


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: sent.append((to, subject, text)))
    return sent


@pytest.fixture
def alert_settings(monkeypatch):
    """alert_settings(**overrides) changes the alert thresholds for this test only."""
    original = settings.get

    def set_(**overrides):
        monkeypatch.setattr(settings, "get", lambda db, key: {**original(db, key), **overrides} if key == "alerts"
                            else original(db, key))
    return set_


def absences(enrollment_id: int, n: int) -> None:
    with SessionLocal() as db:
        db.get(Enrollment, enrollment_id).absences = n
        db.commit()


def alerts_of(student_id: int) -> list[StudentAlert]:
    with SessionLocal() as db:
        rows = db.query(StudentAlert).filter(StudentAlert.student_id == student_id).order_by(StudentAlert.id).all()
        for row in rows:
            db.expunge(row)
        return rows


def notices(user_id: int) -> list[str]:
    with SessionLocal() as db:
        return [text for text, in db.query(Message.text)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .join(ConversationParticipant, ConversationParticipant.conversation_id == Conversation.id)
                .filter(Conversation.kind == "system", ConversationParticipant.user_id == user_id)
                .order_by(Message.id)]


def evaluate(*student_ids) -> dict:
    with SessionLocal() as db:
        return early_alerts.evaluate(db, student_ids=list(student_ids))


def test_raise_once_escalate_and_auto_resolve(caseload, mails):
    (student_id, user_id, enrollment_id), _ = caseload["students"]
    advisor_user = caseload["advisor_user"]

    absences(enrollment_id, 2)  # 80% attendance: Medium
    assert evaluate(student_id)["created"] == 1
    [alert] = alerts_of(student_id)
    assert (alert.kind, alert.level, alert.status) == ("absences", "Medium", "open")
    assert len(notices(advisor_user.user_id)) == 1 and len(notices(user_id)) == 1
    with SessionLocal() as db:
        student_email = db.get(User, user_id).email
    assert sorted(to for to, _, _ in mails) == sorted([advisor_user.email, student_email])
    assert all("%" not in text and "CS 608 classes" not in text for _, _, text in mails)  # no numbers by email

    assert evaluate(student_id) == {"created": 0, "escalated": 0, "resolved": 0, "notified": 0}
    assert len(notices(advisor_user.user_id)) == 1

    absences(enrollment_id, 4)  # 60%: High
    assert evaluate(student_id)["escalated"] == 1
    [alert] = alerts_of(student_id)
    assert alert.level == "High" and alert.escalated_at is not None
    assert len(notices(advisor_user.user_id)) == 2

    absences(enrollment_id, 0)
    assert evaluate(student_id)["resolved"] == 1
    [alert] = alerts_of(student_id)
    assert (alert.status, alert.resolution) == ("resolved", "auto")
    assert len(notices(advisor_user.user_id)) == 2  # resolving is quiet

    absences(enrollment_id, 2)  # back within the cool-down: reopens quietly
    counts = evaluate(student_id)
    assert counts["created"] == 0 and counts["notified"] == 0
    assert [a.status for a in alerts_of(student_id)] == ["open"]


def test_notification_preferences(caseload, mails, alert_settings):
    (first, first_user, first_enrollment), (second, second_user, second_enrollment) = caseload["students"]
    advisor_user = caseload["advisor_user"]
    with SessionLocal() as db:
        from services import preferences
        preferences.update(db, db.get(User, first_user), {"notify": {"alerts": False}})
        preferences.update(db, db.get(User, advisor_user.user_id), {"advisorNotify": {"alerts": "off"}})

    absences(first_enrollment, 3)
    evaluate(first)
    assert len(notices(first_user)) == 1 and len(notices(advisor_user.user_id)) == 1
    assert mails == []  # the student turned emails off, the advisor chose in-app only

    alert_settings(notifyStudents=False)
    absences(second_enrollment, 3)
    evaluate(second)
    assert notices(second_user) == [] and len(notices(advisor_user.user_id)) == 2


def test_gpa_drop_reaches_the_advisor_only(caseload, mails):
    (student_id, user_id, _), _ = caseload["students"]
    with SessionLocal() as db:
        for course_id, term, points in ((11, "Fall 2025", 3.7), (12, "Spring 2026", 3.0)):
            db.add(Enrollment(student_id=student_id, course_id=course_id, term=term, status="completed",
                              grade="A-" if points > 3.5 else "B", grade_points=points))
        db.commit()
    evaluate(student_id)
    assert [a.kind for a in alerts_of(student_id)] == ["gpa_drop"]
    assert notices(user_id) == [] and len(notices(caseload["advisor_user"].user_id)) == 1
    assert [to for to, _, _ in mails] == [caseload["advisor_user"].email]


def test_grade_drop_from_snapshots(caseload):
    (student_id, _, enrollment_id), _ = caseload["students"]
    with SessionLocal() as db:
        db.add_all([GradeItem(enrollment_id=enrollment_id, label="Labs", weight=40, score=74),
                    GradeSnapshot(enrollment_id=enrollment_id, day=today() - timedelta(days=13), score=86)])
        db.commit()
        assert early_alerts.snapshot(db, student_ids=[student_id]) == 1
        db.commit()
        assert float(db.query(GradeSnapshot).filter(GradeSnapshot.enrollment_id == enrollment_id,
                                                    GradeSnapshot.day == today()).one().score) == 74
    evaluate(student_id)
    [alert] = alerts_of(student_id)
    assert alert.kind == "course_grade_drop" and alert.message.endswith("fell from 86% to 74% in two weeks.")


def test_alerts_off(caseload, alert_settings):
    (student_id, _, enrollment_id), _ = caseload["students"]
    alert_settings(enabled=False)
    absences(enrollment_id, 5)
    assert evaluate(student_id)["created"] == 0 and alerts_of(student_id) == []


def test_seed_is_consistent_with_the_rules():
    with SessionLocal() as db:
        counts = early_alerts.evaluate(db, student_ids=[101, 107, 108, 109, 110, 111, 112, 113], notify=False,
                                       commit=False)
        db.rollback()
    assert counts == {"created": 0, "escalated": 0, "resolved": 0, "notified": 0}


# --- advisor API ------------------------------------------------------------------------------------------------

def test_dashboard_record_and_list(client):
    login(client, SARAH)
    dashboard = client.get("/api/v1/advisor/dashboard").json()
    assert [a["id"] for a in dashboard["alerts"]] == [2501, 2503, 2502]
    assert dashboard["alerts"][0]["message"] == "Marcus has missed 4 of 10 CS 608 classes (60% attendance)."
    assert dashboard["alerts"][0]["course"] == {"id": 18, "code": "CS 608"}

    record = client.get("/api/v1/advisor/advisees/109").json()
    assert [(a["id"], a["status"]) for a in record["alerts"]] == [(2504, "acknowledged"), (2503, "open")]

    listed = client.get("/api/v1/advisor/alerts?status=all&studentId=112").json()
    assert [(a["id"], a["resolutionLabel"]) for a in listed["alerts"]] == [(2505, "Talked with the student")]
    assert client.get("/api/v1/advisor/alerts").json()["counts"] == {"open": 3, "acknowledged": 1}


def test_acknowledge_and_resolve(client, caseload):
    (student_id, _, enrollment_id), _ = caseload["students"]
    absences(enrollment_id, 3)
    evaluate(student_id)
    [alert] = alerts_of(student_id)

    login(client, SARAH)  # not this student's advisor
    assert client.post(f"/api/v1/advisor/alerts/{alert.id}/acknowledge").status_code == 404

    client.cookies.clear()
    login(client, caseload["advisor_user"].email)
    body = client.post(f"/api/v1/advisor/alerts/{alert.id}/acknowledge", json={"note": "Called them."}).json()
    assert body["status"] == "acknowledged"
    with SessionLocal() as db:
        assert db.query(AdvisorNote).filter(AdvisorNote.student_id == student_id).one().text == "Called them."
    assert client.post(f"/api/v1/advisor/alerts/{alert.id}/resolve", json={"resolution": "nope"}).status_code == 422
    body = client.post(f"/api/v1/advisor/alerts/{alert.id}/resolve", json={"resolution": "talked"}).json()
    assert (body["status"], body["resolution"]) == ("resolved", "talked")
    assert client.post(f"/api/v1/advisor/alerts/{alert.id}/resolve", json={"resolution": "other"}).status_code == 409
    with SessionLocal() as db:
        actions = {a for a, in db.query(AuditEvent.action).filter(AuditEvent.target_type == "student",
                                                                   AuditEvent.target_id == str(student_id))}
    assert {"alert.raise", "alert.acknowledge", "alert.resolve", "note.add"} <= actions


def test_students_cant_use_the_advisor_routes(client):
    login(client, "amara.okafor@pac.edu")
    assert client.get("/api/v1/advisor/alerts").status_code == 403


def test_student_dashboard_shows_own_alerts_but_not_gpa(client):
    login(client, "marcus.tran@pac.edu")
    alerts = client.get("/api/v1/students/me/dashboard").json()["academicAlerts"]
    assert [a["id"] for a in alerts] == [2501] and alerts[0]["tone"] == "pink"
    assert alerts[0]["text"].startswith("Heads up: you've missed 4 of 10 CS 608 classes.")


# --- settings and imports ---------------------------------------------------------------------------------------

def test_alert_settings_validation(client):
    login(client, "jordan.lee@pac.edu")
    assert client.get("/api/v1/admin/settings").json()["alerts"]["missedCount"] == 3
    bad = client.patch("/api/v1/admin/settings", json={"alerts": {"missedCount": 0}})
    assert bad.status_code == 422 and bad.json()["error"]["details"][0]["field"].endswith("missedCount")


def test_missed_count_setting_changes_the_flag(alert_settings):
    with SessionLocal() as db:
        lina = db.get(Student, 109)
        assert advisees.risk_for(lina, advisees.risk_context(db, [lina]))[1].startswith("Lina missed 3 deadlines")
        alert_settings(missedCount=4)
        assert not advisees.risk_for(lina, advisees.risk_context(db, [lina]))[1].startswith("Lina missed")


def test_attendance_import_raises_an_alert(client, caseload, mails):
    (student_id, user_id, enrollment_id), _ = caseload["students"]
    with SessionLocal() as db:
        email = db.get(User, user_id).email
    login(client, "jordan.lee@pac.edu")
    csv = ("student_email,course_code,term,sessions_held,absences\n"
           f"{email},CS 608,Fall 2026,10,4\n"
           f"{email},CS 608,Fall 2026,3,4\n"
           f"{email},CS 999,Fall 2026,3,1\n")
    body = client.post("/api/v1/admin/imports?type=attendance", content=csv,
                       headers={"Content-Type": "text/csv"}).json()
    assert body["updated"] == 1
    assert [s["reason"] for s in body["skipped"]] == ["absences can't be more than sessions_held", "Unknown course CS 999"]
    [alert] = alerts_of(student_id)
    assert (alert.kind, alert.level) == ("absences", "High")
    assert len(notices(caseload["advisor_user"].user_id)) == 1
