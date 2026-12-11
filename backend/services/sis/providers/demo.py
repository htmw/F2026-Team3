"""The demo provider (spec 41): invented sample data from backend/fixtures/sis_demo.json, no network. For demos and
tests only; both the SIS and the LMS card can use it."""
import json
from pathlib import Path

from services.sis.base import (Batch, ExtAssignment, ExtAttendance, ExtCourse, ExtEnrollment, ExtSubmission,
                               normalise_code, parse_time)

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "sis_demo.json"
NAME = "Demo data"


class DemoConnector:
    def __init__(self, kind: str, config: dict):
        self.kind = kind

    def test(self) -> None:
        if not FIXTURE.exists():
            from services.sis.base import ConnectorError
            raise ConnectorError("The demo data file is missing.")

    def fetch(self, terms: list[str], cursor: str | None) -> Batch:
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        batch = Batch()
        for course in data["courses"]:
            if course["term"] not in terms:
                continue
            batch.courses.append(ExtCourse(course["id"], normalise_code(course["code"]), course["term"],
                                           course.get("name", ""), course.get("siteUrl")))
            for row in course.get("students", []):
                batch.enrollments.append(ExtEnrollment(course["id"], row["email"], row.get("status", "in_progress"),
                                                       row.get("grade") if self.kind == "sis" else None,
                                                       row.get("score") if self.kind == "lms" else None))
                if self.kind == "lms" and "held" in row:
                    batch.attendance.append(ExtAttendance(course["id"], row["email"], row["held"], row["absences"]))
            if self.kind != "lms":
                continue
            for item in course.get("assignments", []):
                batch.assignments.append(ExtAssignment(item["id"], course["id"], item["title"],
                                                       parse_time(item.get("dueAt")), item.get("points")))
                for sub in item.get("submissions", []):
                    batch.submissions.append(ExtSubmission(item["id"], sub["email"], parse_time(sub.get("submittedAt")),
                                                           sub.get("score"), bool(sub.get("missing"))))
        batch.cursor = data.get("updatedAt")
        return batch
