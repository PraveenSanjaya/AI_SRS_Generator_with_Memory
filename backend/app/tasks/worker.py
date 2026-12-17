"""Celery worker. Tasks only carry a job id; all state lives in the database (idempotent re-delivery)."""
from celery import Celery

from app.config import get_settings
from app.logging_setup import configure_logging
from app.services import ingestion, srs_jobs  # noqa: F401 - registers handlers
from app.services.jobs import execute_job

configure_logging()
celery_app = Celery("srs", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery_app.conf.update(task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1,
                       task_time_limit=600)


@celery_app.task(name="srs.run_job", bind=True, max_retries=3, default_retry_delay=15)
def run_job_task(self, job_id: str) -> None:  # noqa: ANN001
    execute_job(job_id)  # failures are recorded on the job row; re-delivery of a finished job is a no-op
