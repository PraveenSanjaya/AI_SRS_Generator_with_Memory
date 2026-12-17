"""Stable, unique per-project identifiers (FR-001, NFR-001, DEC-001...)."""
import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import IdCounter

PREFIX = {"functional": "FR", "non_functional": "NFR", "interface": "IR", "data": "DR", "constraint": "CON"}


def next_display_id(db: Session, project_id: uuid.UUID, prefix: str) -> str:
    """Allocate atomically inside the caller's transaction.

    The counter row is incremented with a single UPDATE (row lock on PostgreSQL), and the
    UNIQUE(project_id, display_id) constraints are the final guard.
    """
    row = db.get(IdCounter, (project_id, prefix))
    if row is None:
        db.add(IdCounter(project_id=project_id, prefix=prefix, next_value=1))
        db.flush()
    db.execute(
        update(IdCounter).where(IdCounter.project_id == project_id, IdCounter.prefix == prefix)
        .values(next_value=IdCounter.next_value + 1)
    )
    value = db.scalar(
        select(IdCounter.next_value).where(IdCounter.project_id == project_id, IdCounter.prefix == prefix)
        .execution_options(populate_existing=True)
    )
    assert value is not None
    return f"{prefix}-{value - 1:03d}"
