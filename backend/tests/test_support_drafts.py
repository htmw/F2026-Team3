from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from models import AcademicIntervention, Advisor, AdvisorStudentAssignment, AdvisorNote, AuditEvent, Message
from services.ai import context, gemini_engine, settings as ai_settings

URL = '/api/v1/advisor/advisees/101/interventions/draft'


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(ai_settings, 'ai_settings', lambda db: deepcopy(ai_settings.DEFAULTS))
    monkeypatch.setattr(ai_settings, 'gemini_available', lambda: True)
    monkeypatch.setenv('ACADMATE_AI_SUPPORT_ENABLED', 'true')
    fake = MagicMock()
    fake.models.generate_content.return_value = SimpleNamespace(candidates=[SimpleNamespace(finish_reason='STOP')],
        text=json.dumps({'title': 'Review your course workload',
                         'description': 'Discuss your current courses and agree on a manageable next step with your advisor.',
                         'rationale': 'Your current courses and remaining requirements give the discussion a starting point.',
                         'evidence_ids': ['get_degree_audit']}))
    monkeypatch.setattr(gemini_engine, 'client', lambda: fake)
    return fake


def test_draft_requires_advisor_assignment_before_provider(client, as_user, db, provider):
    assert client.post(URL).status_code == 401
    as_user('student')
    assert client.post(URL).status_code == 403
    user = as_user('advisor')
    advisor = db.query(Advisor).filter(Advisor.user_id == user.user_id).one()
    other = db.query(AdvisorStudentAssignment).filter(AdvisorStudentAssignment.advisor_id != advisor.advisor_id).first()
    assert other is not None
    assert client.post(URL.replace('/101/', f'/{other.student_id}/')).status_code == 403
    assert client.post(URL.replace('/101/', '/999999/')).status_code in (403, 404)
    provider.models.generate_content.assert_not_called()


def test_draft_is_read_only_private_and_sharing_is_explicit(client, as_user, db, provider):
    as_user('advisor')
    count = lambda model: db.query(model).count()
    before = tuple(count(m) for m in (AcademicIntervention, Message, AuditEvent))
    response = client.post(URL)
    assert response.status_code == 200, response.text
    draft = response.json()
    assert draft['requiresReview'] is True and draft['provider'] == 'Gemini'
    assert 'dueDate' not in draft and 'id' not in draft
    assert tuple(count(m) for m in (AcademicIntervention, Message, AuditEvent)) == before
    contents = provider.models.generate_content.call_args.kwargs['contents']
    for note in db.query(AdvisorNote).filter(AdvisorNote.student_id == 101):
        assert note.text not in contents
    assert 'evidence' in json.loads(contents)
    config = provider.models.generate_content.call_args.kwargs['config']
    assert config.response_json_schema['additionalProperties'] is False
    assert config.response_schema is None
    # The draft endpoint never creates a student-visible record. The existing save route does.
    shared = client.post('/api/v1/advisor/advisees/101/interventions', json={
        'title': 'Advisor edited title', 'description': draft['description'], 'dueDate': None})
    assert shared.status_code == 201
    assert shared.json()['title'] == 'Advisor edited title'
    assert shared.json()['status'] == 'open'


@pytest.mark.parametrize('bad', [
    '{bad json',
    json.dumps({'title': 'x', 'description': 'x', 'rationale': 'x', 'evidence_ids': ['invented-source']}),
    json.dumps({'title': '', 'description': 'x', 'rationale': 'x', 'evidence_ids': ['get_degree_audit']}),
])
def test_invalid_provider_output_never_becomes_an_action(client, as_user, provider, bad):
    as_user('advisor')
    provider.models.generate_content.return_value.text = bad
    response = client.post(URL)
    assert response.status_code == 503 and response.json()['error']['code'] == 'SUPPORT_DRAFT_UNAVAILABLE'
    assert bad not in response.text


def test_provider_failure_is_safe_and_manual_creation_remains_available(client, as_user, provider):
    as_user('advisor')
    provider.models.generate_content.side_effect = RuntimeError('SECRET PROVIDER DETAIL')
    result = client.post(URL)
    assert result.status_code == 503 and 'SECRET PROVIDER DETAIL' not in result.text
    result = client.post('/api/v1/advisor/advisees/101/interventions', json={'title': 'Manual follow-up'})
    assert result.status_code == 201


def test_disabled_ai_and_no_allowed_context_do_not_call_provider(client, as_user, provider, monkeypatch):
    as_user('advisor')
    original = context.build
    def disabled(db, student):
        ctx = original(db, student)
        ctx['settings']['features']['advisor'] = False
        return ctx
    monkeypatch.setattr(context, 'build', disabled)
    assert client.post(URL).status_code == 403
    provider.models.generate_content.assert_not_called()


def test_no_permitted_sources_does_not_call_provider(client, as_user, provider, monkeypatch):
    as_user('advisor')
    from services import support_drafts
    monkeypatch.setattr(support_drafts, 'build_tools', lambda *args: ([], [], {}, {}))
    assert client.post(URL).status_code == 409
    provider.models.generate_content.assert_not_called()


def test_truncated_output_is_not_returned(client, as_user, provider):
    as_user('advisor')
    provider.models.generate_content.return_value.candidates[0].finish_reason = 'MAX_TOKENS'
    assert client.post(URL).status_code == 503
