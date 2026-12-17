"""Duplicate / contradiction detection and reviewable resolution."""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.runner import run_task
from app.ai.text import jaccard, stems
from app.errors import BadRequest, Conflict
from app.models import Conflict as ConflictRow
from app.models import Decision, Requirement, utcnow
from app.services import memory as memsvc
from app.services import requirements as reqsvc
from app.services.audit import audit

CANDIDATE_JACCARD = 0.2
LIVE = ("draft", "needs_clarification", "approved")


def _pair_exists(db: Session, project_id: uuid.UUID, a: uuid.UUID, b: uuid.UUID) -> bool:
    return db.scalar(select(ConflictRow.id).where(
        ConflictRow.project_id == project_id,
        ((ConflictRow.left_id == a) & (ConflictRow.right_id == b)) | ((ConflictRow.left_id == b) & (ConflictRow.right_id == a))
    ).limit(1)) is not None


def _classify(db: Session, project_id: uuid.UUID, ta: str, tb: str):  # noqa: ANN202
    if len(stems(ta) & stems(tb)) < 2 and jaccard(stems(ta), stems(tb)) < CANDIDATE_JACCARD:
        return None
    res = run_task(db, project_id, "classify_pair", {"a": {"text": ta}, "b": {"text": tb}})
    return None if res.relation == "unrelated" else res


def _text(r: Requirement) -> str:
    return f"{r.title}. {r.description} " + " ".join(r.acceptance_criteria)


def detect_for_requirements(db: Session, project_id: uuid.UUID, new_ids: list[uuid.UUID]) -> list[ConflictRow]:
    live = list(db.scalars(select(Requirement).where(Requirement.project_id == project_id, Requirement.status.in_(LIVE))
                           .order_by(Requirement.created_at, Requirement.display_id)))
    new = [r for r in live if r.id in set(new_ids)]
    created: list[ConflictRow] = []
    for n in new:
        for o in live:
            if o.id == n.id or _pair_exists(db, project_id, n.id, o.id):
                continue
            res = _classify(db, project_id, _text(n), _text(o))
            if res:
                left, right = (o, n) if o.created_at <= n.created_at else (n, o)
                kind = "duplicate" if res.relation == "duplicate" else "contradiction"
                c = ConflictRow(project_id=project_id, kind=kind, left_type="requirement", left_id=left.id,
                                right_type="requirement", right_id=right.id,
                                summary=f"{left.display_id} and {right.display_id}: {res.rationale}")
                db.add(c)
                db.flush()
                created.append(c)
    decisions = list(db.scalars(select(Decision).where(Decision.project_id == project_id, Decision.status == "active",
                                                       Decision.approval_state == "approved")))
    for n in new:  # new candidate vs approved memory: review, never overwrite
        for d in decisions:
            if _pair_exists(db, project_id, n.id, d.id):
                continue
            res = _classify(db, project_id, _text(n), d.statement)
            if res and res.relation == "contradiction":
                c = ConflictRow(project_id=project_id, kind="memory_conflict", left_type="decision", left_id=d.id,
                                right_type="requirement", right_id=n.id,
                                summary=f"{n.display_id} contradicts approved decision {d.display_id}: {res.rationale}")
                db.add(c)
                db.flush()
                created.append(c)
    return created


def detect_for_decision(db: Session, d: Decision) -> list[ConflictRow]:
    created: list[ConflictRow] = []
    others = db.scalars(select(Decision).where(Decision.project_id == d.project_id, Decision.status == "active",
                                               Decision.approval_state == "approved", Decision.id != d.id))
    for o in others:
        if _pair_exists(db, d.project_id, o.id, d.id):
            continue
        res = _classify(db, d.project_id, d.statement, o.statement)
        if res and res.relation == "contradiction":
            c = ConflictRow(project_id=d.project_id, kind="memory_conflict", left_type="decision", left_id=o.id,
                            right_type="decision", right_id=d.id,
                            summary=f"New decision {d.display_id} contradicts approved {o.display_id}: {res.rationale}")
            db.add(c)
            db.flush()
            created.append(c)
    reqs = db.scalars(select(Requirement).where(Requirement.project_id == d.project_id, Requirement.status == "approved"))
    for r in reqs:
        if _pair_exists(db, d.project_id, r.id, d.id):
            continue
        res = _classify(db, d.project_id, d.statement, _text(r))
        if res and res.relation == "contradiction":
            c = ConflictRow(project_id=d.project_id, kind="memory_conflict", left_type="requirement", left_id=r.id,
                            right_type="decision", right_id=d.id,
                            summary=f"New decision {d.display_id} contradicts approved {r.display_id}: {res.rationale}")
            db.add(c)
            db.flush()
            created.append(c)
    return created


def _load(db: Session, kind: str, id_: uuid.UUID, project_id: uuid.UUID) -> Requirement | Decision:
    model = Requirement if kind == "requirement" else Decision
    obj = db.get(model, id_)
    if obj is None or obj.project_id != project_id:
        raise BadRequest("Conflict references a missing item")
    return obj


def resolve(db: Session, c: ConflictRow, resolution: str, note: str, user_id: uuid.UUID) -> ConflictRow:
    if c.status != "open":
        raise Conflict("Conflict is already resolved", "invalid_state")
    if resolution not in ("keep_left", "keep_right", "keep_both", "merge"):
        raise BadRequest("resolution must be keep_left, keep_right, keep_both or merge")
    if resolution == "merge" and not note.strip():
        raise BadRequest("A note describing the merged outcome is required")
    left = _load(db, c.left_type, c.left_id, c.project_id)
    right = _load(db, c.right_type, c.right_id, c.project_id)
    c.status = "resolved"  # flushed first so approval checks no longer see this conflict as open
    db.flush()
    if resolution != "keep_both":
        winner, loser = (right, left) if resolution == "keep_right" else (left, right)
        if isinstance(winner, Decision) and winner.approval_state == "proposed":
            memsvc.set_approval(db, winner, "approved", user_id)
        if isinstance(loser, Requirement):
            if loser.status not in ("superseded", "rejected"):
                if isinstance(winner, Requirement):
                    reqsvc.supersede(db, loser, winner, user_id)
                else:
                    reqsvc.reject(db, loser, user_id, f"Lost conflict to decision {winner.display_id}")
        else:
            memsvc.mark_superseded(db, loser, winner if isinstance(winner, Decision) else None, user_id)
    c.status, c.resolution, c.resolution_note = "resolved", resolution, note
    c.resolved_by, c.resolved_at = user_id, utcnow()
    audit(db, "conflict.resolved", c.project_id, user_id, "conflict", c.id, resolution=resolution)
    db.flush()
    return c
