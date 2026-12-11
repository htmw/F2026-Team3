"""Knowledge base (spec 39): upload and parsing, chunking, approval, versions, search, catalog sync and audit.
Every upload uses a unique token so tests never collide on the duplicate check in the shared session database."""
import io
import json
import uuid
from datetime import timedelta
from urllib.parse import quote

import pytest

from core.time import today
from database import SessionLocal
from models import AuditEvent, CatalogDraft, KnowledgeChunk, KnowledgeDocument, User
from services import admin_catalog
from services import knowledge
from services.knowledge import chunker, parsers
from services.knowledge.parsers import Block, Page

BASE = "/api/v1/admin/knowledge"


def token() -> str:
    return "zq" + uuid.uuid4().hex[:10]


def upload(client, data: bytes, filename: str, **meta):
    meta.setdefault("category", "policy")
    return client.post(BASE, content=data, headers={"Content-Type": "application/octet-stream", "X-Filename": filename,
                                                    "X-Knowledge-Meta": quote(json.dumps(meta))})


def policy_md(word: str) -> bytes:
    return (f"# Handbook {word}\n\n## Rules\n\nThe {word} rule says students must register before the deadline and "
            f"keep their {word} status current every term.\n\n### Details\n\nMore {word} details are listed here for "
            "students who want to know how the process works in practice.\n").encode()


def find(client, q: str, audience: str = "student", **params):
    response = client.get(f"{BASE}/search", params={"q": q, "audience": audience, **params})
    assert response.status_code == 200, response.text
    return response.json()["hits"]


def make_pdf(pages: list[str]) -> bytes:
    """A minimal valid PDF with one text line per page (Helvetica), written by hand so no library is needed."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content_id = len(objects)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
                       "/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")  # BytesIO(initial) would start writing at 0, over the header
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1"))
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


@pytest.fixture
def admin(client, as_user):
    return as_user("admin")


# --- seed and listing ------------------------------------------------------------------------------------------------

def test_seeded_documents(client, admin):
    body = client.get(BASE).json()
    by_id = {d["id"]: d for d in body["documents"]}
    assert {i: by_id[i]["status"] for i in (2401, 2402, 2403, 2404, 2405)} == {
        2401: "Live", 2402: "Live", 2403: "Live", 2404: "Live", 2405: "Draft"}
    assert by_id[2403]["system"] and by_id[2403]["category"] == "catalog"
    assert body["summary"]["live"] >= 4 and body["summary"]["drafts"] >= 1 and body["summary"]["passages"] > 0
    policies = client.get(f"{BASE}?category=policy&status=live").json()["documents"]
    assert 2401 in [d["id"] for d in policies] and all(d["category"] == "policy" for d in policies)


def test_only_admins(client, as_user):
    as_user("student")
    assert client.get(BASE).status_code == 403
    assert upload(client, b"hello world text", "a.txt").status_code == 403


# --- upload and parsing ----------------------------------------------------------------------------------------------

def test_markdown_upload_keeps_headings(client, admin):
    word = token()
    response = upload(client, policy_md(word), f"{word}.md", owner="Registrar")
    assert response.status_code == 201, response.text
    doc = response.json()
    assert (doc["status"], doc["contentType"], doc["version"], doc["owner"]) == ("Draft", "markdown", 1, "Registrar")
    assert doc["passages"] >= 1 and doc["title"] == word
    headings = [p["heading"] for p in doc["passagesPreview"]]
    assert f"Handbook {word} › Rules" in headings


def test_text_and_html_uploads(client, admin):
    word = token()
    text = f"ENROLLMENT RULES\n\nEvery {word} student registers each term before the add deadline closes.\n".encode()
    doc = upload(client, text, f"{word}.txt").json()
    assert doc["contentType"] == "text" and doc["passagesPreview"][0]["heading"] == "ENROLLMENT RULES"
    other = token()
    html = (f"<html><head><style>x{{}}</style></head><body><nav>menu</nav><h1>Guide {other}</h1>"
            f"<p>The {other} guide explains how withdrawal works for graduate students.</p></body></html>").encode()
    doc = upload(client, html, f"{other}.html").json()
    assert doc["contentType"] == "html" and "menu" not in doc["passagesPreview"][0]["preview"]


def test_type_comes_from_the_bytes(client, admin):
    fake_pdf = upload(client, f"%PDF-1.4 not really {token()}".encode(), "notes.txt").json()
    assert fake_pdf["contentType"] == "pdf" and fake_pdf["status"] == "Failed" and fake_pdf["error"]
    not_word = upload(client, f"plain text {token()}".encode(), "report.docx").json()
    assert not_word["status"] == "Failed" and not_word["error"] == parsers.UNSUPPORTED
    binary = upload(client, b"\x00\x01\x02" + token().encode(), "data.bin").json()
    assert binary["error"] == parsers.UNSUPPORTED


def test_pdf_pages_and_failures(client, admin):
    pytest.importorskip("pypdf")
    word = token()
    filler = " Students should read this rule carefully before they register for the next term of study." * 8
    doc = upload(client, make_pdf([f"Page one says {word} applies to probation.{filler}",
                                   f"Page two says {word} applies to withdrawal.{filler}"]), f"{word}.pdf").json()
    assert doc["status"] == "Draft" and doc["pageCount"] == 2
    assert {p["pageNumber"] for p in doc["passagesPreview"]} == {1, 2}

    empty = upload(client, make_pdf([""]) + token().encode(), "scan.pdf").json()
    assert empty["status"] == "Failed" and empty["error"] == parsers.NO_TEXT

    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(make_pdf([f"secret {token()}"]))))
    writer.encrypt("open-sesame")
    buffer = io.BytesIO()
    writer.write(buffer)
    locked = upload(client, buffer.getvalue(), "locked.pdf").json()
    assert locked["status"] == "Failed" and locked["error"] == parsers.ENCRYPTED


def test_docx_headings_and_tables(client, admin):
    docx = pytest.importorskip("docx")
    word = token()
    document = docx.Document()
    document.add_heading(f"Handbook {word}", level=1)
    document.add_heading("Deadlines", level=2)
    document.add_paragraph(f"The {word} deadline is two weeks before the last day of classes for every course.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Add", "Week 1"
    buffer = io.BytesIO()
    document.save(buffer)
    doc = upload(client, buffer.getvalue(), f"{word}.docx").json()
    assert doc["contentType"] == "docx" and doc["status"] == "Draft"
    assert f"Handbook {word} › Deadlines" in [p["heading"] for p in doc["passagesPreview"]]


def test_upload_validation(client, admin):
    assert upload(client, b"", "a.txt").status_code == 400
    too_big = upload(client, b"a" * (knowledge.MAX_BYTES + 1), "big.txt")
    assert (too_big.status_code, too_big.json()["error"]["code"]) == (413, "FILE_TOO_LARGE")
    no_name = client.post(BASE, content=b"text here", headers={"Content-Type": "application/octet-stream"})
    assert no_name.status_code == 400
    bad_meta = client.post(BASE, content=b"text here", headers={"Content-Type": "application/octet-stream",
                                                                "X-Filename": "a.txt", "X-Knowledge-Meta": "%7Bnope"})
    assert bad_meta.json()["error"]["code"] == "BAD_META"
    assert upload(client, b"text here", "a.txt", category="gossip").status_code == 422
    dates = upload(client, f"dated {token()} text for students".encode(), "d.txt",
                   effectiveFrom="2026-09-01", effectiveTo="2026-08-01")
    assert dates.status_code == 422 and dates.json()["error"]["details"][0]["field"] == "effectiveTo"


def test_duplicate_file(client, admin):
    data = policy_md(token())
    first = upload(client, data, "one.md").json()
    second = upload(client, data, "two.md")
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "DUPLICATE_DOCUMENT"
    assert second.json()["error"]["details"] == [{"documentId": first["id"]}]


# --- chunker ---------------------------------------------------------------------------------------------------------

def test_chunker_sections_and_overlap():
    sentence = "Students must follow this rule in every term of study. "
    pages = [Page(1, [Block("Policies", 1), Block("Probation", 2), *[Block((sentence * 5).strip())] * 4,
                      Block("Withdrawal", 2), Block(sentence * 3)])]
    chunks = chunker.chunk(pages)
    probation = [c for c in chunks if c.heading == "Policies › Probation"]
    withdrawal = [c for c in chunks if c.heading == "Policies › Withdrawal"]
    assert len(probation) >= 2 and len(withdrawal) == 1
    assert all(len(c.content) <= chunker.SIZE + chunker.OVERLAP + 60 for c in chunks)
    # The second probation passage starts with the end of the first; withdrawal never repeats probation text.
    assert probation[1].content.startswith("Students must follow")
    assert withdrawal[0].content == (sentence * 3).strip()


def test_chunker_splits_long_paragraphs_by_sentence():
    text = " ".join(f"Sentence number {i} explains one more rule for students." for i in range(60))
    chunks = chunker.chunk([Page(None, [Block(text)])])
    assert len(chunks) > 2 and all(c.content.endswith(".") for c in chunks)


# --- approval, live filter and audience ------------------------------------------------------------------------------

def test_only_live_documents_are_searchable(client, admin, db):
    word = token()
    doc = upload(client, policy_md(word), f"{word}.md").json()
    assert find(client, word) == []
    assert {h["documentId"] for h in find(client, word, includeDrafts="true")} == {doc["id"]}

    approved = client.post(f"{BASE}/{doc['id']}/approve").json()
    assert approved["status"] == "Live" and approved["approvedBy"] == "Jordan Lee"
    hits = find(client, word)
    assert hits and hits[0]["documentId"] == doc["id"] and "<mark>" in hits[0]["snippet"]

    assert client.post(f"{BASE}/{doc['id']}/archive").json()["status"] == "Archived"
    assert find(client, word) == []
    assert client.post(f"{BASE}/{doc['id']}/restore").json()["status"] == "Draft"
    client.post(f"{BASE}/{doc['id']}/approve")
    past = today() - timedelta(days=10)
    expired = client.patch(f"{BASE}/{doc['id']}", json={"effectiveFrom": past.isoformat(),
                                                        "effectiveTo": (today() - timedelta(days=1)).isoformat()})
    assert expired.json()["status"] == "Expired"
    assert find(client, word) == []

    actions = [e.action for e in db.query(AuditEvent).filter(AuditEvent.target_type == "knowledge",
                                                             AuditEvent.target_id == str(doc["id"]))]
    assert {"knowledge.upload", "knowledge.approve", "knowledge.archive", "knowledge.restore",
            "knowledge.update"} <= set(actions)


def test_audience_filter(client, admin):
    assert 2404 not in [h["documentId"] for h in find(client, "at-risk outreach steps", "student")]
    assert 2404 in [h["documentId"] for h in find(client, "at-risk outreach steps", "advisor")]
    assert 2405 not in [h["documentId"] for h in find(client, "reduced course load", "student")]  # draft


def test_failed_document_cannot_be_approved(client, admin):
    doc = upload(client, f"%PDF-1.4 broken {token()}".encode(), "broken.pdf").json()
    response = client.post(f"{BASE}/{doc['id']}/approve")
    assert response.status_code == 409


# --- versions and delete ---------------------------------------------------------------------------------------------

def test_new_version_needs_approval_again(client, admin):
    old, new = token(), token()
    doc = upload(client, policy_md(old), f"{old}.md", approve=True).json()
    assert doc["status"] == "Live"
    response = client.post(f"{BASE}/{doc['id']}/versions", content=policy_md(new),
                           headers={"Content-Type": "application/octet-stream", "X-Filename": f"{new}.md"})
    assert response.status_code == 201
    updated = response.json()
    assert (updated["version"], updated["status"]) == (2, "Draft")
    assert [v["version"] for v in updated["versions"]] == [2, 1] and updated["versions"][0]["current"]
    client.post(f"{BASE}/{doc['id']}/approve")
    assert find(client, old) == [] and find(client, new)[0]["documentId"] == doc["id"]

    same = client.post(f"{BASE}/{doc['id']}/versions", content=policy_md(new),
                       headers={"Content-Type": "application/octet-stream", "X-Filename": "again.md"})
    assert same.status_code == 409


def test_failed_version_keeps_the_current_one_live(client, admin):
    word = token()
    doc = upload(client, policy_md(word), f"{word}.md", approve=True).json()
    response = client.post(f"{BASE}/{doc['id']}/versions", content=f"%PDF-1.4 broken {token()}".encode(),
                           headers={"Content-Type": "application/octet-stream", "X-Filename": "v2.pdf"})
    body = response.json()
    assert (body["status"], body["version"]) == ("Live", 1)
    assert body["versions"][0]["status"] == "failed" and not body["versions"][0]["current"]
    assert find(client, word)[0]["documentId"] == doc["id"]


def test_delete_rules(client, admin, db):
    word = token()
    doc = upload(client, policy_md(word), f"{word}.md", approve=True).json()
    assert client.delete(f"{BASE}/{doc['id']}").status_code == 409
    client.post(f"{BASE}/{doc['id']}/archive")
    assert client.delete(f"{BASE}/{doc['id']}").status_code == 204
    assert client.get(f"{BASE}/{doc['id']}").status_code == 404
    assert db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == doc["id"]).count() == 0


def test_download_original_file(client, admin):
    data = policy_md(token())
    doc = upload(client, data, "original.md").json()
    response = client.get(f"{BASE}/{doc['id']}/versions/{doc['versions'][0]['id']}/file")
    assert response.status_code == 200 and response.content == data
    assert "original.md" in response.headers["content-disposition"]


# --- search ----------------------------------------------------------------------------------------------------------

def test_search_ranking_and_fallback(client, admin):
    hits = find(client, "full time credits")
    assert hits[0]["documentId"] == 2401 and "<mark>" in hits[0]["snippet"]
    assert hits[0]["score"] == 1.0 and hits[0]["heading"]
    natural = find(client, "can I take more than 12 credits?")
    assert 2401 in [h["documentId"] for h in natural]
    many = find(client, "students credits course", limit=10)
    counts = {}
    for hit in many:
        counts[hit["documentId"]] = counts.get(hit["documentId"], 0) + 1
    assert max(counts.values()) <= 2
    assert find(client, "a") == [] and find(client, "the and of") == []


def test_snippet_escapes_document_html(client, admin):
    word = token()
    upload(client, f"The {word} form uses <script>alert(1)</script> markup in its examples for students.".encode(),
           f"{word}.txt", approve=True)
    snippet = find(client, word)[0]["snippet"]
    assert "<script>" not in snippet and "&lt;script&gt;" in snippet


# --- catalog sync ----------------------------------------------------------------------------------------------------

def test_catalog_document_is_generated_and_protected(client, admin):
    doc = client.get(f"{BASE}/2403").json()
    assert doc["system"] and doc["status"] == "Live"
    assert client.delete(f"{BASE}/2403").json()["error"]["code"] == "SYSTEM_DOCUMENT"
    assert client.patch(f"{BASE}/2403", json={"title": "Mine"}).status_code == 409
    client.post(f"{BASE}/sync-catalog")  # other tests (CSV course imports) may change the catalog without a publish
    assert client.post(f"{BASE}/sync-catalog").json()["changed"] == 0  # unchanged catalog → no new version
    assert 2403 in [h["documentId"] for h in find(client, "CS 680 Machine Learning prerequisites")]


def test_catalog_publish_refreshes_the_catalog_document(db):
    admin_user = db.get(User, 3)
    db.query(CatalogDraft).delete()
    db.commit()
    before = db.get(KnowledgeDocument, 2403).current_version_id
    try:
        admin_catalog.save_course_draft(db, admin_user, "CS 680", {"offered": False})
        admin_catalog.publish(db, admin_user)
        db.expire_all()
        after = db.get(KnowledgeDocument, 2403)
        assert after.current_version_id != before and after.approval_status == "approved"
    finally:
        admin_catalog.save_course_draft(db, admin_user, "CS 680", {"offered": True})
        admin_catalog.publish(db, admin_user)
        db.query(CatalogDraft).delete()
        db.commit()
