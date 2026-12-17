import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.db import get_db
from app.deps import Access, editor, viewer
from app.errors import NotFound
from app.models import (
    Conflict as ConflictRow,
)
from app.models import (
    Decision,
    Requirement,
    RequirementRevision,
    Source,
    SourceChunk,
)
from app.services import conflicts as conflictsvc
from app.services import requirements as reqsvc

router = APIRouter(prefix="/api/projects/{project_id}", tags=["requirements"])
TYPES = "^(functional|non_functional|interface|data|constraint)$"


class ReqIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = Field(min_length=3)
    type: str = Field(pattern=TYPES)
    priority: str = Field(default="medium", pattern="^(high|medium|low)$")
    actors: list[str] = []
    acceptance_criteria: list[str] = []
    assumptions: list[str] = []


class ReqPatch(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=300)
    description: str | None = Field(default=None, min_length=3)
    type: str | None = Field(default=None, pattern=TYPES)
    priority: str | None = Field(default=None, pattern="^(high|medium|low)$")
    actors: list[str] | None = None
    acceptance_criteria: list[str] | None = None
    assumptions: list[str] | None = None
    change_note: str = Field(default="Edited", max_length=500)


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=1000)


class SupersedeIn(BaseModel):
    superseded_by_id: uuid.UUID | None = None
    reason: str = Field(default="", max_length=1000)


class ResolveIn(BaseModel):
    resolution: str = Field(pattern="^(keep_left|keep_right|keep_both|merge)$")
    note: str = Field(default="", max_length=2000)


def _evidence(db: Session, r: Requirement) -> list[dict]:
    out = []
    for e in r.evidence:
        ch = db.get(SourceChunk, e.chunk_id)
        src = db.get(Source, ch.source_id) if ch else None
        out.append({"chunk_id": str(e.chunk_id), "quote": e.quote, "source_id": str(ch.source_id) if ch else None,
                    "source_title": src.title if src else "(deleted)", "location": ch.location if ch else ""})
    return out


def _load(db: Session, a: Access, rid: uuid.UUID) -> Requirement:
    r = db.get(Requirement, rid)
    if not r or r.project_id != a.pid:
        raise NotFound("Requirement")
    return r


@router.get("/requirements")
def list_requirements(q: str = "", status: str = "", type: str = "", priority: str = "",
                      limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                      a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    stmt = select(Requirement).where(Requirement.project_id == a.pid)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(Requirement.title).like(like), func.lower(Requirement.description).like(like),
                              func.lower(Requirement.display_id).like(like)))
    for col, val in ((Requirement.status, status), (Requirement.type, type), (Requirement.priority, priority)):
        if val:
            stmt = stmt.where(col == val)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Requirement.display_id).limit(limit).offset(offset)).all()
    open_ids = {x for c in db.scalars(select(ConflictRow).where(ConflictRow.project_id == a.pid, ConflictRow.status == "open"))
                for x in (c.left_id, c.right_id)}
    return {"items": [ser.requirement(r, _evidence(db, r), int(r.id in open_ids)) for r in rows], "total": total}


@router.post("/requirements", status_code=201)
def create(body: ReqIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    r = reqsvc.create_requirement(db, a.pid, {**body.model_dump(), "origin": "user_authored"}, a.user.id, note="Authored by user")
    db.commit()
    return ser.requirement(r, [])


@router.get("/requirements/{rid}")
def get(rid: uuid.UUID, a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    r = _load(db, a, rid)
    return ser.requirement(r, _evidence(db, r), len(reqsvc.open_conflicts_for(db, r)))


@router.patch("/requirements/{rid}")
def patch(rid: uuid.UUID, body: ReqPatch, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    r = _load(db, a, rid)
    reqsvc.update_requirement(db, r, body.model_dump(exclude={"change_note"}), a.user.id, body.change_note)
    db.commit()
    return ser.requirement(r, _evidence(db, r))


@router.get("/requirements/{rid}/revisions")
def revisions(rid: uuid.UUID, a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    _load(db, a, rid)
    rows = db.scalars(select(RequirementRevision).where(RequirementRevision.requirement_id == rid)
                      .order_by(RequirementRevision.revision.desc()))
    return {"items": [{"revision": x.revision, "change_note": x.change_note, "snapshot": x.snapshot,
                       "created_at": ser.iso(x.created_at)} for x in rows]}


@router.post("/requirements/{rid}/approve")
def approve(rid: uuid.UUID, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    r = reqsvc.approve(db, _load(db, a, rid), a.user.id)
    db.commit()
    return ser.requirement(r, _evidence(db, r))


@router.post("/requirements/{rid}/reject")
def reject(rid: uuid.UUID, body: ReasonIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    r = reqsvc.reject(db, _load(db, a, rid), a.user.id, body.reason)
    db.commit()
    return ser.requirement(r, _evidence(db, r))


@router.post("/requirements/{rid}/supersede")
def supersede(rid: uuid.UUID, body: SupersedeIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    r = _load(db, a, rid)
    by = _load(db, a, body.superseded_by_id) if body.superseded_by_id else None
    reqsvc.supersede(db, r, by, a.user.id, body.reason)
    db.commit()
    return ser.requirement(r, _evidence(db, r))


# --- conflicts -------------------------------------------------------------------------------
def _label(db: Session, kind: str, id_: uuid.UUID) -> str:
    obj = db.get(Requirement if kind == "requirement" else Decision, id_)
    if not obj:
        return "(missing)"
    text = obj.title if isinstance(obj, Requirement) else obj.statement
    return f"{obj.display_id}: {text}"


@router.get("/conflicts")
def list_conflicts(status: str = "", a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    stmt = select(ConflictRow).where(ConflictRow.project_id == a.pid)
    if status:
        stmt = stmt.where(ConflictRow.status == status)
    rows = db.scalars(stmt.order_by(ConflictRow.created_at.desc())).all()
    return {"items": [ser.conflict(c, _label(db, c.left_type, c.left_id), _label(db, c.right_type, c.right_id)) for c in rows]}


@router.post("/conflicts/{cid}/resolve")
def resolve(cid: uuid.UUID, body: ResolveIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    c = db.get(ConflictRow, cid)
    if not c or c.project_id != a.pid:
        raise NotFound("Conflict")
    conflictsvc.resolve(db, c, body.resolution, body.note, a.user.id)
    db.commit()
    return ser.conflict(c, _label(db, c.left_type, c.left_id), _label(db, c.right_type, c.right_id))
