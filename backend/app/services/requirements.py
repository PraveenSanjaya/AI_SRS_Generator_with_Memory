"""Requirement lifecycle: creation with stable IDs, revisions, approval, rejection, supersession."""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import BadRequest, Conflict
from app.models import Conflict as ConflictRow
from app.models import Requirement, RequirementEvidence, RequirementRevision, utcnow
from app.services.audit import audit
from app.services.ids import PREFIX, next_display_id

EDITABLE = ("title", "description", "type", "priority", "actors", "acceptance_criteria", "assumptions")
ACTIVE_STATUSES = ("draft", "needs_clarification", "approved")


def snapshot(r: Requirement) -> dict:
    return {
        "display_id": r.display_id, "title": r.title, "description": r.description, "type": r.type,
        "priority": r.priority, "status": r.status, "actors": list(r.actors), "origin": r.origin,
        "acceptance_criteria": list(r.acceptance_criteria), "assumptions": list(r.assumptions), "revision": r.revision,
    }


def _revision(db: Session, r: Requirement, user_id: uuid.UUID | None, note: str) -> None:
    db.add(RequirementRevision(project_id=r.project_id, requirement_id=r.id, revision=r.revision,
                               snapshot=snapshot(r), change_note=note, changed_by=user_id))


def create_requirement(db: Session, project_id: uuid.UUID, data: dict, user_id: uuid.UUID | None,
                       evidence: list[dict] | None = None, note: str = "Created") -> Requirement:
    rtype = data["type"]
    if rtype not in PREFIX:
        raise BadRequest(f"Unknown requirement type {rtype!r}")
    origin = data.get("origin", "source_statement")
    status = data.get("status") or ("needs_clarification" if origin == "ai_suggestion" else "draft")
    r = Requirement(
        project_id=project_id, display_id=next_display_id(db, project_id, PREFIX[rtype]),
        title=data["title"].strip(), description=data["description"].strip(), type=rtype,
        priority=data.get("priority", "medium"), status=status, actors=data.get("actors", []),
        acceptance_criteria=data.get("acceptance_criteria", []), assumptions=data.get("assumptions", []),
        origin=origin,
    )
    db.add(r)
    db.flush()
    for e in evidence or []:
        db.add(RequirementEvidence(project_id=project_id, requirement_id=r.id, chunk_id=e["chunk_id"], quote=e["quote"]))
    _revision(db, r, user_id, note)
    db.flush()
    return r


def update_requirement(db: Session, r: Requirement, changes: dict, user_id: uuid.UUID | None, note: str = "Edited") -> Requirement:
    changed = {k: v for k, v in changes.items() if k in EDITABLE and v is not None and getattr(r, k) != v}
    if not changed:
        return r
    if r.status in ("rejected", "superseded"):
        raise Conflict(f"A {r.status} requirement cannot be edited", "invalid_state")
    if "type" in changed and changed["type"] not in PREFIX:
        raise BadRequest("Unknown requirement type")
    for k, v in changed.items():
        setattr(r, k, v)
    if r.status == "approved":  # editing invalidates the approval: never keep an approval for unreviewed text
        r.status, r.approved_by, r.approved_at = "draft", None, None
        note += " (approval revoked; re-approval required)"
        audit(db, "requirement.approval_revoked", r.project_id, user_id, "requirement", r.id)
    r.revision += 1
    r.updated_at = utcnow()
    _revision(db, r, user_id, note)
    db.flush()
    return r


def open_conflicts_for(db: Session, r: Requirement) -> list[ConflictRow]:
    return list(db.scalars(select(ConflictRow).where(
        ConflictRow.project_id == r.project_id, ConflictRow.status == "open",
        ((ConflictRow.left_id == r.id) | (ConflictRow.right_id == r.id)))))


def approve(db: Session, r: Requirement, user_id: uuid.UUID) -> Requirement:
    if r.status in ("rejected", "superseded"):
        raise Conflict(f"A {r.status} requirement cannot be approved", "invalid_state")
    if r.status == "approved":
        return r
    if open_conflicts_for(db, r):
        raise Conflict("Resolve the open conflict(s) involving this requirement before approving it", "open_conflict")
    r.status, r.approved_by, r.approved_at = "approved", user_id, utcnow()
    r.revision += 1
    _revision(db, r, user_id, "Approved")
    audit(db, "requirement.approved", r.project_id, user_id, "requirement", r.id, display_id=r.display_id)
    db.flush()
    return r


def reject(db: Session, r: Requirement, user_id: uuid.UUID, reason: str = "") -> Requirement:
    if r.status == "superseded":
        raise Conflict("A superseded requirement cannot be rejected", "invalid_state")
    r.status, r.approved_by, r.approved_at = "rejected", None, None
    r.revision += 1
    _revision(db, r, user_id, f"Rejected. {reason}".strip())
    audit(db, "requirement.rejected", r.project_id, user_id, "requirement", r.id, reason=reason)
    db.flush()
    return r


def supersede(db: Session, r: Requirement, by: Requirement | None, user_id: uuid.UUID | None, note: str = "") -> Requirement:
    if by is not None and (by.project_id != r.project_id or by.id == r.id):
        raise BadRequest("Invalid superseding requirement")
    r.status, r.approved_by, r.approved_at = "superseded", None, None
    r.superseded_by_id = by.id if by else None
    r.revision += 1
    _revision(db, r, user_id, f"Superseded by {by.display_id}" if by else (note or "Superseded"))
    audit(db, "requirement.superseded", r.project_id, user_id, "requirement", r.id, by=by.display_id if by else None)
    db.flush()
    return r
