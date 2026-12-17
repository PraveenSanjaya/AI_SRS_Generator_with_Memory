import io

import pytest
from docx import Document
from pypdf import PdfReader

from app.integrations.github import mock_tracker
from app.services.srs import SECTION_TITLES
from tests.conftest import NOTES


@pytest.fixture
def project(api, client, owner):
    pid = api.project(owner, "Reservations")
    api.paste(owner, pid, NOTES)
    for key in ("tables are free", "double bookings", "walk-ins"):
        api.approve(owner, pid, api.by_text(owner, pid, key)["id"])
    return pid


def _generate(client, h, pid, doc=None):
    r = client.post(f"/api/projects/{pid}/srs/generate", json={"document_id": doc}, headers=h)
    assert r.status_code == 202, r.text
    job = client.get(f"/api/projects/{pid}/jobs/{r.json()['id']}", headers=h).json()
    assert job["status"] == "succeeded", job
    return job["result"]


def test_generate_has_all_sections_trace_and_unresolved_labels(client, owner, project):
    res = _generate(client, owner, project)
    v = client.get(f"/api/projects/{project}/srs/versions/{res['version_id']}", headers=owner).json()
    assert [s["key"] for s in v["sections"]] == [k for k, _ in SECTION_TITLES] and len(v["sections"]) == 16
    body = {s["key"]: s["content"] for s in v["sections"]}
    assert "FR-001" in body["functional"] and "| FR-001 |" in body["traceability"]
    assert "Notes (line" in body["traceability"]  # evidence location reaches the matrix
    assert "DRAFT NOTICE" in body["introduction"] and "cancellation deadline" in body["open_items"].lower()
    assert "MOCK" in body["metadata"] and "not certified" in body["metadata"]
    assert v["generation"]["mock_ai"] is True and v["status"] == "draft"


def test_versions_are_immutable_and_edits_create_new_versions(client, owner, project):
    res = _generate(client, owner, project)
    doc = res["srs_document_id"]
    v1 = client.get(f"/api/projects/{project}/srs/versions/{res['version_id']}", headers=owner).json()
    save = client.post(f"/api/projects/{project}/srs/{doc}/versions", headers=owner,
                       json={"base_version": 1, "sections": {"scope": "Hand written scope."}, "change_note": "scope"})
    assert save.status_code == 201 and save.json()["version"] == 2
    again = client.get(f"/api/projects/{project}/srs/versions/{res['version_id']}", headers=owner).json()
    assert again["sections"] == v1["sections"]  # v1 untouched
    stale = client.post(f"/api/projects/{project}/srs/{doc}/versions", headers=owner, json={"base_version": 1, "sections": {"scope": "x"}})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_version"
    nochange = client.post(f"/api/projects/{project}/srs/{doc}/versions", headers=owner, json={"base_version": 2, "sections": {"scope": "Hand written scope."}})
    assert nochange.status_code == 400
    bad = client.post(f"/api/projects/{project}/srs/{doc}/versions", headers=owner, json={"base_version": 2, "sections": {"nope": "x"}})
    assert bad.status_code == 400
    cmp_ = client.get(f"/api/projects/{project}/srs/{doc}/compare", params={"from": 1, "to": 2}, headers=owner).json()
    changed = [s for s in cmp_["sections"] if s["state"] != "same"]
    assert [s["key"] for s in changed] == ["scope"] and "+Hand written scope." in changed[0]["diff"]


def test_regeneration_never_silently_replaces_manual_edits(client, owner, project, api):
    res = _generate(client, owner, project)
    doc = res["srs_document_id"]
    client.post(f"/api/projects/{project}/srs/{doc}/versions", headers=owner, json={"base_version": 1, "sections": {"scope": "MANUAL SCOPE"}})
    api.approve(owner, project, api.by_text(owner, project, "tables are free")["id"])  # no-op, already approved
    r2 = _generate(client, owner, project, doc)
    v3 = client.get(f"/api/projects/{project}/srs/versions/{r2['version_id']}", headers=owner).json()
    scope = next(s for s in v3["sections"] if s["key"] == "scope")
    assert v3["version"] == 3 and scope["content"] == "MANUAL SCOPE" and scope["manual"] and "regenerated" in scope
    other = next(s for s in v3["sections"] if s["key"] == "functional")
    assert not other["manual"]


def test_approval_blocked_by_conflicts_and_override_requires_owner_reason(client, api, owner, project):
    res = _generate(client, owner, project)
    vid = res["version_id"]
    base = f"/api/projects/{project}/srs/versions/{vid}/approve"
    blocked = client.post(base, json={}, headers=owner)  # critical cancellation question is unanswered
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "approval_blocked"
    editor = api.login("ed@example.com")
    client.put(f"/api/projects/{project}/members", json={"email": "ed@example.com", "role": "editor"}, headers=owner)
    assert client.post(base, json={"override_reason": "ship it"}, headers=editor).status_code == 403
    ok = client.post(base, json={"override_reason": "Client accepted the open items in writing"}, headers=owner)
    assert ok.status_code == 200 and ok.json()["status"] == "approved" and "accepted" in ok.json()["override_reason"]
    assert client.post(base, json={}, headers=owner).status_code == 409


def test_exports_docx_and_pdf_are_complete_and_readable(client, owner, project):
    res = _generate(client, owner, project)
    vid = res["version_id"]
    d = client.get(f"/api/projects/{project}/srs/versions/{vid}/export", params={"format": "docx"}, headers=owner)
    assert d.status_code == 200 and "wordprocessingml" in d.headers["content-type"] and "attachment" in d.headers["content-disposition"]
    doc = Document(io.BytesIO(d.content))
    headings = [p.text for p in doc.paragraphs if p.style.name == "Heading 1"]
    assert headings == [t for _, t in SECTION_TITLES]
    assert len(doc.tables) >= 3  # revision history, definitions, traceability (+ acceptance)
    trace = next(t for t in doc.tables if t.rows[0].cells[0].text == "Requirement" and t.rows[0].cells[-1].text == "Source evidence")
    assert trace.rows[1].cells[0].text.startswith(("FR-", "NFR-")) and "Notes" in trace.rows[1].cells[3].text
    assert any("DRAFT" in p.text for p in doc.paragraphs)
    p = client.get(f"/api/projects/{project}/srs/versions/{vid}/export", params={"format": "pdf"}, headers=owner)
    assert p.status_code == 200 and p.content.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(p.content))
    text = "\n".join(pg.extract_text() for pg in reader.pages)
    assert len(reader.pages) >= 3 and "Software Requirements Specification" in text
    for _, title in SECTION_TITLES:
        assert title.split(". ", 1)[1] in text, title
    assert "Requirement Traceability Matrix" in text and "FR-001" in text and "MOCK" in text
    assert client.get(f"/api/projects/{project}/srs/versions/{vid}/export", params={"format": "exe"}, headers=owner).status_code == 422


def test_other_project_cannot_read_or_export_srs(api, client, owner, project):
    res = _generate(client, owner, project)
    intruder = api.login("evil@example.com")
    other = api.project(intruder, "mine")
    for url in (f"/api/projects/{project}/srs/versions/{res['version_id']}",
                f"/api/projects/{other}/srs/versions/{res['version_id']}",
                f"/api/projects/{other}/srs/versions/{res['version_id']}/export?format=pdf"):
        assert client.get(url, headers=intruder).status_code == 404


# ---------------------------------------------------------------------------- GitHub
def _preview(client, h, pid, ids, repo="acme/reservations"):
    return client.post(f"/api/projects/{pid}/integrations/github/preview", json={"requirement_ids": ids, "repository": repo}, headers=h)


def _approved_ids(api, owner, project):
    return [r["id"] for r in api.reqs(owner, project, status="approved")]


def test_preview_does_not_create_and_creation_requires_confirmation(client, api, owner, project):
    ids = _approved_ids(api, owner, project)
    g = f"/api/projects/{project}/integrations/github"
    assert client.put(g, json={"repository": "not a repo"}, headers=owner).status_code == 400
    assert client.put(g, json={"repository": "acme/reservations"}, headers=owner).status_code == 200
    pv = _preview(client, owner, project, ids).json()["items"]
    assert len(pv) == len(ids) and all(i["title"].startswith("[") and "srs-req:" in i["body"] for i in pv)
    assert any("Source evidence" in i["body"] for i in pv)
    assert mock_tracker().create_calls == 0
    no_confirm = client.post(g + "/issues", json={"requirement_ids": ids, "repository": "acme/reservations"}, headers=owner)
    assert no_confirm.status_code == 409 and no_confirm.json()["error"]["code"] == "confirmation_required"
    assert mock_tracker().create_calls == 0


def test_create_issues_duplicate_prevention(client, api, owner, project):
    ids = _approved_ids(api, owner, project)
    g = f"/api/projects/{project}/integrations/github"
    client.put(g, json={"repository": "acme/reservations"}, headers=owner)
    body = {"requirement_ids": ids, "repository": "acme/reservations", "confirm": True}
    first = client.post(g + "/issues", json=body, headers=owner).json()
    assert first["overall"] == "success" and {r["status"] for r in first["results"]} == {"created"}
    second = client.post(g + "/issues", json=body, headers=owner).json()
    assert {r["status"] for r in second["results"]} == {"skipped_existing"} and len(mock_tracker().issues["acme/reservations"]) == len(ids)
    assert len(client.get(g + "/mappings", headers=owner).json()["items"]) == len(ids)
    assert _preview(client, owner, project, ids).json()["items"][0]["already_created"]["number"]


def test_only_approved_requirements_and_same_project(client, api, owner, project):
    draft = next(r["id"] for r in api.reqs(owner, project) if r["status"] != "approved")
    assert _preview(client, owner, project, [draft]).status_code == 400
    other = api.project(owner, "other")
    assert _preview(client, owner, other, _approved_ids(api, owner, project)).status_code == 400


def test_rate_limit_partial_failure_and_retry(client, api, owner, project):
    ids = _approved_ids(api, owner, project)
    g = f"/api/projects/{project}/integrations/github"
    client.put(g, json={"repository": "acme/reservations"}, headers=owner)
    body = {"requirement_ids": ids, "repository": "acme/reservations", "confirm": True}
    mock_tracker().rate_limit_after = 1
    r = client.post(g + "/issues", json=body, headers=owner).json()
    assert r["overall"] == "partial"
    assert [x["status"] for x in r["results"]] == ["created", "retry", "retry"][: len(ids)]
    mock_tracker().rate_limit_after = None
    r2 = client.post(g + "/issues", json=body, headers=owner).json()
    assert r2["overall"] == "success" and len(mock_tracker().issues["acme/reservations"]) == len(ids)


def test_uncertain_create_reconciles_instead_of_duplicating(client, api, owner, project):
    ids = _approved_ids(api, owner, project)[:1]
    g = f"/api/projects/{project}/integrations/github"
    client.put(g, json={"repository": "acme/reservations"}, headers=owner)
    title_part = api.reqs(owner, project, status="approved")[0]["display_id"]
    mock_tracker().uncertain_titles = {title_part}
    r = client.post(g + "/issues", json={"requirement_ids": ids, "repository": "acme/reservations", "confirm": True}, headers=owner).json()
    assert r["results"][0]["status"] == "reconciled"
    assert len(mock_tracker().issues["acme/reservations"]) == 1  # the issue that was created remotely is adopted


def test_individual_failure_reported(client, api, owner, project):
    reqs = api.reqs(owner, project, status="approved")
    g = f"/api/projects/{project}/integrations/github"
    client.put(g, json={"repository": "acme/reservations"}, headers=owner)
    mock_tracker().fail_titles = {reqs[0]["display_id"]}
    r = client.post(g + "/issues", json={"requirement_ids": [x["id"] for x in reqs], "repository": "acme/reservations", "confirm": True}, headers=owner).json()
    assert r["overall"] == "partial" and r["results"][0]["status"] == "failed"
    assert client.post(g + "/issues", json={"requirement_ids": [reqs[0]["id"]], "repository": "other/repo", "confirm": True}, headers=owner).status_code == 400


def test_viewer_cannot_create_issues(client, api, owner, project):
    v = api.login("v@example.com")
    client.put(f"/api/projects/{project}/members", json={"email": "v@example.com", "role": "viewer"}, headers=owner)
    r = client.post(f"/api/projects/{project}/integrations/github/issues", headers=v,
                    json={"requirement_ids": _approved_ids(api, owner, project), "repository": "acme/reservations", "confirm": True})
    assert r.status_code == 403
