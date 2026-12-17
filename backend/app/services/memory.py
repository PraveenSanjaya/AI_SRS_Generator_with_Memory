"""Structured project memory: decisions (versioned, never silently overwritten) and derived summaries."""
import hashlib
import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.runner import run_task
from app.errors import BadRequest, Conflict
from app.models import ClarificationQuestion, Decision, DecisionRevision, MemorySummary, Requirement
from app.services.audit import audit
from app.services.ids import next_display_id


def _snap(d: Decision) -> dict:
    return {"display_id": d.display_id, "category": d.category, "topic": d.topic, "statement": d.statement,
            "approval_state": d.approval_state, "status": d.status, "provenance": d.provenance, "revision": d.revision}


def create_decision(db: Session, project_id: uuid.UUID, category: str, topic: str, statement: str, provenance: str,
                    approval_state: str, user_id: uuid.UUID | None, question_id: uuid.UUID | None = None) -> Decision:
    if provenance == "ai_suggestion" and approval_state == "approved":
        raise Conflict("AI suggestions cannot be approved automatically", "invalid_state")
    d = Decision(project_id=project_id, display_id=next_display_id(db, project_id, "DEC"), category=category,
                 topic=topic[:200], statement=statement, provenance=provenance, approval_state=approval_state,
                 created_by=user_id, question_id=question_id)
    db.add(d)
    db.flush()
    db.add(DecisionRevision(project_id=project_id, decision_id=d.id, revision=1, snapshot=_snap(d), changed_by=user_id))
    audit(db, "decision.created", project_id, user_id, "decision", d.id, display_id=d.display_id, approval=approval_state)
    return d


def revise_decision(db: Session, d: Decision, user_id: uuid.UUID, statement: str | None = None,
                    topic: str | None = None, category: str | None = None) -> Decision:
    if d.status == "superseded":
        raise Conflict("Superseded decisions are preserved read-only; supersede the active one instead", "invalid_state")
    if statement:
        d.statement = statement
    if topic:
        d.topic = topic[:200]
    if category:
        d.category = category
    d.revision += 1
    d.provenance = "user_authored"
    d.approval_state = "proposed"  # corrected text needs re-approval
    db.add(DecisionRevision(project_id=d.project_id, decision_id=d.id, revision=d.revision, snapshot=_snap(d), changed_by=user_id))
    audit(db, "decision.revised", d.project_id, user_id, "decision", d.id)
    db.flush()
    return d


def set_approval(db: Session, d: Decision, state: str, user_id: uuid.UUID) -> Decision:
    if state not in ("approved", "rejected"):
        raise BadRequest("state must be approved or rejected")
    if d.status == "superseded":
        raise Conflict("Superseded decisions cannot change approval", "invalid_state")
    if state == "approved":
        from app.models import Conflict as ConflictRow

        open_c = db.scalar(select(ConflictRow.id).where(
            ConflictRow.project_id == d.project_id, ConflictRow.status == "open",
            (ConflictRow.left_id == d.id) | (ConflictRow.right_id == d.id)).limit(1))
        if open_c:
            raise Conflict("Resolve the open conflict involving this decision first", "open_conflict")
    d.approval_state = state
    d.revision += 1
    db.add(DecisionRevision(project_id=d.project_id, decision_id=d.id, revision=d.revision, snapshot=_snap(d), changed_by=user_id))
    audit(db, f"decision.{state}", d.project_id, user_id, "decision", d.id)
    db.flush()
    return d


def supersede_decision(db: Session, old: Decision, statement: str, user_id: uuid.UUID) -> Decision:
    if old.status == "superseded":
        raise Conflict("Decision is already superseded", "invalid_state")
    new = create_decision(db, old.project_id, old.category, old.topic, statement, "user_authored", "approved", user_id)
    mark_superseded(db, old, new, user_id)
    return new


def mark_superseded(db: Session, old: Decision, new: Decision | None, user_id: uuid.UUID | None) -> None:
    old.status = "superseded"
    old.superseded_by_id = new.id if new else None
    old.revision += 1
    db.add(DecisionRevision(project_id=old.project_id, decision_id=old.id, revision=old.revision, snapshot=_snap(old), changed_by=user_id))
    audit(db, "decision.superseded", old.project_id, user_id, "decision", old.id, by=new.display_id if new else None)
    db.flush()


REF_RX = re.compile(r"\[((?:FR|NFR|IR|DR|CON|DEC)-\d{3})\]")


def summary_inputs(db: Session, project_id: uuid.UUID) -> dict:
    reqs = db.scalars(select(Requirement).where(Requirement.project_id == project_id, Requirement.status == "approved")
                      .order_by(Requirement.display_id)).all()
    decs = db.scalars(select(Decision).where(Decision.project_id == project_id, Decision.status == "active",
                                             Decision.approval_state == "approved").order_by(Decision.display_id)).all()
    qs = db.scalars(select(ClarificationQuestion).where(ClarificationQuestion.project_id == project_id,
                                                        ClarificationQuestion.status.in_(("open", "deferred")))).all()
    return {
        "requirements": [{"ref": r.display_id, "title": r.title, "type": r.type, "actors": r.actors, "revision": r.revision} for r in reqs],
        "decisions": [{"ref": d.display_id, "category": d.category, "statement": d.statement, "revision": d.revision} for d in decs],
        "open_questions": [q.question for q in qs],
    }


def refresh_summary(db: Session, project_id: uuid.UUID, force: bool = False) -> MemorySummary:
    """Derived context: regenerated only when the approved basis changed."""
    payload = summary_inputs(db, project_id)
    basis = hashlib.sha256(repr(payload).encode()).hexdigest()
    latest = db.scalar(select(MemorySummary).where(MemorySummary.project_id == project_id)
                       .order_by(MemorySummary.created_at.desc()).limit(1))
    if latest and latest.basis_hash == basis and not force:
        return latest
    out = run_task(db, project_id, "summarize_memory", payload).model_dump()
    valid = {x["ref"] for x in payload["requirements"]} | {x["ref"] for x in payload["decisions"]}
    for key in ("scope", "constraints", "decisions"):  # drop lines citing refs that do not exist
        out[key] = [line for line in out[key] if all(r in valid for r in REF_RX.findall(line))]
    row = MemorySummary(project_id=project_id, content=out, basis_hash=basis)
    db.add(row)
    db.flush()
    return row
