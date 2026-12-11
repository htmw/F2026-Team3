"""OneRoster 1.1 REST (spec 41): terms, classes, student enrollments and final grades from a student information
system that publishes OneRoster (Ellucian publishes it for Banner, as do most SIS vendors). OAuth 2 client
credentials. No assignments or attendance: those come from the learning platform or the CSV import."""
import httpx

from services.sis import base
from services.sis.base import Batch, ConnectorError, ExtCourse, ExtEnrollment, Http, normalise_code

NAME = "OneRoster"
PREFIX = "/ims/oneroster/v1p1"
LIMIT = 500
MAX_PAGES = 200


class OneRosterConnector:
    def __init__(self, kind: str, config: dict):
        missing = [k for k in ("baseUrl", "tokenUrl", "clientId", "clientSecret") if not config.get(k)]
        if missing:
            raise ConnectorError("Enter the OneRoster address, token URL, client ID and client secret.")
        self.config = config
        self.final_category = (config.get("finalCategory") or "Final Grade").lower()
        self.http: Http | None = None

    def _connect(self) -> Http:
        if self.http is None:
            try:
                with httpx.Client(timeout=base.TIMEOUT, transport=base.TRANSPORT) as client:
                    response = client.post(self.config["tokenUrl"], data={"grant_type": "client_credentials"},
                                           auth=(self.config["clientId"], self.config["clientSecret"]))
            except httpx.HTTPError as err:
                raise ConnectorError(f"{NAME} sign-in can't be reached: {err.__class__.__name__}.") from None
            if response.status_code >= 400:
                raise ConnectorError(f"{NAME} sign-in answered {response.status_code}: check the client ID and secret.")
            token = (response.json() or {}).get("access_token") if response.content else None
            if not token:
                raise ConnectorError(f"{NAME} sign-in sent no access token.")
            self.http = Http(NAME, self.config["baseUrl"], {"Authorization": f"Bearer {token}"})
        return self.http

    def _all(self, path: str, key: str, params: dict | None = None) -> list:
        http, rows, offset = self._connect(), [], 0
        for _ in range(MAX_PAGES):
            body, response = http.get_json(f"{PREFIX}{path}", params={**(params or {}), "limit": LIMIT, "offset": offset})
            page = (body or {}).get(key, []) if isinstance(body, dict) else []
            rows.extend(page)
            total = response.headers.get("X-Total-Count")
            offset += len(page)
            if not page or len(page) < LIMIT or (total and total.isdigit() and offset >= int(total)):
                return rows
        return rows

    def close(self) -> None:
        if self.http is not None:
            self.http.close()

    def test(self) -> None:
        try:
            self._all("/academicSessions", "academicSessions", {"filter": "type='term'"})
        finally:
            self.close()

    def fetch(self, terms: list[str], cursor: str | None) -> Batch:
        batch = Batch()
        try:
            sessions = {s["sourcedId"]: s.get("title") for s in self._all("/academicSessions", "academicSessions")
                        if s.get("title") in terms}
            if not sessions:
                return batch
            users = {u["sourcedId"]: (u.get("email") or "").strip() for u in self._all("/users", "users")}
            classes = {}
            for cls in self._all("/classes", "classes"):
                term = next((sessions[t["sourcedId"]] for t in cls.get("terms") or [] if t.get("sourcedId") in sessions), None)
                if term is None:
                    continue
                code = normalise_code(cls.get("classCode") or cls.get("title"))
                classes[cls["sourcedId"]] = term
                batch.courses.append(ExtCourse(cls["sourcedId"], code, term, cls.get("title", "")))
            finals = self._final_grades(set(classes))
            for row in self._all("/enrollments", "enrollments", {"filter": "role='student'"}):
                class_id = (row.get("class") or {}).get("sourcedId")
                email = users.get((row.get("user") or {}).get("sourcedId"), "")
                if class_id not in classes or not email:
                    continue
                status = "withdrawn" if row.get("status") == "tobedeleted" else "in_progress"
                grade = finals.get((class_id, (row.get("user") or {}).get("sourcedId")))
                batch.enrollments.append(ExtEnrollment(class_id, email, status, grade))
        finally:
            self.close()
        return batch

    def _final_grades(self, class_ids: set[str]) -> dict[tuple[str, str], str]:
        """(class, user) -> final letter grade, from the results of line items in the final-grade category."""
        line_items = {}
        for item in self._all("/lineItems", "lineItems"):
            category = ((item.get("category") or {}).get("title") or (item.get("category") or {}).get("sourcedId") or "").lower()
            class_id = (item.get("class") or {}).get("sourcedId")
            if class_id in class_ids and category == self.final_category:
                line_items[item["sourcedId"]] = class_id
        grades = {}
        if not line_items:
            return grades
        for result in self._all("/results", "results"):
            class_id = line_items.get((result.get("lineItem") or {}).get("sourcedId"))
            letter = (result.get("comment") or result.get("textScore") or "").strip().upper()
            if class_id and letter:
                grades[(class_id, (result.get("student") or {}).get("sourcedId"))] = letter
        return grades
