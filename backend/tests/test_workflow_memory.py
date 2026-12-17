import uuid

from sqlalchemy import select

from app.db import session_scope
from app.memory.context import assemble_context
from app.models import AuditEvent, Decision
from tests.conftest import FOLLOWUP, NOTES


def _questions(client, h, pid, **p):
    return client.get(f"/api/projects/{pid}/clarifications", params=p, headers=h).json()


def test_clarification_flow_persists_answer_decision_and_criteria(api, client, owner):
    pid = api.project(owner)
    api.paste(owner, pid, NOTES)
    qs = _questions(client, owner, pid)
    assert qs["unresolved"] >= 2
    q = next(x for x in qs["items"] if x["critical"])
    assert q["why_it_matters"] and q["requirement_display_id"]
    res = client.post(f"/api/projects/{pid}/clarifications/{q['id']}/answer", json={"answer": "Customers can cancel up to 2 hours before the reservation time."}, headers=owner).json()
    assert res["decision"] == "DEC-001" and res["question"]["status"] == "answered" and not res["conflicts"]
    req = next(r for r in api.reqs(owner, pid) if r["display_id"] == q["requirement_display_id"])
    assert any("2 hours" in c for c in req["acceptance_criteria"]) and req["status"] == "draft"
    # persisted: a fresh read (as after reload/restart) shows the same state
    again = _questions(client, owner, pid)
    assert next(x for x in again["items"] if x["id"] == q["id"])["answer"].startswith("Customers can cancel")
    mem = client.get(f"/api/projects/{pid}/memory", headers=owner).json()
    assert any(d["approval_state"] == "approved" and d["provenance"] == "user_answer" for d in mem["decisions"])
    assert any("2 hours" in line for line in mem["summary"]["constraints"])
    msgs = client.get(f"/api/projects/{pid}/messages", headers=owner).json()["items"]
    assert any(m["role"] == "user" and "2 hours" in m["content"] for m in msgs)


def test_defer_reopen_and_vague_answer(api, client, owner):
    pid = api.project(owner)
    api.paste(owner, pid, NOTES)
    q = _questions(client, owner, pid)["items"][0]
    assert client.post(f"/api/projects/{pid}/clarifications/{q['id']}/defer", headers=owner).json()["status"] == "deferred"
    assert _questions(client, owner, pid)["unresolved"] >= 1  # deferred still counts as unresolved
    assert client.post(f"/api/projects/{pid}/clarifications/{q['id']}/reopen", headers=owner).json()["status"] == "open"
    r = client.post(f"/api/projects/{pid}/clarifications/{q['id']}/answer", json={"answer": "tbd"}, headers=owner).json()
    assert r["decision"] is None and r["question"]["status"] == "open" and r["warning"]


def test_questions_not_duplicated_on_regenerate(api, client, owner):
    pid = api.project(owner)
    api.paste(owner, pid, NOTES)
    n = _questions(client, owner, pid)["total"]
    assert client.post(f"/api/projects/{pid}/clarifications/generate", headers=owner).json()["created"] == 0
    assert _questions(client, owner, pid)["total"] == n


def test_contradiction_becomes_reviewable_conflict_and_blocks_approval(api, client, owner):
    pid = api.project(owner)
    api.paste(owner, pid, NOTES)
    q = next(x for x in _questions(client, owner, pid)["items"] if x["critical"])
    client.post(f"/api/projects/{pid}/clarifications/{q['id']}/answer", json={"answer": "Customers can cancel up to 2 hours before the reservation time."}, headers=owner)
    cancel = api.by_text(owner, pid, "cancellation deadline")
    api.approve(owner, pid, cancel["id"])
    api.paste(owner, pid, FOLLOWUP, "Follow-up")
    conflicts = client.get(f"/api/projects/{pid}/conflicts", params={"status": "open"}, headers=owner).json()["items"]
    kinds = {c["kind"] for c in conflicts}
    assert "contradiction" in kinds and "memory_conflict" in kinds
    # approved memory is untouched
    assert api.by_text(owner, pid, "cancellation deadline")["status"] == "approved"
    new = next(r for r in api.reqs(owner, pid) if r["open_conflicts"] and r["id"] != cancel["id"])
    blocked = client.post(f"/api/projects/{pid}/requirements/{new['id']}/approve", headers=owner)
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "open_conflict"
    # resolve: keep the approved 2h requirement; the 1h candidate is superseded, never silently overwritten
    for c in conflicts:
        keep = "keep_left"
        r = client.post(f"/api/projects/{pid}/conflicts/{c['id']}/resolve", json={"resolution": keep, "note": "owner confirmed 2h"}, headers=owner)
        assert r.status_code == 200, r.text
    assert client.get(f"/api/projects/{pid}/conflicts", params={"status": "open"}, headers=owner).json()["items"] == []
    assert api.by_text(owner, pid, "make the cancellation deadline 1 hour")["status"] in ("superseded", "rejected")
    assert client.post(f"/api/projects/{pid}/conflicts/{conflicts[0]['id']}/resolve", json={"resolution": "keep_left"}, headers=owner).status_code == 409


def test_memory_conflict_keep_new_supersedes_old_decision_but_preserves_it(api, client, owner):
    pid = api.project(owner)
    api.paste(owner, pid, NOTES)
    q = next(x for x in _questions(client, owner, pid)["items"] if x["critical"])
    client.post(f"/api/projects/{pid}/clarifications/{q['id']}/answer", json={"answer": "Customers can cancel up to 2 hours before the reservation time."}, headers=owner)
    api.paste(owner, pid, FOLLOWUP, "Follow-up")
    mc = next(c for c in client.get(f"/api/projects/{pid}/conflicts", headers=owner).json()["items"] if c["kind"] == "memory_conflict")
    assert client.post(f"/api/projects/{pid}/conflicts/{mc['id']}/resolve", json={"resolution": "keep_right"}, headers=owner).status_code == 200
    decs = client.get(f"/api/projects/{pid}/memory", headers=owner).json()["decisions"]
    old = next(d for d in decs if d["display_id"] == "DEC-001")
    assert old["status"] == "superseded" and "2 hours" in old["statement"]  # history preserved


def test_decision_versioning_and_supersede(api, client, owner):
    pid = api.project(owner)
    d = client.post(f"/api/projects/{pid}/decisions", json={"category": "scope", "topic": "Scope", "statement": "Web only"}, headers=owner).json()
    assert d["approval_state"] == "proposed" and d["provenance"] == "user_authored"
    ap = client.post(f"/api/projects/{pid}/decisions/{d['id']}/approval", json={"state": "approved"}, headers=owner).json()
    assert ap["approval_state"] == "approved"
    fixed = client.patch(f"/api/projects/{pid}/decisions/{d['id']}", json={"statement": "Web and mobile web"}, headers=owner).json()
    assert fixed["revision"] > ap["revision"] and fixed["approval_state"] == "proposed"  # correction needs re-approval
    revs = client.get(f"/api/projects/{pid}/decisions/{d['id']}/revisions", headers=owner).json()["items"]
    assert len(revs) >= 3
    new = client.post(f"/api/projects/{pid}/decisions/{d['id']}/supersede", json={"statement": "Native apps too"}, headers=owner).json()
    mem = client.get(f"/api/projects/{pid}/memory", headers=owner).json()["decisions"]
    assert {x["status"] for x in mem if x["id"] == d["id"]} == {"superseded"} and new["status"] == "active"
    assert client.patch(f"/api/projects/{pid}/decisions/{d['id']}", json={"statement": "x"}, headers=owner).status_code == 409


def test_ai_decision_cannot_be_auto_approved(api):
    import pytest

    from app.errors import AppError
    from app.services import memory as memsvc
    pid = api.project(api.login("o@example.com"))
    with session_scope() as db, pytest.raises(AppError):
        memsvc.create_decision(db, uuid.UUID(pid), "decision", "t", "s", "ai_suggestion", "approved", None)


def test_memory_summary_is_derived_and_regenerates_on_change(api, client, owner):
    pid = api.project(owner)
    api.paste(owner, pid, NOTES)
    s1 = client.get(f"/api/projects/{pid}/memory", headers=owner).json()
    assert s1["summary_is_derived"] and s1["summary"]["scope"] == []  # nothing approved yet
    r = api.by_text(owner, pid, "tables are free")
    api.approve(owner, pid, r["id"])
    s2 = client.get(f"/api/projects/{pid}/memory", headers=owner).json()
    assert any(r["display_id"] in line for line in s2["summary"]["scope"])
    assert any(a["display_id"] == r["display_id"] for a in s2["approved_requirements"])


def test_audit_events_for_approvals(api, client, owner):
    pid = api.project(owner)
    api.paste(owner, pid, NOTES)
    api.approve(owner, pid, api.reqs(owner, pid)[0]["id"])
    with session_scope() as db:
        actions = {e.action for e in db.scalars(select(AuditEvent).where(AuditEvent.project_id == __import__("uuid").UUID(pid)))}
    assert {"project.created", "source.added", "requirement.approved"} <= actions
    assert db is not None and Decision is not None


def test_context_assembly_budget_prioritises_authoritative(api, client, owner):
    pid = api.project(owner)
    api.paste(owner, pid, NOTES)
    q = next(x for x in _questions(client, owner, pid)["items"] if x["critical"])
    client.post(f"/api/projects/{pid}/clarifications/{q['id']}/answer", json={"answer": "Customers can cancel up to 2 hours before the reservation time."}, headers=owner)
    with session_scope() as db:
        import uuid
        full = assemble_context(db, uuid.UUID(pid), "cancellation deadline")
        tiny = assemble_context(db, uuid.UUID(pid), "cancellation deadline", budget=400)
    assert full["approved_decisions"] and full["evidence"] and full["recent_messages"] and not full["truncated"]
    assert tiny["truncated"] and tiny["used_chars"] <= 400 + 100
    assert tiny["approved_decisions"] and not tiny["evidence"]  # authoritative facts kept, retrieved text dropped first
    r = client.get(f"/api/projects/{pid}/context-preview", params={"q": "cancellation"}, headers=owner)
    assert r.status_code == 200 and r.json()["approved_decisions"]
