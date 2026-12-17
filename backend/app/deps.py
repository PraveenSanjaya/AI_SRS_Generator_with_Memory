"""FastAPI dependencies: current user and project authorization."""
import uuid

import jwt
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError, NotFound
from app.models import Project, ProjectMembership, User
from app.security import decode_session_token

ROLE_RANK = {"viewer": 1, "editor": 2, "owner": 3}


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise AppError(401, "unauthorized", "Authentication required")
    try:
        uid = decode_session_token(header[7:])
    except jwt.ExpiredSignatureError:
        raise AppError(401, "session_expired", "Your session has expired. Please sign in again.") from None
    except (jwt.InvalidTokenError, ValueError):
        raise AppError(401, "unauthorized", "Invalid credentials") from None
    user = db.get(User, uid)
    if not user:
        raise AppError(401, "unauthorized", "Unknown user")
    return user


class ProjectAccess:
    """Loads a project only if the caller is a member with at least `min_role`."""

    def __init__(self, min_role: str = "viewer"):
        self.min_role = min_role

    def __call__(
        self, project_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)
    ) -> "Access":
        m = db.scalar(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id, ProjectMembership.user_id == user.id
            )
        )
        project = db.get(Project, project_id) if m else None
        if not m or not project:
            raise NotFound("Project")  # same response for missing and forbidden: no existence leak
        if ROLE_RANK[m.role] < ROLE_RANK[self.min_role]:
            raise AppError(403, "forbidden", f"This action requires the {self.min_role} role")
        return Access(user=user, project=project, role=m.role)


class Access:
    def __init__(self, user: User, project: Project, role: str):
        self.user, self.project, self.role = user, project, role

    @property
    def pid(self) -> uuid.UUID:
        return self.project.id


viewer = ProjectAccess("viewer")
editor = ProjectAccess("editor")
owner = ProjectAccess("owner")
