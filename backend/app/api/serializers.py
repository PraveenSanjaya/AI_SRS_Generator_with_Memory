"""Response serializers (plain dicts keep the API explicit and dependency-light)."""
from app.models import (
    BackgroundJob,
    ClarificationQuestion,
    Conflict,
    Decision,
    Requirement,
    Source,
    SrsVersion,
)


def iso(d):  # noqa: ANN001, ANN201
    return d.isoformat() if d else None


def job(j: BackgroundJob) -> dict:
    return {"id": str(j.id), "kind": j.kind, "status": j.status, "progress": j.progress, "attempts": j.attempts,
            "error": j.error, "result": j.result, "target_id": str(j.target_id) if j.target_id else None,
            "queued_at": iso(j.queued_at), "started_at": iso(j.started_at), "finished_at": iso(j.finished_at)}


def source(s: Source, size: int | None = None, filename: str | None = None) -> dict:
    return {"id": str(s.id), "title": s.title, "kind": s.kind, "status": s.status, "status_message": s.status_message,
            "flags": s.flags, "version": s.current_version, "size_bytes": size, "filename": filename,
            "created_at": iso(s.created_at)}


def requirement(r: Requirement, evidence: list[dict] | None = None, open_conflicts: int = 0) -> dict:
    return {"id": str(r.id), "display_id": r.display_id, "title": r.title, "description": r.description, "type": r.type,
            "priority": r.priority, "status": r.status, "actors": r.actors, "acceptance_criteria": r.acceptance_criteria,
            "assumptions": r.assumptions, "origin": r.origin, "revision": r.revision,
            "superseded_by_id": str(r.superseded_by_id) if r.superseded_by_id else None,
            "approved_at": iso(r.approved_at), "created_at": iso(r.created_at), "updated_at": iso(r.updated_at),
            "evidence": evidence if evidence is not None else [], "open_conflicts": open_conflicts}


def question(q: ClarificationQuestion, answer: str | None, req_display: str | None) -> dict:
    return {"id": str(q.id), "question": q.question, "why_it_matters": q.why_it_matters, "status": q.status,
            "critical": q.critical, "requirement_id": str(q.requirement_id) if q.requirement_id else None,
            "requirement_display_id": req_display, "source_id": str(q.source_id) if q.source_id else None,
            "answer": answer, "created_at": iso(q.created_at)}


def decision(d: Decision) -> dict:
    return {"id": str(d.id), "display_id": d.display_id, "category": d.category, "topic": d.topic,
            "statement": d.statement, "provenance": d.provenance, "approval_state": d.approval_state,
            "status": d.status, "superseded_by_id": str(d.superseded_by_id) if d.superseded_by_id else None,
            "revision": d.revision, "created_at": iso(d.created_at)}


def conflict(c: Conflict, left: str = "", right: str = "") -> dict:
    return {"id": str(c.id), "kind": c.kind, "status": c.status, "summary": c.summary, "left_type": c.left_type,
            "left_id": str(c.left_id), "left_label": left, "right_type": c.right_type, "right_id": str(c.right_id),
            "right_label": right, "resolution": c.resolution, "resolution_note": c.resolution_note,
            "created_at": iso(c.created_at), "resolved_at": iso(c.resolved_at)}


def srs_version(v: SrsVersion, full: bool = True) -> dict:
    d = {"id": str(v.id), "document_id": str(v.srs_document_id), "version": v.version, "status": v.status,
         "change_note": v.change_note, "override_reason": v.override_reason, "created_at": iso(v.created_at)}
    if full:
        d.update(sections=v.sections, generation=v.snapshot.get("generation", {}))
    return d
