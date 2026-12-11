"""Version approval must bind the actual source bytes and current passages."""
from uuid import uuid4
from sqlalchemy import select
from models import KnowledgeChunk, KnowledgeVersion
from services.knowledge.integrity import verified
from test_knowledge import upload, policy_md, admin
from test_ai_rag import drop_new_threads  # noqa: F401; clean up the provider-call conversation


def test_approved_version_rejects_changed_file(client, admin, db):
    doc = upload(client, policy_md(uuid4().hex), "integrity.md", approve=True).json()
    assert verified(db, doc["id"])
    from models import KnowledgeDocument
    record = db.get(KnowledgeDocument, doc["id"])
    version = db.get(KnowledgeVersion, record.current_version_id)
    version.file_content += b" modified"
    db.flush()
    assert not verified(db, doc["id"])
    db.rollback()


def test_approved_version_rejects_changed_passage(client, admin, db):
    doc = upload(client, policy_md(uuid4().hex), "passage.md", approve=True).json()
    assert verified(db, doc["id"])
    chunk = db.scalar(select(KnowledgeChunk).where(KnowledgeChunk.document_id == doc["id"]))
    chunk.content += " Modified passage."
    db.flush()
    assert not verified(db, doc["id"])
    db.rollback()


def test_replacement_requires_fresh_approval(client, admin, db):
    doc = upload(client, policy_md(uuid4().hex), "replacement.md", approve=True).json()
    assert verified(db, doc["id"])
    response = client.post(f"/api/v1/admin/knowledge/{doc['id']}/versions", content=policy_md(uuid4().hex),
        headers={"Content-Type": "application/octet-stream", "X-Filename": "replacement.md"})
    assert response.status_code == 201, response.text
    assert not verified(db, doc["id"])
    assert client.post(f"/api/v1/admin/knowledge/{doc['id']}/approve").status_code == 200
    assert verified(db, doc["id"])


def test_source_revoked_during_provider_call_is_not_cited(client, admin, as_user, monkeypatch):
    from core.config import settings
    from services.ai import gemini_engine
    from models import KnowledgeDocument
    word = "zq" + uuid4().hex
    doc = upload(client, policy_md(word), "revocation.md", approve=True).json()
    as_user("student")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    def answer(db, student, text, ctx, history):
        assert ctx["rag"]["registry"].items
        record = db.get(KnowledgeDocument, doc["id"])
        record.approval_status = "draft"
        db.commit()
        return {"text": "The university policy requires registration [1].", "payload": {"sources": ["Knowledge base"]}}
    monkeypatch.setattr(gemini_engine, "answer", answer)
    response = client.post("/api/v1/students/me/ai/threads", json={"text": f"What is the {word} policy?"})
    assert response.status_code == 201, response.text
    reply = response.json()["messages"][1]
    assert reply["kind"] == "handoff"
    assert reply["citations"] == []
    assert "requires registration" not in reply["text"]


def test_existing_approval_without_seal_needs_explicit_reapproval(client, admin, db):
    from models import SystemSetting
    from services.knowledge.integrity import KEY
    doc = upload(client, policy_md(uuid4().hex), "existing.md", approve=True).json()
    setting = db.get(SystemSetting, KEY)
    value = dict(setting.value)
    del value[str(doc["id"])]
    setting.value = value
    db.commit()
    assert not verified(db, doc["id"])
    response = client.post(f"/api/v1/admin/knowledge/{doc['id']}/approve")
    assert response.status_code == 200, response.text
    assert verified(db, doc["id"])
