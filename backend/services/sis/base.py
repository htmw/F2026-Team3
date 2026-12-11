"""SIS / LMS connectors (spec 41 Phase B): the records a provider returns and the shared HTTP client.

A connector fetches everything for the terms Acadmate knows into a `Batch` before sync.py writes anything, so a
provider error never leaves half a sync behind. Emails and course codes are how records are matched."""
import logging
import re
import time as clock
from dataclasses import dataclass, field
from datetime import datetime

import httpx

logger = logging.getLogger("acadmate.sis")

TIMEOUT = 20  # seconds
RETRIES = 3
TRANSPORT: httpx.BaseTransport | None = None  # tests put an httpx.MockTransport here
CODE = re.compile(r"\b([A-Z]{2,4}) ?(\d{3}[A-Z]?)\b")


class ConnectorError(Exception):
    """A provider problem; the message is shown to the admin (never contains a token)."""


@dataclass
class ExtCourse:
    external_id: str
    code: str  # normalised "CS 608"; "" when none could be read
    term: str  # the term's name, e.g. "Fall 2026"
    name: str = ""
    site_url: str | None = None


@dataclass
class ExtEnrollment:
    course: str  # ExtCourse.external_id
    email: str
    status: str = "in_progress"  # in_progress, completed, failed, withdrawn
    grade: str | None = None  # final letter grade (SIS)
    score: float | None = None  # current course score in % (LMS)


@dataclass
class ExtAssignment:
    external_id: str
    course: str
    title: str
    due_at: datetime | None
    points: float | None = None


@dataclass
class ExtSubmission:
    assignment: str  # ExtAssignment.external_id
    email: str
    submitted_at: datetime | None = None
    score: float | None = None  # % of the points
    missing: bool = False


@dataclass
class ExtAttendance:
    course: str
    email: str
    held: int
    absences: int


@dataclass
class Batch:
    courses: list[ExtCourse] = field(default_factory=list)
    enrollments: list[ExtEnrollment] = field(default_factory=list)
    assignments: list[ExtAssignment] = field(default_factory=list)
    submissions: list[ExtSubmission] = field(default_factory=list)
    attendance: list[ExtAttendance] = field(default_factory=list)
    cursor: str | None = None  # newest change seen (for the next incremental fetch)


def normalise_code(text: str | None) -> str:
    """"CS608-01 Algorithms" -> "CS 608"; "" when there is no course code in it."""
    match = CODE.search((text or "").upper())
    return f"{match.group(1)} {match.group(2)}" if match else ""


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class Http:
    """A small JSON client: 20 s timeout, retries on 429 / 5xx with backoff (Retry-After when given)."""

    def __init__(self, provider: str, base_url: str, headers: dict | None = None):
        self.provider = provider
        self.base_url = base_url.rstrip("/")
        self.client = httpx.Client(base_url=self.base_url, headers=headers or {}, timeout=TIMEOUT,
                                   transport=TRANSPORT, follow_redirects=True)

    def close(self) -> None:
        self.client.close()

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        for attempt in range(RETRIES + 1):
            try:
                response = self.client.request(method, url, **kwargs)
            except httpx.HTTPError as err:
                if attempt == RETRIES:
                    raise ConnectorError(f"{self.provider} can't be reached at {self.base_url}: "
                                         f"{err.__class__.__name__}.") from None
                clock.sleep(min(2 ** attempt, 8) * 0.25)
                continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < RETRIES:
                    wait = response.headers.get("Retry-After")
                    clock.sleep(min(float(wait), 10) if wait and wait.isdigit() else min(2 ** attempt, 8) * 0.25)
                    continue
            if response.status_code >= 400:
                raise ConnectorError(f"{self.provider} answered {response.status_code}: {_short(response)}")
            return response
        raise ConnectorError(f"{self.provider} didn't answer.")  # pragma: no cover

    def get_json(self, url: str, **kwargs):
        response = self.request("GET", url, **kwargs)
        try:
            return response.json(), response
        except ValueError:
            raise ConnectorError(f"{self.provider} sent something that isn't JSON.") from None


def _short(response: httpx.Response) -> str:
    try:
        body = response.json()
        if isinstance(body, dict):
            errors = body.get("errors")
            if isinstance(errors, list) and errors and isinstance(errors[0], dict):
                return str(errors[0].get("message") or response.reason_phrase)[:160]
            return str(body.get("message") or body.get("error") or response.reason_phrase)[:160]
    except ValueError:
        pass
    return response.reason_phrase or "error"
