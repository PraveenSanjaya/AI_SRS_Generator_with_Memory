import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import QualityAssuranceAgent
from app.api import serializers as ser
from app.db import get_db
from app.deps import Access, editor, viewer
from app.errors import AppError, BadRequest, NotFound
from app.exports.renderers import render_docx, render_markdown, render_pdf
from app.models import Project, SrsDocument, SrsVersion
from app.services import jobs as jobsvc
from app.services import srs as srssvc
from app.services.audit import audit
from app.storage.base import get_storage

router = APIRouter(prefix="/api/projects/{project_id}/srs", tags=["srs"])


class GenerateIn(BaseModel):
    document_id: uuid.UUID | None = None
    title: str | None = Field(default=None, max_length=300)


class SaveIn(BaseModel):
    base_version: int
    sections: dict[str, str]
    change_note: str = Field(default="", max_length=500)


class ApproveIn(BaseModel):
    override_reason: str = Field(default="", max_length=2000)


def _doc(db: Session, a: Access, did: uuid.UUID) -> SrsDocument:
    d = db.get(SrsDocument, did)
    if not d or d.project_id != a.pid:
        raise NotFound("SRS document")
    return d


def _ver(db: Session, a: Access, vid: uuid.UUID) -> SrsVersion:
    v = db.get(SrsVersion, vid)
    if not v or v.project_id != a.pid:
        raise NotFound("SRS version")
    return v


@router.post("/generate", status_code=202)
def generate(body: GenerateIn, bg: BackgroundTasks, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    if body.document_id:
        _doc(db, a, body.document_id)
    job, created = jobsvc.enqueue(db, a.pid, "generate_srs", body.document_id, a.user.id,
                                  idempotency_key=f"generate_srs:{a.pid}:{body.document_id}",
                                  params={"srs_document_id": str(body.document_id) if body.document_id else None,
                                          "title": body.title})
    db.commit()
    if created:
        jobsvc.dispatch(job.id, bg)
    return ser.job(job)


@router.get("")
def list_documents(a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    docs = db.scalars(select(SrsDocument).where(SrsDocument.project_id == a.pid).order_by(SrsDocument.created_at.desc())).all()
    out = []
    for d in docs:
        vs = db.scalars(select(SrsVersion).where(SrsVersion.srs_document_id == d.id).order_by(SrsVersion.version.desc())).all()
        out.append({"id": str(d.id), "title": d.title, "versions": [ser.srs_version(v, full=False) for v in vs]})
    return {"items": out}


@router.get("/versions/{vid}")
def get_version(vid: uuid.UUID, a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    v = _ver(db, a, vid)
    return {**ser.srs_version(v), "blockers": srssvc.blockers(db, a.pid) if v.status != "approved" else []}


@router.post("/{did}/versions", status_code=201)
def save_version(did: uuid.UUID, body: SaveIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    v = srssvc.save_edit(db, _doc(db, a, did), body.base_version, body.sections, body.change_note, a.user.id)
    db.commit()
    return ser.srs_version(v)


@router.get("/{did}/compare")
def compare(did: uuid.UUID, from_version: int = Query(alias="from"), to_version: int = Query(alias="to"),
            a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    _doc(db, a, did)
    vs = {v.version: v for v in db.scalars(select(SrsVersion).where(SrsVersion.srs_document_id == did,
                                                                    SrsVersion.version.in_([from_version, to_version])))}
    if from_version not in vs or to_version not in vs:
        raise NotFound("SRS version")
    return {"from": from_version, "to": to_version, "sections": srssvc.compare(vs[from_version], vs[to_version])}


@router.post("/versions/{vid}/approve")
def approve(vid: uuid.UUID, body: ApproveIn, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    v = _ver(db, a, vid)
    if body.override_reason.strip() and a.role != "owner":
        raise AppError(403, "forbidden", "Only project owners can approve with an override")
    srssvc.approve(db, v, a.user.id, body.override_reason)
    db.commit()
    return ser.srs_version(v)


@router.post("/versions/{vid}/review")
def review_version(vid: uuid.UUID, a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    v = _ver(db, a, vid)
    res = QualityAssuranceAgent().run(db, a.pid, v)
    return {"agent": res.agent, **res.data}


@router.post("/versions/{vid}/sections/{section_key}/regenerate", status_code=201)
def regenerate_section(vid: uuid.UUID, section_key: str, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    v = _ver(db, a, vid)
    new_ver = srssvc.regenerate_section(db, v, section_key, a.user.id)
    db.commit()
    return ser.srs_version(new_ver)


@router.get("/versions/{vid}/export")
def export(vid: uuid.UUID, format: str = Query(pattern="^(docx|pdf|md)$"), a: Access = Depends(viewer),
           db: Session = Depends(get_db)) -> Response:
    v = _ver(db, a, vid)
    project = db.get(Project, a.pid)
    assert project
    args = (project.name, v.version, v.status, v.sections, v.snapshot)
    if format == "docx":
        data = render_docx(*args)
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif format == "md":
        data = render_markdown(*args)
        mime = "text/markdown; charset=utf-8"
    else:
        data = render_pdf(*args)
        mime = "application/pdf"
    get_storage().put(f"{a.pid}/exports/{v.id}.{format}", data)  # retained under the project prefix (deleted with it)
    audit(db, "srs.exported", a.pid, a.user.id, "srs_version", v.id, format=format, version=v.version)
    db.commit()
    safe = "".join(c if c.isalnum() else "_" for c in project.name)[:60] or "srs"
    return Response(data, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="SRS_{safe}_v{v.version}.{format}"'})


_ = BadRequest
