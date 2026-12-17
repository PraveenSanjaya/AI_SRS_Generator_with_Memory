"""Create the fictional demo project end to end using the real services (mock AI).

Usage:  python -m app.seed [--email demo@example.com]
Leaves the project in an instructive state: approved requirements, a recorded 2-hour clarification,
an open contradiction (1 hour) awaiting review, and an open measurable-target question.
"""
import argparse

from sqlalchemy import select

from app import demo_data as demo
from app.db import session_scope
from app.models import ClarificationQuestion, Project, ProjectMembership, Requirement, User
from app.services import clarifications as clarsvc
from app.services import (
    ingestion,
    srs_jobs,  # noqa: F401
)
from app.services import requirements as reqsvc
from app.services.jobs import enqueue, execute_job


def _process(db, pid, uid, title, text):  # noqa: ANN001, ANN202
    src, _ = ingestion.store_source(db, pid, uid, title, "notes.txt", text.encode(), "text/plain", "paste")
    job, _ = enqueue(db, pid, "process_source", src.id, uid, f"seed:{src.id}")
    db.commit()
    execute_job(job.id)


def seed(email: str = "demo@example.com") -> str:
    with session_scope() as db:
        user = db.scalar(select(User).where(User.email == email))
        if not user:
            user = User(email=email, name="Demo User")
            db.add(user)
            db.flush()
        existing = db.scalar(select(Project).where(Project.name == demo.PROJECT_NAME, Project.created_by == user.id))
        if existing:
            return str(existing.id)
        p = Project(name=demo.PROJECT_NAME, description=demo.PROJECT_DESCRIPTION, goals=demo.PROJECT_GOALS,
                    is_demo=True, created_by=user.id)
        db.add(p)
        db.flush()
        db.add(ProjectMembership(project_id=p.id, user_id=user.id, role="owner"))
        pid, uid = p.id, user.id
    with session_scope() as db:
        _process(db, pid, uid, "Kickoff meeting notes (fictional)", demo.MEETING_NOTES)
    with session_scope() as db:
        q = db.scalar(select(ClarificationQuestion).where(ClarificationQuestion.project_id == pid,
                                                          ClarificationQuestion.dedupe_key.like("deadline:%")))
        if q:
            clarsvc.answer_question(db, q, demo.CLARIFICATION_ANSWER, uid)
        for r in db.scalars(select(Requirement).where(Requirement.project_id == pid)):
            if r.display_id in ("FR-001", "FR-002", "FR-003", "FR-004") and r.origin == "source_statement":
                reqsvc.approve(db, r, uid)
    with session_scope() as db:
        _process(db, pid, uid, "Follow-up email (fictional)", demo.FOLLOWUP_NOTE)
    return str(pid)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", default="demo@example.com")
    print("Demo project id:", seed(ap.parse_args().email))
