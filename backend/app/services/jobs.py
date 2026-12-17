"""Background jobs: persisted state, idempotent enqueue, dispatch (inline or Celery), safe retry."""
import logging
import uuid
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIError
from app.config import get_settings
from app.db import session_scope
from app.models import BackgroundJob, utcnow

log = logging.getLogger("srs.jobs")
Handler = Callable[[Session, BackgroundJob], dict]
HANDLERS: dict[str, Handler] = {}


def register(kind: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn
    return deco


def enqueue(db: Session, project_id: uuid.UUID, kind: str, target_id: uuid.UUID | None, user_id: uuid.UUID | None,
            idempotency_key: str = "", params: dict | None = None) -> tuple[BackgroundJob, bool]:
    """Return (job, created). An identical queued/running job is reused instead of duplicated."""
    if idempotency_key:
        existing = db.scalar(select(BackgroundJob).where(
            BackgroundJob.project_id == project_id, BackgroundJob.idempotency_key == idempotency_key,
            BackgroundJob.status.in_(("queued", "running"))))
        if existing:
            return existing, False
    job = BackgroundJob(project_id=project_id, kind=kind, target_id=target_id, created_by=user_id,
                        idempotency_key=idempotency_key, params=params or {})
    db.add(job)
    db.flush()
    return job, True


def dispatch(job_id: uuid.UUID, background_tasks=None) -> None:  # noqa: ANN001
    """Called after the request transaction committed."""
    if get_settings().job_execution == "celery":
        from app.tasks.worker import run_job_task

        run_job_task.delay(str(job_id))
    elif background_tasks is not None:
        background_tasks.add_task(execute_job, job_id)
    else:
        execute_job(job_id)


def set_progress(db: Session, job: BackgroundJob, pct: int) -> None:
    job.progress = pct
    db.commit()


def execute_job(job_id: uuid.UUID | str) -> None:
    """Idempotent: a succeeded job is never re-run; failures are recorded, not raised."""
    job_id = uuid.UUID(str(job_id))
    with session_scope() as db:
        job = db.get(BackgroundJob, job_id)
        if job is None or job.status in ("succeeded", "running"):
            return
        job.status, job.started_at, job.attempts, job.error = "running", utcnow(), job.attempts + 1, ""
    with session_scope() as db:
        job = db.get(BackgroundJob, job_id)
        assert job is not None
        try:
            result = HANDLERS[job.kind](db, job)
            job.status, job.progress, job.result, job.finished_at = "succeeded", 100, result, utcnow()
        except Exception as e:  # noqa: BLE001
            db.rollback()
            job = db.get(BackgroundJob, job_id)
            assert job is not None
            msg = str(e) if isinstance(e, AIError) else f"Processing failed ({type(e).__name__}). Retry, or contact support."
            log.error("job_failed id=%s kind=%s type=%s", job_id, job.kind, type(e).__name__, exc_info=not isinstance(e, AIError))
            job.status, job.error, job.finished_at = "failed", msg, utcnow()
            on_failure = FAILURE_HOOKS.get(job.kind)
            if on_failure:
                on_failure(db, job, msg)


FAILURE_HOOKS: dict[str, Callable[[Session, BackgroundJob, str], None]] = {}


def retry(db: Session, job: BackgroundJob) -> BackgroundJob:
    job.status, job.error, job.progress, job.finished_at = "queued", "", 0, None
    db.flush()
    return job
