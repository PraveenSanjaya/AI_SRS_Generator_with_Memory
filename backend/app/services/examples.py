"""Create interactive fictional example projects for any authenticated user."""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import demo_data as demo
from app.errors import NotFound
from app.models import ClarificationQuestion, Project, ProjectMembership, Requirement
from app.services import clarifications as clarsvc
from app.services import ingestion, srs
from app.services import requirements as reqsvc
from app.services.audit import audit
from app.services.jobs import enqueue, execute_job


def list_examples() -> list[dict]:
    return [
        {
            "slug": ex["slug"],
            "name": ex["name"],
            "short_title": ex["short_title"],
            "category": ex["category"],
            "description": ex["description"],
            "goals": ex["goals"],
            "highlights": ex["highlights"],
        }
        for ex in demo.EXAMPLE_CATALOG
    ]


def _get_spec(slug: str) -> dict:
    for ex in demo.EXAMPLE_CATALOG:
        if ex["slug"] == slug:
            return ex
    raise NotFound(f"Unknown example '{slug}'")


def create_or_get_example(db: Session, user_id: uuid.UUID, slug: str) -> Project:
    spec = _get_spec(slug)
    existing = db.scalar(
        select(Project)
        .join(ProjectMembership, ProjectMembership.project_id == Project.id)
        .where(
            ProjectMembership.user_id == user_id,
            Project.name == spec["name"],
            Project.archived.is_(False),
        )
    )
    if existing:
        return existing

    p = Project(
        name=spec["name"],
        description=spec["description"],
        goals=spec["goals"],
        is_demo=True,
        created_by=user_id,
    )
    db.add(p)
    db.flush()
    db.add(ProjectMembership(project_id=p.id, user_id=user_id, role="owner"))
    audit(db, "project.created", p.id, user_id, "project", p.id, example=slug)
    pid = p.id

    def run_source(title: str, text: str) -> None:
        src, _ = ingestion.store_source(db, pid, user_id, title, "notes.txt", text.encode(), "text/plain", "paste")
        job, _ = enqueue(db, pid, "process_source", src.id, user_id, f"example:{slug}:{src.id}")
        db.commit()
        execute_job(job.id)
        db.expire_all()

    for title, text in spec["sources"]:
        run_source(title, text)

    q = db.scalar(
        select(ClarificationQuestion).where(
            ClarificationQuestion.project_id == pid,
            ClarificationQuestion.dedupe_key.like(f"{spec['clarification_prefix']}%"),
        )
    )
    if q:
        clarsvc.answer_question(db, q, spec["clarification_answer"], user_id)

    approve_ids = set(spec["approve_ids"])
    for r in db.scalars(select(Requirement).where(Requirement.project_id == pid)):
        if r.display_id in approve_ids and r.origin == "source_statement":
            reqsvc.approve(db, r, user_id)
    db.commit()

    for title, text in spec["followup_sources"]:
        run_source(title, text)

    if spec.get("generate_srs"):
        srs.generate(db, pid, user_id)
        db.commit()

    proj = db.get(Project, pid)
    assert proj is not None
    return proj
