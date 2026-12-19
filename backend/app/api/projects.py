import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.agents import run_project_diagnostics
from app.api import serializers as ser
from app.db import get_db
from app.deps import Access, current_user, editor, owner, viewer
from app.errors import BadRequest, Conflict, NotFound
from app.models import (
    AuditEvent,
    BackgroundJob,
    ClarificationQuestion,
    Project,
    ProjectMembership,
    Requirement,
    Source,
    SrsVersion,
    User,
)
from app.models import Conflict as ConflictRow
from app.services import examples as exsvc
from app.services import jobs as jobsvc
from app.services.audit import audit
from app.storage.base import get_storage

router = APIRouter(prefix="/api", tags=["projects"])


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    goals: str = Field(default="", max_length=5000)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    goals: str | None = Field(default=None, max_length=5000)
    archived: bool | None = None


class MemberIn(BaseModel):
    email: str
    role: str = Field(pattern="^(owner|editor|viewer)$")


def project_stats(db: Session, p: Project) -> dict:
    def count(model, *conds):  # noqa: ANN001, ANN202
        return db.scalar(select(func.count()).select_from(model).where(model.project_id == p.id, *conds)) or 0

    by_status = dict(db.execute(select(Requirement.status, func.count()).where(Requirement.project_id == p.id)
                                .group_by(Requirement.status)).all())
    latest = db.scalar(select(SrsVersion).where(SrsVersion.project_id == p.id).order_by(SrsVersion.created_at.desc()).limit(1))
    last = db.scalar(select(AuditEvent).where(AuditEvent.project_id == p.id).order_by(AuditEvent.created_at.desc()).limit(1))
    return {
        "id": str(p.id), "name": p.name, "description": p.description, "goals": p.goals, "archived": p.archived,
        "is_demo": p.is_demo, "created_at": ser.iso(p.created_at), "updated_at": ser.iso(p.updated_at),
        "source_count": count(Source), "requirements": by_status,
        "requirement_total": sum(by_status.values()),
        "open_questions": count(ClarificationQuestion, ClarificationQuestion.status == "open"),
        "open_conflicts": count(ConflictRow, ConflictRow.status == "open"),
        "processing_sources": count(Source, Source.status.in_(("pending", "processing"))),
        "failed_sources": count(Source, Source.status == "failed"),
        "latest_srs": {"version": latest.version, "status": latest.status} if latest else None,
        "last_activity": {"action": last.action, "at": ser.iso(last.created_at)} if last else None,
    }


@router.post("/projects", status_code=201)
def create_project(body: ProjectIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = Project(name=body.name.strip(), description=body.description, goals=body.goals, created_by=user.id)
    db.add(p)
    db.flush()
    db.add(ProjectMembership(project_id=p.id, user_id=user.id, role="owner"))
    audit(db, "project.created", p.id, user.id, "project", p.id)
    db.commit()
    return project_stats(db, p)


@router.get("/projects")
def list_projects(q: str = "", archived: bool = False, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                  user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    stmt = select(Project).join(ProjectMembership, ProjectMembership.project_id == Project.id).where(
        ProjectMembership.user_id == user.id, Project.archived == archived)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(Project.name).like(like), func.lower(Project.description).like(like)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Project.updated_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [project_stats(db, p) for p in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/projects/examples")
def list_example_projects(user: User = Depends(current_user)) -> dict:
    _ = user
    return {"items": exsvc.list_examples()}


@router.post("/projects/examples/{slug}", status_code=201)
def create_example_project(slug: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = exsvc.create_or_get_example(db, user.id, slug)
    return {**project_stats(db, p), "role": "owner"}


@router.get("/projects/{project_id}")
def get_project(a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    return {**project_stats(db, a.project), "role": a.role}


@router.get("/projects/{project_id}/analysis")
def project_analysis(a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    return run_project_diagnostics(db, a.pid)


@router.patch("/projects/{project_id}")
def patch_project(body: ProjectPatch, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    data = body.model_dump(exclude_none=True)
    if "archived" in data and a.role != "owner":
        raise Conflict("Only owners can archive projects", "forbidden")
    for k, v in data.items():
        setattr(a.project, k, v)
    audit(db, "project.updated", a.pid, a.user.id, "project", a.pid, fields=sorted(data))
    db.commit()
    return {**project_stats(db, a.project), "role": a.role}


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(a: Access = Depends(owner), db: Session = Depends(get_db)) -> None:
    """Retention policy: deletion is immediate and permanent for DB rows (cascade), stored files and exports.
    Audit events are kept (project_id only, no content) as the record that deletion happened."""
    pid = a.pid
    get_storage().delete_prefix(str(pid))
    audit(db, "project.deleted", pid, a.user.id, "project", pid, name_len=len(a.project.name))
    db.delete(a.project)
    db.commit()


@router.get("/projects/{project_id}/members")
def members(a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(ProjectMembership).where(ProjectMembership.project_id == a.pid)).all()
    return {"items": [{"user_id": str(m.user_id), "email": m.user.email, "name": m.user.name, "role": m.role} for m in rows]}


@router.put("/projects/{project_id}/members")
def set_member(body: MemberIn, a: Access = Depends(owner), db: Session = Depends(get_db)) -> dict:
    u = db.scalar(select(User).where(User.email == body.email.lower()))
    if not u:
        raise BadRequest("That person has not signed in yet; ask them to sign in once, then add them", "unknown_user")
    m = db.scalar(select(ProjectMembership).where(ProjectMembership.project_id == a.pid, ProjectMembership.user_id == u.id))
    if m and m.role == "owner" and body.role != "owner":
        owners = db.scalar(select(func.count()).select_from(ProjectMembership).where(
            ProjectMembership.project_id == a.pid, ProjectMembership.role == "owner")) or 0
        if owners <= 1:
            raise Conflict("A project must keep at least one owner", "last_owner")
    if m:
        m.role = body.role
    else:
        db.add(ProjectMembership(project_id=a.pid, user_id=u.id, role=body.role))
    audit(db, "membership.set", a.pid, a.user.id, "user", u.id, role=body.role)
    db.commit()
    return {"user_id": str(u.id), "email": u.email, "role": body.role}


@router.delete("/projects/{project_id}/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, a: Access = Depends(owner), db: Session = Depends(get_db)) -> None:
    m = db.scalar(select(ProjectMembership).where(ProjectMembership.project_id == a.pid, ProjectMembership.user_id == user_id))
    if not m:
        raise NotFound("Member")
    if m.role == "owner":
        owners = db.scalar(select(func.count()).select_from(ProjectMembership).where(
            ProjectMembership.project_id == a.pid, ProjectMembership.role == "owner")) or 0
        if owners <= 1:
            raise Conflict("A project must keep at least one owner", "last_owner")
    db.delete(m)
    audit(db, "membership.removed", a.pid, a.user.id, "user", user_id)
    db.commit()


@router.get("/projects/{project_id}/activity")
def activity(limit: int = Query(20, ge=1, le=100), a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(AuditEvent).where(AuditEvent.project_id == a.pid).order_by(AuditEvent.created_at.desc()).limit(limit))
    return {"items": [{"action": e.action, "target_type": e.target_type, "at": ser.iso(e.created_at)} for e in rows]}


# --- jobs -----------------------------------------------------------------------------------
@router.get("/projects/{project_id}/jobs")
def list_jobs(limit: int = Query(20, ge=1, le=100), a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(BackgroundJob).where(BackgroundJob.project_id == a.pid)
                      .order_by(BackgroundJob.queued_at.desc()).limit(limit))
    return {"items": [ser.job(j) for j in rows]}


@router.get("/projects/{project_id}/jobs/{job_id}")
def get_job(job_id: uuid.UUID, a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    j = db.get(BackgroundJob, job_id)
    if not j or j.project_id != a.pid:
        raise NotFound("Job")
    return ser.job(j)


@router.post("/projects/{project_id}/jobs/{job_id}/retry", status_code=202)
def retry_job(job_id: uuid.UUID, bg: BackgroundTasks, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    j = db.get(BackgroundJob, job_id)
    if not j or j.project_id != a.pid:
        raise NotFound("Job")
    if j.status != "failed":
        raise Conflict("Only failed jobs can be retried", "invalid_state")
    jobsvc.retry(db, j)
    audit(db, "job.retried", a.pid, a.user.id, "job", j.id)
    db.commit()
    jobsvc.dispatch(j.id, bg)
    return ser.job(j)


@router.post("/projects/{project_id}/reembed", status_code=202)
def reembed(bg: BackgroundTasks, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    j, created = jobsvc.enqueue(db, a.pid, "reembed", None, a.user.id, idempotency_key=f"reembed:{a.pid}")
    db.commit()
    if created:
        jobsvc.dispatch(j.id, bg)
    return ser.job(j)
