"""Canvas LMS (spec 41): course sites, students with their current score, assignments and submissions through the
Canvas REST API with an admin access token. Canvas has no standard attendance API, so attendance comes from the
attendance CSV import (spec 41 Phase A) instead."""
import time as clock
from urllib.parse import parse_qs, urlparse

from services.sis.base import (Batch, ConnectorError, ExtAssignment, ExtCourse, ExtEnrollment, ExtSubmission, Http,
                               normalise_code, parse_time)

NAME = "Canvas"
PER_PAGE = 100
MAX_PAGES = 200  # a safety stop per listing
LOW_RATE = 50  # pause when X-Rate-Limit-Remaining falls below this


def _next_link(response) -> str | None:
    """The rel="next" URL of Canvas's Link header."""
    for part in response.headers.get("Link", "").split(","):
        if 'rel="next"' in part:
            return part[part.find("<") + 1:part.find(">")]
    return None


class CanvasConnector:
    def __init__(self, kind: str, config: dict):
        if not config.get("baseUrl") or not config.get("token"):
            raise ConnectorError("Enter the Canvas address and an access token.")
        self.account = str(config.get("accountId") or "1")
        self.http = Http(NAME, config["baseUrl"], {"Authorization": f"Bearer {config['token']}"})

    def _pages(self, url: str, params: dict | None = None) -> list:
        rows, params = [], {**(params or {}), "per_page": PER_PAGE}
        for _ in range(MAX_PAGES):
            body, response = self.http.get_json(url, params=params)
            if not isinstance(body, list):
                raise ConnectorError(f"{NAME} sent an unexpected answer for {urlparse(url).path or url}.")
            rows.extend(body)
            remaining = response.headers.get("X-Rate-Limit-Remaining")
            if remaining and remaining.replace(".", "", 1).isdigit() and float(remaining) < LOW_RATE:
                clock.sleep(1)
            following = _next_link(response)
            if not following:
                return rows
            parsed = urlparse(following)
            url, params = parsed.path, {k: v if len(v) > 1 else v[0] for k, v in parse_qs(parsed.query).items()}
        return rows

    def test(self) -> None:
        try:
            self.http.get_json(f"/api/v1/accounts/{self.account}")
        finally:
            self.http.close()

    def fetch(self, terms: list[str], cursor: str | None) -> Batch:
        batch = Batch()
        try:
            found_terms = self.http.get_json(f"/api/v1/accounts/{self.account}/terms", params={"per_page": PER_PAGE})[0]
            term_rows = found_terms.get("enrollment_terms", []) if isinstance(found_terms, dict) else []
            wanted = {str(t["id"]): t["name"] for t in term_rows if t.get("name") in terms}
            for term_id, term_name in wanted.items():
                for course in self._pages(f"/api/v1/accounts/{self.account}/courses",
                                          {"enrollment_term_id": term_id, "include[]": "term"}):
                    course_id = str(course["id"])
                    base = self.http.base_url
                    batch.courses.append(ExtCourse(course_id, normalise_code(course.get("course_code") or course.get("name")),
                                                   term_name, course.get("name", ""), f"{base}/courses/{course_id}"))
                    self._course_rows(batch, course_id, cursor)
        finally:
            self.http.close()
        return batch

    def _course_rows(self, batch: Batch, course_id: str, cursor: str | None) -> None:
        users = self._pages(f"/api/v1/courses/{course_id}/users",
                            {"enrollment_type[]": "student", "include[]": ["email", "enrollments"]})
        email_of = {}
        for user in users:
            email = (user.get("email") or user.get("login_id") or "").strip()
            if not email:
                continue
            email_of[user["id"]] = email
            score = None
            for enrollment in user.get("enrollments") or []:
                grades = enrollment.get("grades") or {}
                if grades.get("current_score") is not None:
                    score = float(grades["current_score"])
            batch.enrollments.append(ExtEnrollment(course_id, email, "in_progress", None, score))
        for item in self._pages(f"/api/v1/courses/{course_id}/assignments"):
            batch.assignments.append(ExtAssignment(f"{course_id}:{item['id']}", course_id, item.get("name") or "Assignment",
                                                   parse_time(item.get("due_at")), item.get("points_possible")))
        points = {a.external_id: a.points for a in batch.assignments if a.course == course_id}
        for sub in self._pages(f"/api/v1/courses/{course_id}/students/submissions", {"student_ids[]": "all"}):
            email = email_of.get(sub.get("user_id"))
            if not email:
                continue
            key = f"{course_id}:{sub['assignment_id']}"
            possible = points.get(key)
            score = sub.get("score")
            pct = round(float(score) / float(possible) * 100, 1) if score is not None and possible else None
            batch.submissions.append(ExtSubmission(key, email, parse_time(sub.get("submitted_at")), pct,
                                                   bool(sub.get("missing"))))
