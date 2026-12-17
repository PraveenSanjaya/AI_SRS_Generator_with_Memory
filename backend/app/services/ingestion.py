"""Source processing pipeline (idempotent): extract -> chunk -> embed -> extract requirements ->
detect conflicts -> generate questions -> refresh memory summary."""
import hashlib
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.runner import get_embedder, run_task
from app.ai.text import looks_like_injection, normalize_ws
from app.config import get_settings
from app.documents.extract import ExtractionError, build_text_and_chunks, extension, extract_segments
from app.errors import BadRequest
from app.memory.context import assemble_context
from app.models import (
    BackgroundJob,
    Requirement,
    RequirementEvidence,
    Source,
    SourceChunk,
    SourceVersion,
)
from app.services import clarifications as clarsvc
from app.services import conflicts as conflictsvc
from app.services import memory as memsvc
from app.services import requirements as reqsvc
from app.services.audit import audit
from app.services.jobs import FAILURE_HOOKS, register, set_progress
from app.storage.base import get_storage

log = logging.getLogger("srs.ingest")


def store_source(db: Session, project_id: uuid.UUID, user_id: uuid.UUID, title: str, filename: str,
                 data: bytes, content_type: str, kind: str, source: Source | None = None) -> tuple[Source, SourceVersion]:
    s = get_settings()
    if len(data) > s.max_upload_bytes:
        raise BadRequest(f"File exceeds the {s.max_upload_bytes // (1024 * 1024)} MB limit", "file_too_large")
    if not data.strip():
        raise BadRequest("The file is empty", "empty_file")
    ext = extension(filename)
    if source is None:
        source = Source(project_id=project_id, title=title[:300], kind=kind, created_by=user_id, current_version=0)
        db.add(source)
        db.flush()
    source.current_version += 1
    source.status, source.status_message = "pending", ""
    key = f"{project_id}/sources/{source.id}/{source.current_version}-{uuid.uuid4().hex}{ext}"
    get_storage().put(key, data)
    ver = SourceVersion(project_id=project_id, source_id=source.id, version=source.current_version, filename=filename,
                        content_type=content_type, storage_key=key, size_bytes=len(data),
                        sha256=hashlib.sha256(data).hexdigest())
    db.add(ver)
    db.flush()
    audit(db, "source.added", project_id, user_id, "source", source.id, kind=kind, size=len(data))
    return source, ver


def latest_version(db: Session, source: Source) -> SourceVersion:
    v = db.scalar(select(SourceVersion).where(SourceVersion.source_id == source.id,
                                              SourceVersion.version == source.current_version))
    assert v is not None
    return v


def _norm_title(t: str) -> str:
    return normalize_ws(t)


def validate_evidence(evidence: list, allowed: dict[str, str]) -> list[dict]:
    """Keep only evidence whose chunk belongs to the supplied project chunks and whose quote is verbatim."""
    ok = []
    for e in evidence:
        text = allowed.get(e.chunk_id)
        if text is not None and normalize_ws(e.quote) in normalize_ws(text):
            ok.append({"chunk_id": uuid.UUID(e.chunk_id), "quote": e.quote.strip()})
    return ok


def process_source(db: Session, job: BackgroundJob) -> dict:
    source = db.get(Source, job.target_id)
    if source is None or source.project_id != job.project_id:
        raise BadRequest("Source not found for this job")
    pid = source.project_id
    ver = latest_version(db, source)
    source.status, source.status_message = "processing", ""
    set_progress(db, job, 5)

    # 1. extraction (skipped when already extracted: retries are safe)
    if ver.extracted_text is None:
        try:
            segments = extract_segments(get_storage().get(ver.storage_key), extension(ver.filename))
        except ExtractionError as e:
            source.status, source.status_message = "failed", str(e)
            raise BadRequest(str(e), "extraction_failed") from e
        text, specs = build_text_and_chunks(segments)
        if not text.strip():
            ver.extracted_text = ""
            source.status = "no_text"
            source.status_message = ("No extractable text was found. If this PDF is a scan, it needs OCR, which this "
                                     "application does not perform. Upload a text-based file or paste the text instead.")
            return {"status": "no_text", "requirements_created": 0}
        ver.extracted_text = text
        existing = db.scalar(select(SourceChunk.id).where(SourceChunk.source_version_id == ver.id).limit(1))
        if not existing:
            for i, c in enumerate(specs):
                db.add(SourceChunk(project_id=pid, source_id=source.id, source_version_id=ver.id, ordinal=i,
                                   text=c.text, char_start=c.start, char_end=c.end, location=c.location))
        db.commit()
    if ver.extracted_text == "":
        source.status = "no_text"
        return {"status": "no_text", "requirements_created": 0}
    set_progress(db, job, 25)

    # 2. embeddings (only chunks lacking one for the current model)
    emb = get_embedder()
    chunks = list(db.scalars(select(SourceChunk).where(SourceChunk.source_version_id == ver.id).order_by(SourceChunk.ordinal)))
    todo = [c for c in chunks if c.embedding_model != emb.model or c.embedding_dim != emb.dim or not c.embedding]
    for i in range(0, len(todo), 32):
        batch = todo[i:i + 32]
        for c, v in zip(batch, emb.embed([c.text for c in batch]), strict=True):
            c.embedding, c.embedding_model, c.embedding_dim = v, emb.model, emb.dim
    source.flags = ["contains_instruction_like_text"] if looks_like_injection(ver.extracted_text) else []
    set_progress(db, job, 45)

    # 3. candidate extraction in context-budget sized batches
    existing_reqs = list(db.scalars(select(Requirement).where(Requirement.project_id == pid)))
    known_titles = {_norm_title(r.title) for r in existing_reqs}
    known_ev = {(e.chunk_id, normalize_ws(e.quote)) for e in db.scalars(
        select(RequirementEvidence).where(RequirementEvidence.project_id == pid))}
    budget = get_settings().context_budget_chars // 2
    batches: list[list[SourceChunk]] = [[]]
    for c in chunks:
        if batches[-1] and sum(len(x.text) for x in batches[-1]) + len(c.text) > budget:
            batches.append([])
        batches[-1].append(c)
    created: list[Requirement] = []
    rejected_unsupported = 0
    for batch in batches:
        allowed = {str(c.id): c.text for c in batch}
        payload = {
            "chunks": [{"chunk_id": str(c.id), "text": c.text, "location": c.location} for c in batch],
            "project_requirement_text": [f"{r.title} {r.description}" for r in existing_reqs + created],
            "context": assemble_context(db, pid, " ".join(c.text for c in batch)[:400]),
        }
        out = run_task(db, pid, "extract_requirements", payload)
        for item in out.requirements:
            ev = validate_evidence(item.evidence, allowed)
            if item.origin == "source_statement" and not ev:
                rejected_unsupported += 1  # unsupported claims never enter the project
                continue
            if _norm_title(item.title) in known_titles or any((e["chunk_id"], normalize_ws(e["quote"])) in known_ev for e in ev):
                continue
            data = item.model_dump(exclude={"evidence"})
            r = reqsvc.create_requirement(db, pid, data, job.created_by, ev, f"Extracted from '{source.title}'")
            known_titles.add(_norm_title(r.title))
            known_ev.update((e["chunk_id"], normalize_ws(e["quote"])) for e in ev)
            created.append(r)
    db.commit()
    set_progress(db, job, 70)

    # 4. conflicts, questions, memory
    new_conflicts = conflictsvc.detect_for_requirements(db, pid, [r.id for r in created]) if created else []
    set_progress(db, job, 80)
    new_questions = clarsvc.generate_questions(db, pid, source.id)
    memsvc.refresh_summary(db, pid)
    source.status = "processed"
    source.status_message = ""
    audit(db, "source.processed", pid, job.created_by, "source", source.id, requirements=len(created))
    return {"status": "processed", "requirements_created": len(created), "conflicts_created": len(new_conflicts),
            "questions_created": len(new_questions), "unsupported_claims_discarded": rejected_unsupported}


def _on_failure(db: Session, job: BackgroundJob, msg: str) -> None:
    src = db.get(Source, job.target_id) if job.target_id else None
    if src:
        src.status, src.status_message = "failed", msg


register("process_source")(process_source)
FAILURE_HOOKS["process_source"] = _on_failure


def reembed(db: Session, job: BackgroundJob) -> dict:
    """Explicit re-embedding after an embedding-model change; never mixes models."""
    emb = get_embedder()
    chunks = list(db.scalars(select(SourceChunk).where(SourceChunk.project_id == job.project_id)))
    stale = [c for c in chunks if c.embedding_model != emb.model or c.embedding_dim != emb.dim or not c.embedding]
    for i in range(0, len(stale), 32):
        batch = stale[i:i + 32]
        for c, v in zip(batch, emb.embed([c.text for c in batch]), strict=True):
            c.embedding, c.embedding_model, c.embedding_dim = v, emb.model, emb.dim
        set_progress(db, job, int(100 * (i + len(batch)) / max(len(stale), 1)))
    return {"re_embedded": len(stale), "model": emb.model, "dim": emb.dim}


register("reembed")(reembed)
