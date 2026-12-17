import io
import uuid

import pytest
from docx import Document
from reportlab.pdfgen import canvas
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db import session_scope
from app.models import Requirement, SourceChunk
from tests.conftest import NOTES


def _upload(client, h, pid, name, data, ctype="application/octet-stream"):
    return client.post(f"/api/projects/{pid}/sources", files={"file": (name, data, ctype)}, headers=h)


def test_upload_txt_md_extracts_and_previews(api, client, owner):
    pid = api.project(owner)
    r = _upload(client, owner, pid, "notes.txt", NOTES.encode())
    assert r.status_code == 202 and r.json()["job"]["id"]
    sid = r.json()["source"]["id"]
    prev = client.get(f"/api/projects/{pid}/sources/{sid}", headers=owner).json()
    assert prev["status"] == "processed" and "double bookings" in prev["extracted_text"]
    assert prev["chunks"] and prev["chunks"][0]["location"].startswith("line")
    assert _upload(client, owner, pid, "n.md", b"# Notes\n\n- Customers must be able to pay online.\n").status_code == 202


def test_upload_docx(api, client, owner):
    d = Document()
    d.add_paragraph("Customers must be able to reset their password by email.")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Admin", "Administrators must export reports."
    buf = io.BytesIO()
    d.save(buf)
    pid = api.project(owner)
    sid = _upload(client, owner, pid, "spec.docx", buf.getvalue()).json()["source"]["id"]
    prev = client.get(f"/api/projects/{pid}/sources/{sid}", headers=owner).json()
    assert prev["status"] == "processed" and "reset their password" in prev["extracted_text"] and "export reports" in prev["extracted_text"]


def _pdf(text: str | None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    if text:
        c.drawString(72, 750, text)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_pdf_text_and_page_location(api, client, owner):
    pid = api.project(owner)
    sid = _upload(client, owner, pid, "a.pdf", _pdf("Customers must receive an email confirmation.")).json()["source"]["id"]
    prev = client.get(f"/api/projects/{pid}/sources/{sid}", headers=owner).json()
    assert prev["status"] == "processed" and prev["chunks"][0]["location"] == "page 1"


def test_pdf_without_text_is_not_pretend_ocr(api, client, owner):
    pid = api.project(owner)
    r = _upload(client, owner, pid, "scan.pdf", _pdf(None))
    sid = r.json()["source"]["id"]
    prev = client.get(f"/api/projects/{pid}/sources/{sid}", headers=owner).json()
    assert prev["status"] == "no_text" and "OCR" in prev["status_message"]
    assert api.reqs(owner, pid) == []


def test_upload_validation(api, client, owner, settings, monkeypatch):
    pid = api.project(owner)
    r = _upload(client, owner, pid, "evil.exe", b"MZ")
    assert r.status_code == 400 and r.json()["error"]["code"] == "unsupported_type"
    assert _upload(client, owner, pid, "empty.txt", b"  ").json()["error"]["code"] == "empty_file"
    monkeypatch.setattr(settings, "max_upload_bytes", 50)
    big = _upload(client, owner, pid, "big.txt", b"x" * 500)
    assert big.status_code == 400 and big.json()["error"]["code"] == "file_too_large"


def test_unsafe_filename_never_reaches_storage_path(api, client, owner, settings):
    pid = api.project(owner)
    r = _upload(client, owner, pid, "../../etc/passwd.txt", b"Customers must log in.")
    assert r.status_code == 202
    from pathlib import Path
    root = Path(settings.storage_local_dir).resolve()
    files = [p for p in (root / pid).rglob("*") if p.is_file()]
    assert len(files) == 1 and files[0].suffix == ".txt" and "passwd" not in files[0].name
    assert not (root.parent / "etc").exists()
    assert client.get(f"/api/projects/{pid}/sources", headers=owner).json()["items"][0]["filename"] == "passwd.txt"


def test_reprocess_is_idempotent(api, client, owner):
    pid = api.project(owner)
    sid = api.paste(owner, pid, NOTES)["source"]["id"]
    before = [(r["display_id"], r["title"]) for r in api.reqs(owner, pid)]
    for _ in range(2):
        assert client.post(f"/api/projects/{pid}/sources/{sid}/process", headers=owner).status_code == 202
    after = [(r["display_id"], r["title"]) for r in api.reqs(owner, pid)]
    assert before == after and len(set(after)) == len(after)
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(SourceChunk)) >= 1


def test_requirements_have_valid_evidence(api, client, owner):
    pid = api.project(owner)
    src = api.paste(owner, pid, NOTES)["source"]["id"]
    sources = client.get(f"/api/projects/{pid}/sources/{src}", headers=owner).json()
    chunk_ids = {c["id"] for c in sources["chunks"]}
    srcs = [r for r in api.reqs(owner, pid) if r["origin"] == "source_statement"]
    assert srcs
    for r in srcs:
        assert r["evidence"], r["display_id"]
        for e in r["evidence"]:
            assert e["chunk_id"] in chunk_ids and e["quote"] in sources["extracted_text"] and e["source_title"] == "Notes"
    sugg = [r for r in api.reqs(owner, pid) if r["origin"] == "ai_suggestion"]
    assert all(r["status"] == "needs_clarification" and not r["evidence"] for r in sugg)  # inferred, never auto-approved


def test_stable_unique_ids_per_type(api, client, owner):
    pid = api.project(owner)
    other = api.project(owner, "other")
    ids = []
    for i in range(3):
        r = client.post(f"/api/projects/{pid}/requirements", headers=owner, json={
            "title": f"Functional {i}", "description": "Customers can do thing", "type": "functional"})
        ids.append(r.json()["display_id"])
    n = client.post(f"/api/projects/{pid}/requirements", headers=owner, json={"title": "Perf one", "description": "within 2 seconds", "type": "non_functional"})
    o = client.post(f"/api/projects/{other}/requirements", headers=owner, json={"title": "Other one", "description": "Another project", "type": "functional"})
    assert ids == ["FR-001", "FR-002", "FR-003"] and n.json()["display_id"] == "NFR-001" and o.json()["display_id"] == "FR-001"


def test_db_enforces_unique_display_id_and_approval_consistency(api, owner):
    pid = api.project(owner)
    with session_scope() as db:
        db.add(Requirement(project_id=uuid.UUID(pid), display_id="FR-900", title="a", description="b", type="functional"))
    with pytest.raises(IntegrityError), session_scope() as db:
        db.add(Requirement(project_id=uuid.UUID(pid), display_id="FR-900", title="c", description="d", type="functional"))
    with pytest.raises(IntegrityError), session_scope() as db:  # approved without approver is rejected by the database
        db.add(Requirement(project_id=uuid.UUID(pid), display_id="FR-901", title="c", description="d", type="functional", status="approved"))


def test_edit_approve_reject_supersede_and_revisions(api, client, owner):
    pid = api.project(owner)
    api.paste(owner, pid, NOTES)
    r = api.by_text(owner, pid, "double bookings")
    base = f"/api/projects/{pid}/requirements/{r['id']}"
    ap = api.approve(owner, pid, r["id"])
    assert ap["status"] == "approved"
    ed = client.patch(base, json={"title": "No double bookings ever", "change_note": "tighten"}, headers=owner).json()
    assert ed["status"] == "draft" and ed["revision"] > ap["revision"]  # edit revokes the approval
    revs = client.get(base + "/revisions", headers=owner).json()["items"]
    assert [x["revision"] for x in revs] == sorted([x["revision"] for x in revs], reverse=True)
    assert any(x["change_note"] == "Approved" for x in revs) and any("revoked" in x["change_note"] for x in revs)
    assert client.post(base + "/reject", json={"reason": "nope"}, headers=owner).json()["status"] == "rejected"
    assert client.post(base + "/approve", headers=owner).status_code == 409  # cannot approve a rejected requirement
    other = api.by_text(owner, pid, "tables are free")
    s = client.post(f"/api/projects/{pid}/requirements/{other['id']}/supersede", json={"superseded_by_id": r["id"]}, headers=owner).json()
    assert s["status"] == "superseded" and s["superseded_by_id"] == r["id"]
    assert client.patch(f"/api/projects/{pid}/requirements/{other['id']}", json={"title": "edit after supersede"}, headers=owner).status_code == 409


def test_filters_and_search(api, client, owner):
    pid = api.project(owner)
    api.paste(owner, pid, NOTES)
    assert api.reqs(owner, pid, type="non_functional")
    assert all(r["type"] == "non_functional" for r in api.reqs(owner, pid, type="non_functional"))
    assert [r for r in api.reqs(owner, pid, q="double")]
    assert api.reqs(owner, pid, q="zzzzzz") == []
    assert client.get(f"/api/projects/{pid}/requirements", params={"limit": 2}, headers=owner).json()["total"] >= 3
