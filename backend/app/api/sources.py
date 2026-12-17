import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.config import get_settings
from app.db import get_db
from app.deps import Access, editor, viewer
from app.documents.extract import SUPPORTED, extension, safe_filename
from app.errors import BadRequest, NotFound
from app.models import Source, SourceChunk, SourceVersion
from app.services import ingestion
from app.services import jobs as jobsvc
from app.services.audit import audit

router = APIRouter(prefix="/api/projects/{project_id}/sources", tags=["sources"])


class PasteIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1)


def _queue(db: Session, bg: BackgroundTasks, a: Access, src: Source) -> dict:
    job, created = jobsvc.enqueue(db, a.pid, "process_source", src.id, a.user.id,
                                  idempotency_key=f"process_source:{src.id}:{src.current_version}")
    db.commit()
    if created:
        jobsvc.dispatch(job.id, bg)
    return {"source": ser.source(src), "job": ser.job(job)}


@router.post("", status_code=202)
async def upload(bg: BackgroundTasks, file: UploadFile = File(...), title: str = Form(""),
                 a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    name = safe_filename(file.filename or "upload")
    ext = extension(name)
    if ext not in SUPPORTED:
        raise BadRequest(f"Unsupported file type '{ext or 'none'}'. Allowed: {', '.join(sorted(SUPPORTED))}", "unsupported_type")
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)  # bounded read: never buffer more than limit+1 bytes
    src, _ = ingestion.store_source(db, a.pid, a.user.id, title.strip() or name, name, data, SUPPORTED[ext], "upload")
    return _queue(db, bg, a, src)


@router.post("/paste", status_code=202)
def paste(body: PasteIn, bg: BackgroundTasks, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    src, _ = ingestion.store_source(db, a.pid, a.user.id, body.title.strip(), "pasted.txt", body.text.encode(), "text/plain", "paste")
    return _queue(db, bg, a, src)


@router.get("")
def list_sources(a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(Source).where(Source.project_id == a.pid).order_by(Source.created_at.desc())).all()
    items = []
    for s in rows:
        v = ingestion.latest_version(db, s)
        items.append(ser.source(s, v.size_bytes, v.filename))
    return {"items": items, "total": len(items)}


def _get(db: Session, a: Access, source_id: uuid.UUID) -> Source:
    s = db.get(Source, source_id)
    if not s or s.project_id != a.pid:
        raise NotFound("Source")
    return s


@router.get("/{source_id}")
def preview(source_id: uuid.UUID, a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    s = _get(db, a, source_id)
    v = ingestion.latest_version(db, s)
    chunks = db.scalars(select(SourceChunk).where(SourceChunk.source_version_id == v.id).order_by(SourceChunk.ordinal)).all()
    return {**ser.source(s, v.size_bytes, v.filename), "extracted_text": (v.extracted_text or "")[:200_000],
            "chunks": [{"id": str(c.id), "ordinal": c.ordinal, "location": c.location, "text": c.text,
                        "char_start": c.char_start, "char_end": c.char_end} for c in chunks]}


@router.post("/{source_id}/process", status_code=202)
def reprocess(source_id: uuid.UUID, bg: BackgroundTasks, a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    """Safe retry: the pipeline skips finished stages and never duplicates requirements."""
    s = _get(db, a, source_id)
    audit(db, "source.reprocess", a.pid, a.user.id, "source", s.id)
    s.status = "pending"
    return _queue(db, bg, a, s)


@router.post("/{source_id}/versions", status_code=202)
async def new_version(source_id: uuid.UUID, bg: BackgroundTasks, file: UploadFile = File(...),
                      a: Access = Depends(editor), db: Session = Depends(get_db)) -> dict:
    s = _get(db, a, source_id)
    name = safe_filename(file.filename or "upload")
    ext = extension(name)
    if ext not in SUPPORTED:
        raise BadRequest("Unsupported file type", "unsupported_type")
    data = await file.read(get_settings().max_upload_bytes + 1)
    ingestion.store_source(db, a.pid, a.user.id, s.title, name, data, SUPPORTED[ext], s.kind, source=s)
    return _queue(db, bg, a, s)


@router.get("/{source_id}/versions")
def versions(source_id: uuid.UUID, a: Access = Depends(viewer), db: Session = Depends(get_db)) -> dict:
    _get(db, a, source_id)
    rows = db.scalars(select(SourceVersion).where(SourceVersion.source_id == source_id).order_by(SourceVersion.version))
    return {"items": [{"version": v.version, "filename": v.filename, "size_bytes": v.size_bytes, "sha256": v.sha256,
                       "created_at": ser.iso(v.created_at)} for v in rows]}
