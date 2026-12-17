"""Context assembly for AI requests, prioritising authoritative information within a char budget."""
import json
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.memory.retrieval import search
from app.models import (
    ClarificationQuestion,
    Conflict,
    ConversationThread,
    Decision,
    Message,
    Requirement,
)


def _size(x: object) -> int:
    return len(json.dumps(x, default=str))


def assemble_context(db: Session, project_id: uuid.UUID, request_text: str, budget: int | None = None) -> dict:
    """Priority order: request > approved facts/decisions > approved requirements > open items >
    recent messages > retrieved evidence. Lower-priority items are dropped first when over budget."""
    s = get_settings()
    budget = budget or s.context_budget_chars
    ctx: dict = {"request": request_text, "approved_decisions": [], "approved_requirements": [],
                 "open_questions": [], "open_conflicts": [], "recent_messages": [], "evidence": [], "truncated": False}
    used = _size(request_text)

    def add(key: str, item: dict) -> bool:
        nonlocal used
        n = _size(item)
        if used + n > budget:
            ctx["truncated"] = True
            return False
        ctx[key].append(item)
        used += n
        return True

    for d in db.scalars(select(Decision).where(Decision.project_id == project_id, Decision.status == "active",
                                               Decision.approval_state == "approved").order_by(Decision.created_at)):
        add("approved_decisions", {"ref": d.display_id, "category": d.category, "statement": d.statement})
    for r in db.scalars(select(Requirement).where(Requirement.project_id == project_id,
                                                  Requirement.status == "approved").order_by(Requirement.display_id)):
        add("approved_requirements", {"ref": r.display_id, "title": r.title, "type": r.type, "actors": r.actors})
    for q in db.scalars(select(ClarificationQuestion).where(ClarificationQuestion.project_id == project_id,
                                                            ClarificationQuestion.status == "open")):
        add("open_questions", {"question": q.question, "critical": q.critical})
    for c in db.scalars(select(Conflict).where(Conflict.project_id == project_id, Conflict.status == "open")):
        add("open_conflicts", {"kind": c.kind, "summary": c.summary})
    thread = db.scalar(select(ConversationThread).where(ConversationThread.project_id == project_id))
    if thread:
        msgs = db.scalars(select(Message).where(Message.thread_id == thread.id, Message.project_id == project_id)
                          .order_by(Message.created_at.desc()).limit(s.recent_message_limit)).all()
        for m in reversed(msgs):
            add("recent_messages", {"role": m.role, "content": m.content[:500]})
    for p in search(db, project_id, request_text, k=5):
        add("evidence", {"chunk_id": str(p.chunk_id), "source": p.source_title, "location": p.location,
                         "text": p.text[:600], "matched_by": p.matched_by})
    ctx["used_chars"] = used
    return ctx
