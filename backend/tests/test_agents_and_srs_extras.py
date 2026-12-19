"""Verify 6-agent orchestration, ProjectAnalysisAgent, QualityAssuranceAgent, Markdown export, and section regeneration."""
from fastapi.testclient import TestClient

from app.agents import list_agents
from tests.conftest import NOTES


def test_agents_diagnostics_qa_review_md_export_and_section_regen(client: TestClient, api):
    assert len(list_agents()) == 6

    h = api.login("agents@example.com")
    pid = api.project(h, "Agents Proj")
    api.paste(h, pid, NOTES, "Kickoff notes")

    diag = client.get(f"/api/projects/{pid}/analysis", headers=h)
    assert diag.status_code == 200
    body = diag.json()
    assert len(body["agents"]) == 6
    assert body["analysis"]["source_count"] == 1
    assert "Customer" in body["analysis"]["stakeholders"]

    # Approve one requirement and generate SRS v1
    reqs = api.reqs(h, pid)
    fr = next(r for r in reqs if r["origin"] == "source_statement")
    assert client.post(f"/api/projects/{pid}/requirements/{fr['id']}/approve", json={}, headers=h).status_code == 200

    gen = client.post(f"/api/projects/{pid}/srs/generate", json={}, headers=h)
    assert gen.status_code == 202
    vid = api.job(h, pid, gen.json()["id"])["result"]["version_id"]

    # QualityAssuranceAgent review
    rev = client.post(f"/api/projects/{pid}/srs/versions/{vid}/review", headers=h)
    assert rev.status_code == 200
    rdata = rev.json()
    assert rdata["agent"] == "QualityAssuranceAgent"
    assert 0 <= rdata["score"] <= 100
    assert rdata["section_count"] == 16
    assert len(rdata["suggestions"]) >= 1

    # Markdown export
    md = client.get(f"/api/projects/{pid}/srs/versions/{vid}/export?format=md", headers=h)
    assert md.status_code == 200
    assert "text/markdown" in md.headers["content-type"]
    assert "# Software Requirements Specification" in md.text
    assert "## 1. Document Metadata and Revision History" in md.text

    # Single-section regeneration creates v2 without erasing other sections
    regen = client.post(f"/api/projects/{pid}/srs/versions/{vid}/sections/scope/regenerate", headers=h)
    assert regen.status_code == 201
    v2 = regen.json()
    assert v2["version"] == 2
    assert v2["change_note"] == "Regenerated section: scope"
