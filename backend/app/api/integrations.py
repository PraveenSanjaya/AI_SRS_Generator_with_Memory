import uuid

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIError
from app.config import get_settings
from app.db import get_db
from app.deps import Access, editor, viewer
from app.errors import AppError
from app.integrations.github import get_tracker
from app.models import ExternalIssueMapping, IntegrationConnection
from app.services import issues as issuesvc

router = APIRouter(prefix="/api/projects/{project_id}/integrations/github", tags=["integrations"])


class RepoIn(BaseModel):
    repository: str = Field(min_length=3, max_length=200, description="owner/name")


class PreviewIn(BaseModel):
    requirement_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    repository: str


class CreateIn(PreviewIn):
    confirm: bool = False


@router.get("/repos")
def list_repos(a: Access = Depends(viewer)) -> dict:
    _ = a
    if get_tracker().name == "mock":
        return {"mock": True, "items": ["acme/reservations", "acme/campus-clinic", "acme/swift-library"]}
    tok = get_settings().github_token
    if not tok:
        return {"mock": False, "items": []}
    r = httpx.get("https://api.github.com/user/repos?per_page=30&sort=updated",
                  headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}, timeout=10)
    if r.status_code != 200:
        return {"mock": False, "items": []}
    return {"mock": False, "items": [x["full_name"] for x in r.json() if "full_name" in x]}


@router.get("")
def get_config(a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    conn = db.scalar(select(IntegrationConnection).where(IntegrationConnection.project_id == a.pid,
                                                         IntegrationConnection.provider == "github"))
    return {"provider": get_tracker().name, "repository": conn.repository if conn else None,
            "validated": bool(conn and conn.validated), "mock": get_tracker().name == "mock"}


@router.put("")
def configure(body: RepoIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    conn = issuesvc.configure(db, a.pid, get_tracker(), body.repository.strip(), a.user.id)
    db.commit()
    return {"repository": conn.repository, "validated": conn.validated}


@router.post("/preview")
def preview(body: PreviewIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    try:
        items = issuesvc.preview(db, a.project, body.requirement_ids, body.repository)
    except AIError as e:
        raise AppError(503, "ai_unavailable", str(e)) from e
    db.commit()
    return {"items": items, "note": "Preview only. Nothing has been created."}


@router.post("/issues")
def create(body: CreateIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    try:
        out = issuesvc.create_issues(db, a.project, body.requirement_ids, body.repository, body.confirm, get_tracker(), a.user.id)
    except AIError as e:
        raise AppError(503, "ai_unavailable", str(e)) from e
    db.commit()
    return out


@router.get("/mappings")
def mappings(a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(ExternalIssueMapping).where(ExternalIssueMapping.project_id == a.pid))
    return {"items": [{"requirement_id": str(m.requirement_id), "repository": m.repository, "number": m.issue_number,
                       "url": m.issue_url} for m in rows]}
