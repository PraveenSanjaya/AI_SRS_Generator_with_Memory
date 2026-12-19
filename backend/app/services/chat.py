"""Conversational AI service grounded in RAG retrieval and persistent project memory."""
import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.mock import _classify, _title
from app.ai.runner import is_mock_mode, run_task
from app.memory.context import assemble_context
from app.models import ConversationThread, Message
from app.services import memory as memsvc
from app.services import requirements as reqsvc
from app.services.audit import audit

ADD_REQ_RX = re.compile(r"^(?:add\s+requirement|requirement)\s*:\s*(.+)$", re.I | re.S)
ADD_DEC_RX = re.compile(r"^(?:add\s+decision|decision|decide)\s*:\s*(.+)$", re.I | re.S)


def _get_or_create_thread(db: Session, project_id: uuid.UUID) -> ConversationThread:
    thread = db.scalar(select(ConversationThread).where(ConversationThread.project_id == project_id))
    if not thread:
        thread = ConversationThread(project_id=project_id, title="Project conversation")
        db.add(thread)
        db.flush()
    return thread


def send_chat_message(db: Session, project_id: uuid.UUID, user_id: uuid.UUID, content: str) -> dict:
    text = content.strip()
    thread = _get_or_create_thread(db, project_id)
    user_msg = Message(project_id=project_id, thread_id=thread.id, role="user", content=text, user_id=user_id)
    db.add(user_msg)
    db.flush()

    created_requirements: list[dict] = []
    created_decisions: list[dict] = []

    if m := ADD_REQ_RX.match(text):
        stmt = m.group(1).strip()
        req = reqsvc.create_requirement(
            db,
            project_id,
            {
                "title": _title(stmt),
                "description": stmt if stmt.endswith((".", "!")) else stmt + ".",
                "type": _classify(stmt),
                "priority": "medium",
                "origin": "user_authored",
                "status": "draft",
            },
            user_id,
            note="Created via AI Assistant chat",
        )
        created_requirements.append({"id": str(req.id), "display_id": req.display_id, "title": req.title, "status": req.status})
    elif m := ADD_DEC_RX.match(text):
        stmt = m.group(1).strip()
        dec = memsvc.create_decision(
            db,
            project_id,
            "decision",
            _title(stmt),
            stmt,
            "user_authored",
            "proposed",
            user_id,
        )
        created_decisions.append({"id": str(dec.id), "display_id": dec.display_id, "statement": dec.statement, "approval_state": dec.approval_state})

    ctx = assemble_context(db, project_id, text)
    ai_res = run_task(db, project_id, "chat_turn", ctx).model_dump()

    reply = ai_res["reply"]
    if created_requirements:
        r = created_requirements[0]
        reply = f"Created draft requirement **{r['display_id']}**: {r['title']} (review & approve it under Requirements).\n\n{reply}"
    if created_decisions:
        d = created_decisions[0]
        reply = f"Recorded proposed decision **{d['display_id']}**: {d['statement']} (approve it under Memory & decisions).\n\n{reply}"

    bot_msg = Message(project_id=project_id, thread_id=thread.id, role="assistant", content=reply, user_id=None)
    db.add(bot_msg)
    audit(db, "chat.turn", project_id, user_id, "conversation_thread", thread.id,
          created_reqs=len(created_requirements), created_decs=len(created_decisions))
    db.flush()

    return {
        "user_message": {"role": "user", "content": user_msg.content, "at": user_msg.created_at.isoformat()},
        "assistant_message": {"role": "assistant", "content": bot_msg.content, "at": bot_msg.created_at.isoformat()},
        "citations": ai_res.get("citations", []),
        "suggested_followups": ai_res.get("suggested_followups", []),
        "created_requirements": created_requirements,
        "created_decisions": created_decisions,
        "context_used_chars": ctx["used_chars"],
        "truncated": ctx["truncated"],
        "mock_ai": is_mock_mode(),
    }
