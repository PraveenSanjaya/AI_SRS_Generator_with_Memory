import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="srs-test-")
os.environ.update({
    "APP_ENV": "test", "AUTH_MODE": "local", "JOB_EXECUTION": "inline", "AI_PROVIDER": "mock", "EMBEDDING_PROVIDER": "mock",
    "DATABASE_URL": f"sqlite:///{_tmp}/test.db", "STORAGE_LOCAL_DIR": f"{_tmp}/storage", "GITHUB_MODE": "mock",
    "JWT_SECRET": "test-secret-test-secret-test-secret-1234",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import models  # noqa: E402,F401
from app.ai.runner import set_providers  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, get_engine, reset_engine  # noqa: E402
from app.integrations.github import mock_tracker  # noqa: E402
from app.main import create_app  # noqa: E402
from app.storage.base import reset_storage  # noqa: E402

NOTES = """Priya: Customers need to be able to see which tables are free for a given date and time.
Priya: The system must prevent double bookings of the same table at the same time.
Tom: Customers can cancel a reservation but there should be a cancellation deadline, we have not decided it yet.
Priya: The booking search should be fast, people hate waiting.
Tom: Administrators must be able to add and remove reservations for walk-ins.
"""
FOLLOWUP = "Tom: Actually, make the cancellation deadline 1 hour before the reservation time.\n"


@pytest.fixture(autouse=True)
def fresh_db():
    reset_engine()
    reset_storage()
    set_providers(None, None)
    Base.metadata.create_all(get_engine())
    t = mock_tracker()
    t.issues.clear()
    t.fail_titles.clear()
    t.uncertain_titles.clear()
    t.rate_limit_after = None
    t.create_calls = 0
    yield
    Base.metadata.drop_all(get_engine())
    reset_engine()


@pytest.fixture
def client():
    return TestClient(create_app())


class Api:
    def __init__(self, client: TestClient):
        self.c = client

    def login(self, email: str) -> dict:
        r = self.c.post("/api/auth/dev-login", json={"email": email, "name": email.split("@")[0]})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def project(self, h: dict, name: str = "Proj") -> str:
        r = self.c.post("/api/projects", json={"name": name, "goals": "test goals"}, headers=h)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def paste(self, h: dict, pid: str, text: str, title: str = "Notes") -> dict:
        r = self.c.post(f"/api/projects/{pid}/sources/paste", json={"title": title, "text": text}, headers=h)
        assert r.status_code == 202, r.text
        return r.json()

    def job(self, h: dict, pid: str, job_id: str) -> dict:
        return self.c.get(f"/api/projects/{pid}/jobs/{job_id}", headers=h).json()

    def reqs(self, h: dict, pid: str, **params) -> list[dict]:
        return self.c.get(f"/api/projects/{pid}/requirements", params=params, headers=h).json()["items"]

    def by_text(self, h: dict, pid: str, needle: str) -> dict:
        return next(r for r in self.reqs(h, pid) if needle.lower() in (r["title"] + r["description"]).lower())

    def approve(self, h: dict, pid: str, rid: str) -> dict:
        r = self.c.post(f"/api/projects/{pid}/requirements/{rid}/approve", headers=h)
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def api(client):
    return Api(client)


@pytest.fixture
def owner(api):
    return api.login("owner@example.com")


@pytest.fixture
def settings():
    return get_settings()
