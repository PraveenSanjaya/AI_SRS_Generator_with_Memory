"""Clarification questions: generation (idempotent), answering, deferral."""
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIError
from app.ai.runner import run_task
from app.errors import Conflict
from app.memory.context import assemble_context
from app.models import (
    ClarificationAnswer,
    ClarificationQuestion,
    ConversationThread,
    Message,
    Requirement,
)
from app.services import conflicts as conflictsvc
from app.services import memory as memsvc
from app.services import requirements as reqsvc
from app.services.audit import audit

log = logging.getLogger("srs.clarify")


def get_thread(db: Session, project_id: uuid.UUID) -> ConversationThread:
    t = db.scalar(select(ConversationThread).where(ConversationThread.project_id == project_id))
    if not t:
        t = ConversationThread(project_id=project_id)
        db.add(t)
        db.flush()
    return t


def add_message(db: Session, project_id: uuid.UUID, role: str, content: str, user_id: uuid.UUID | None = None) -> Message:
    m = Message(project_id=project_id, thread_id=get_thread(db, project_id).id, role=role, content=content, user_id=user_id)
    db.add(m)
    db.flush()
    return m


def generate_questions(db: Session, project_id: uuid.UUID, source_id: uuid.UUID | None = None) -> list[ClarificationQuestion]:
    reqs = list(db.scalars(select(Requirement).where(
        Requirement.project_id == project_id, Requirement.status.in_(("draft", "needs_clarification", "approved")))
        .order_by(Requirement.display_id)))
    by_ref = {r.display_id: r for r in reqs}
    payload = {
        "requirements": [{"ref": r.display_id, "title": r.title, "description": r.description, "type": r.type,
                          "acceptance_criteria": r.acceptance_criteria, "origin": r.origin} for r in reqs],
        "context": assemble_context(db, project_id, "clarification questions for ambiguous requirements"),
    }
    out = run_task(db, project_id, "generate_questions", payload)
    created: list[ClarificationQuestion] = []
    for q in out.questions:
        exists = db.scalar(select(ClarificationQuestion.id).where(
            ClarificationQuestion.project_id == project_id, ClarificationQuestion.dedupe_key == q.dedupe_key))
        if exists:  # answered/deferred/open questions are never re-asked
            continue
        req = by_ref.get(q.requirement_ref or "")
        row = ClarificationQuestion(project_id=project_id, question=q.question, why_it_matters=q.why_it_matters,
                                    dedupe_key=q.dedupe_key, critical=q.critical,
                                    requirement_id=req.id if req else None, source_id=source_id)
        db.add(row)
        if req and req.status == "draft":
            req.status = "needs_clarification"
        created.append(row)
    db.flush()
    return created


def _refresh_requirement_status(db: Session, req_id: uuid.UUID | None) -> None:
    if not req_id:
        return
    req = db.get(Requirement, req_id)
    if req and req.status == "needs_clarification" and req.origin != "ai_suggestion":
        still_open = db.scalar(select(ClarificationQuestion.id).where(
            ClarificationQuestion.requirement_id == req_id, ClarificationQuestion.status == "open").limit(1))
        if not still_open:
            req.status = "draft"


def answer_question(db: Session, q: ClarificationQuestion, answer: str, user_id: uuid.UUID) -> dict:
    """Persist the answer first; AI interpretation failures never lose the user's input."""
    db.add(ClarificationAnswer(project_id=q.project_id, question_id=q.id, answer=answer, answered_by=user_id))
    q.status = "answered"
    add_message(db, q.project_id, "assistant", f"Question: {q.question}")
    add_message(db, q.project_id, "user", answer, user_id)
    audit(db, "clarification.answered", q.project_id, user_id, "question", q.id)
    db.flush()
    req = db.get(Requirement, q.requirement_id) if q.requirement_id else None
    result: dict = {"processed": True, "decision": None, "conflicts": [], "warning": None}
    try:
        payload = {
            "question": q.question, "answer": answer,
            "requirement": {"ref": req.display_id, "title": req.title, "description": req.description} if req else None,
            "context": assemble_context(db, q.project_id, f"{q.question} {answer}"),
        }
        out = run_task(db, q.project_id, "process_answer", payload)
    except AIError as e:
        log.warning("answer_processing_failed type=%s", type(e).__name__)
        result.update(processed=False, warning=f"Your answer was saved, but it could not be interpreted yet: {e}")
        _refresh_requirement_status(db, q.requirement_id)
        return result
    if out.follow_up_needed or not out.decision:
        q.status = "open"
        result.update(processed=True, warning="The answer was too vague to record as a decision; the question stays open.")
        return result
    d = out.decision
    dec = memsvc.create_decision(db, q.project_id, d.category, d.topic, d.statement, "user_answer", "approved", user_id, q.id)
    found = conflictsvc.detect_for_decision(db, dec)
    if found:  # new information conflicts with approved memory: reviewable conflict, nothing silently overwritten
        dec.approval_state = "proposed"
        result["conflicts"] = [str(c.id) for c in found]
    for upd in out.requirement_updates:
        r = req if req and req.display_id == upd.requirement_ref else None
        if r and upd.add_acceptance_criteria:
            reqsvc.update_requirement(db, r, {"acceptance_criteria": r.acceptance_criteria + upd.add_acceptance_criteria},
                                      user_id, f"Clarification {dec.display_id} applied")
    _refresh_requirement_status(db, q.requirement_id)
    memsvc.refresh_summary(db, q.project_id)
    result["decision"] = dec.display_id
    add_message(db, q.project_id, "assistant",
                f"Recorded {dec.display_id} ({'pending conflict review' if found else 'approved'}): {dec.statement}")
    return result


def defer_question(db: Session, q: ClarificationQuestion, user_id: uuid.UUID) -> None:
    if q.status == "answered":
        raise Conflict("Answered questions cannot be deferred", "invalid_state")
    q.status = "deferred"
    audit(db, "clarification.deferred", q.project_id, user_id, "question", q.id)
    _refresh_requirement_status(db, q.requirement_id)


def reopen_question(db: Session, q: ClarificationQuestion, user_id: uuid.UUID) -> None:
    if q.status == "deferred":
        q.status = "open"
        audit(db, "clarification.reopened", q.project_id, user_id, "question", q.id)
