import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIError
from app.api import serializers as ser
from app.db import get_db
from app.deps import Access, editor, viewer
from app.errors import AppError, NotFound
from app.memory.context import assemble_context
from app.memory.retrieval import search
from app.models import (
    ClarificationAnswer,
    ClarificationQuestion,
    Decision,
    DecisionRevision,
    Message,
    Requirement,
)
from app.services import chat as chatsvc
from app.services import clarifications as clarsvc
from app.services import jobs as jobsvc
from app.services import memory as memsvc

router = APIRouter(prefix="/api/projects/{project_id}", tags=["memory"])


class AnswerIn(BaseModel):
    answer: str = Field(min_length=1, max_length=5000)


class DecisionIn(BaseModel):
    category: str = Field(default="decision", pattern="^(scope|actor|constraint|decision|open_issue)$")
    topic: str = Field(min_length=1, max_length=200)
    statement: str = Field(min_length=1, max_length=3000)


class DecisionPatch(BaseModel):
    topic: str | None = Field(default=None, max_length=200)
    statement: str | None = Field(default=None, max_length=3000)
    category: str | None = Field(default=None, pattern="^(scope|actor|constraint|decision|open_issue)$")


class SupersedeIn(BaseModel):
    statement: str = Field(min_length=1, max_length=3000)


class ApprovalIn(BaseModel):
    state: str = Field(pattern="^(approved|rejected)$")


def _q(db: Session, a: Access, qid: uuid.UUID) -> ClarificationQuestion:
    q = db.get(ClarificationQuestion, qid)
    if not q or q.project_id != a.pid:
        raise NotFound("Question")
    return q


def _qser(db: Session, q: ClarificationQuestion) -> dict:
    ans = db.scalar(select(ClarificationAnswer).where(ClarificationAnswer.question_id == q.id)
                    .order_by(ClarificationAnswer.created_at.desc()).limit(1))
    req = db.get(Requirement, q.requirement_id) if q.requirement_id else None
    return ser.question(q, ans.answer if ans else None, req.display_id if req else None)


# --- clarifications ---------------------------------------------------------------------------
@router.get("/clarifications")
def list_questions(status: str = "", a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    stmt = select(ClarificationQuestion).where(ClarificationQuestion.project_id == a.pid)
    if status:
        stmt = stmt.where(ClarificationQuestion.status == status)
    rows = db.scalars(stmt.order_by(ClarificationQuestion.critical.desc(), ClarificationQuestion.created_at)).all()
    items = [_qser(db, q) for q in rows]
    remaining = sum(1 for q in rows if q.status in ("open", "deferred"))
    return {"items": items, "total": len(items), "unresolved": remaining}


@router.post("/clarifications/generate", status_code=200)
def generate(a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    try:
        created = clarsvc.generate_questions(db, a.pid)
    except AIError as e:
        raise AppError(503, "ai_unavailable", str(e)) from e
    db.commit()
    return {"created": len(created)}


@router.post("/clarifications/{qid}/answer")
def answer(qid: uuid.UUID, body: AnswerIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    q = _q(db, a, qid)
    result = clarsvc.answer_question(db, q, body.answer.strip(), a.user.id)
    db.commit()
    return {**result, "question": _qser(db, q)}


@router.post("/clarifications/{qid}/defer")
def defer(qid: uuid.UUID, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    q = _q(db, a, qid)
    clarsvc.defer_question(db, q, a.user.id)
    db.commit()
    return _qser(db, q)


@router.post("/clarifications/{qid}/reopen")
def reopen(qid: uuid.UUID, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    q = _q(db, a, qid)
    clarsvc.reopen_question(db, q, a.user.id)
    db.commit()
    return _qser(db, q)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=5000)


@router.get("/messages")
def messages(limit: int = Query(30, ge=1, le=200), a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(Message).where(Message.project_id == a.pid).order_by(Message.created_at.desc()).limit(limit)).all()
    return {"items": [{"role": m.role, "content": m.content, "at": ser.iso(m.created_at)} for m in reversed(rows)]}


@router.post("/chat")
def chat_turn(body: ChatIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    try:
        res = chatsvc.send_chat_message(db, a.pid, a.user.id, body.message)
    except AIError as e:
        raise AppError(503, "ai_unavailable", str(e)) from e
    db.commit()
    return res


# --- memory & decisions -----------------------------------------------------------------------
@router.get("/memory")
def memory(a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    summary = memsvc.refresh_summary(db, a.pid)
    db.commit()
    decs = db.scalars(select(Decision).where(Decision.project_id == a.pid).order_by(Decision.display_id)).all()
    reqs = db.scalars(select(Requirement).where(Requirement.project_id == a.pid, Requirement.status == "approved")
                      .order_by(Requirement.display_id)).all()
    qs = db.scalars(select(ClarificationQuestion).where(ClarificationQuestion.project_id == a.pid,
                                                        ClarificationQuestion.status.in_(("open", "deferred")))).all()
    return {
        "summary": summary.content, "summary_is_derived": True, "summary_generated_at": ser.iso(summary.created_at),
        "decisions": [ser.decision(d) for d in decs],
        "approved_requirements": [{"display_id": r.display_id, "title": r.title, "type": r.type, "actors": r.actors,
                                   "constraint": r.type in ("constraint", "non_functional")} for r in reqs],
        "open_issues": [{"question": q.question, "critical": q.critical, "status": q.status} for q in qs],
    }


@router.post("/memory/refresh")
def refresh(a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    s = memsvc.refresh_summary(db, a.pid, force=True)
    db.commit()
    return {"summary": s.content}


@router.post("/decisions", status_code=201)
def create_decision(body: DecisionIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    d = memsvc.create_decision(db, a.pid, body.category, body.topic, body.statement, "user_authored", "proposed", a.user.id)
    db.commit()
    return ser.decision(d)


def _d(db: Session, a: Access, did: uuid.UUID) -> Decision:
    d = db.get(Decision, did)
    if not d or d.project_id != a.pid:
        raise NotFound("Decision")
    return d


@router.patch("/decisions/{did}")
def patch_decision(did: uuid.UUID, body: DecisionPatch, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    d = memsvc.revise_decision(db, _d(db, a, did), a.user.id, body.statement, body.topic, body.category)
    db.commit()
    return ser.decision(d)


@router.post("/decisions/{did}/approval")
def decision_approval(did: uuid.UUID, body: ApprovalIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    d = memsvc.set_approval(db, _d(db, a, did), body.state, a.user.id)
    memsvc.refresh_summary(db, a.pid)
    db.commit()
    return ser.decision(d)


@router.post("/decisions/{did}/supersede", status_code=201)
def decision_supersede(did: uuid.UUID, body: SupersedeIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    new = memsvc.supersede_decision(db, _d(db, a, did), body.statement, a.user.id)
    memsvc.refresh_summary(db, a.pid)
    db.commit()
    return ser.decision(new)


@router.get("/decisions/{did}/revisions")
def decision_revisions(did: uuid.UUID, a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    _d(db, a, did)
    rows = db.scalars(select(DecisionRevision).where(DecisionRevision.decision_id == did).order_by(DecisionRevision.revision.desc()))
    return {"items": [{"revision": r.revision, "snapshot": r.snapshot, "created_at": ser.iso(r.created_at)} for r in rows]}


# --- retrieval (project-scoped) -----------------------------------------------------------------
@router.get("/search")
def search_sources(q: str = Query(min_length=1, max_length=500), k: int = Query(5, ge=1, le=20),
                   a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    ps = search(db, a.pid, q, k)
    return {"items": [{"chunk_id": str(p.chunk_id), "source_id": str(p.source_id), "source_title": p.source_title,
                       "location": p.location, "text": p.text, "score": round(p.score, 4), "matched_by": p.matched_by} for p in ps]}


@router.get("/context-preview")
def context_preview(q: str = Query(min_length=1, max_length=500), budget: int | None = Query(None, ge=500, le=100000),
                    a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    return assemble_context(db, a.pid, q, budget)


_ = (BackgroundTasks, jobsvc)
