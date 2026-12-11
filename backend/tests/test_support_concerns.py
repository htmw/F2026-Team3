from datetime import datetime, time, timedelta, timezone
import json
from unittest.mock import MagicMock

import pytest

from core.time import today
from models import Advisor, AdvisorStudentAssignment, Enrollment
from services import support_concerns
from test_support_drafts import provider

URL = '/api/v1/advisor/advisees/101/interventions/draft'


@pytest.fixture
def selected(db, monkeypatch):
    monkeypatch.setenv('ACADMATE_RISK_MVP_ENABLED', 'true')
    enrollment = db.query(Enrollment).filter(Enrollment.student_id == 101).first()
    cutoff = datetime.combine(today(), time.max, timezone.utc)
    reader = MagicMock(return_value={'status': 'ready', 'evidence': {
        'engagement_change': -0.5, 'clicks_7d': 12, 'active_days_7d': 2,
        'overdue_assignments': 2, 'assessments_due': 3, 'submissions': 1}})
    monkeypatch.setattr(support_concerns, 'read_snapshot', reader)
    return {'enrollmentId': enrollment.enrollment_id, 'kind': 'engagement_decline', 'cutoff': cutoff.isoformat()}, reader


@pytest.mark.parametrize('kind,expected', [('engagement_decline', 'lower'), ('missed_submissions', 'overdue')])
def test_selected_concern_is_server_grounded_without_probabilities(client, as_user, provider, selected, kind, expected):
    as_user('advisor')
    selection, reader = selected
    selection['kind'] = kind
    provider.models.generate_content.return_value.text = json.dumps({
        'title': 'Discuss the course concern', 'description': 'Discuss barriers with your advisor and agree on one next step.',
        'rationale': 'The selected course records support a check-in.', 'evidence_ids': ['selected_course_concern']})
    response = client.post(URL, json={'concern': selection})
    assert response.status_code == 200, response.text
    assert response.json()['requiresReview'] is True
    evidence = json.loads(provider.models.generate_content.call_args.kwargs['contents'])['evidence']
    assert expected in evidence[0]['records']['fact']
    assert evidence[0]['id'] == 'selected_course_concern'
    assert all(row['id'] not in ('get_degree_audit', 'get_transcript') for row in evidence)
    assert 'probability' not in json.dumps(evidence)
    reader.assert_called_once()


def test_incomplete_sources_never_generate_disengagement_claim(client, as_user, provider, selected):
    as_user('advisor')
    selection, reader = selected
    selection['kind'] = 'insufficient_data'
    reader.return_value = {'status': 'unavailable', 'reason': 'Incomplete source coverage', 'evidence': {}}
    result = client.post(URL, json={'concern': selection})
    assert result.status_code == 409
    assert result.json()['error']['code'] == 'SUPPORT_CONCERN_INCOMPLETE'
    provider.models.generate_content.assert_not_called()


@pytest.mark.parametrize('field,value', [('engagement_change', None), ('engagement_change', 0.2), ('overdue_assignments', 0)])
def test_unsupported_concern_is_not_drafted(client, as_user, provider, selected, field, value):
    as_user('advisor')
    selection, reader = selected
    selection['kind'] = 'missed_submissions' if field == 'overdue_assignments' else 'engagement_decline'
    reader.return_value['evidence'][field] = value
    result = client.post(URL, json={'concern': selection})
    assert result.status_code == 409
    provider.models.generate_content.assert_not_called()


def test_other_students_enrollment_cannot_be_used(client, as_user, db, provider, selected):
    as_user('advisor')
    selection, reader = selected
    selection['enrollmentId'] = db.query(Enrollment).filter(Enrollment.student_id != 101).first().enrollment_id
    assert client.post(URL, json={'concern': selection}).status_code == 403
    reader.assert_not_called()
    provider.models.generate_content.assert_not_called()


def test_browser_facts_and_future_cutoffs_are_rejected(client, as_user, provider, selected):
    as_user('advisor')
    selection, reader = selected
    selection['reason'] = 'Invented factual claim'
    assert client.post(URL, json={'concern': selection}).status_code == 422
    selection.pop('reason')
    selection['cutoff'] = datetime.combine(today() + timedelta(days=1), time.max, timezone.utc).isoformat()
    assert client.post(URL, json={'concern': selection}).status_code == 422
    reader.assert_not_called()
    provider.models.generate_content.assert_not_called()


def test_model_must_reference_selected_concern(client, as_user, provider, selected):
    as_user('advisor')
    selection, _ = selected
    # Default fake provider cites the unrelated degree audit. It must not be accepted.
    assert client.post(URL, json={'concern': selection}).status_code == 503


def test_internal_evidence_ids_are_not_shown_to_users(client, as_user, provider, selected):
    as_user('advisor')
    selection, _ = selected
    provider.models.generate_content.return_value.text = json.dumps({
        'title': 'Discuss selected_course_concern',
        'description': 'Review selected_course_concern with your advisor.',
        'rationale': 'Evidence selected_course_concern supports a check-in.',
        'evidence_ids': ['selected_course_concern']})
    response = client.post(URL, json={'concern': selection})
    assert response.status_code == 200, response.text
    for field in ('title', 'description', 'rationale'):
        assert 'selected_course_concern' not in response.json()[field]
        assert 'Declining course activity' in response.json()[field]
