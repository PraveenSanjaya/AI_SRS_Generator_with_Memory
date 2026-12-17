import uuid

from sqlalchemy.orm import Session

from app.models import AuditEvent


def audit(db: Session, action: str, project_id: uuid.UUID | None, actor_id: uuid.UUID | None,
          target_type: str = "", target_id: object = "", **detail: object) -> None:
    db.add(AuditEvent(project_id=project_id, actor_id=actor_id, action=action,
                      target_type=target_type, target_id=str(target_id), detail=detail))
