"""Background job handler for SRS generation."""
from sqlalchemy.orm import Session

from app.models import BackgroundJob
from app.services import srs as srssvc
from app.services.jobs import register


@register("generate_srs")
def generate_srs(db: Session, job: BackgroundJob) -> dict:
    import uuid

    doc_id = uuid.UUID(job.params["srs_document_id"]) if job.params.get("srs_document_id") else None
    v = srssvc.generate(db, job.project_id, job.created_by, doc_id, job.params.get("title"))
    return {"srs_document_id": str(v.srs_document_id), "version_id": str(v.id), "version": v.version}
