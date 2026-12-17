import datetime as dt
from pathlib import Path

import jwt
import pytest
from sqlalchemy import func, select

from app.config import Settings
from app.db import session_scope
from app.models import SourceChunk
from tests.conftest import NOTES


def test_unauthenticated_and_expired(client, settings):
    r = client.get("/api/projects")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"
    old = jwt.encode({"sub": "00000000-0000-0000-0000-000000000000", "iss": "srs-app",
                      "exp": dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)}, settings.jwt_secret, algorithm="HS256")
    r = client.get("/api/me", headers={"Authorization": f"Bearer {old}"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "session_expired"


def test_forged_token_rejected(client):
    bad = jwt.encode({"sub": "x", "iss": "srs-app"}, "wrong-secret-wrong-secret-wrong-secret", algorithm="HS256")
    assert client.get("/api/me", headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_production_guards():
    ok = {"jwt_secret": "x" * 40, "cors_origins": "https://a.example"}
    with pytest.raises(ValueError):
        Settings(app_env="production", auth_mode="local", **ok)
    with pytest.raises(ValueError):
        Settings(app_env="production", auth_mode="oidc", jwt_secret="dev-only-xxxx", cors_origins="https://a.example")
    with pytest.raises(ValueError):
        Settings(app_env="production", auth_mode="oidc", jwt_secret="x" * 40, cors_origins="*")
    assert Settings(app_env="production", auth_mode="oidc", **ok).is_production


def test_dev_login_rejected_when_oidc(client, monkeypatch, settings):
    monkeypatch.setattr(settings, "auth_mode", "oidc")
    r = client.post("/api/auth/dev-login", json={"email": "x@example.com"})
    assert r.status_code == 403


def test_project_isolation(api, client):
    a, b = api.login("a@example.com"), api.login("b@example.com")
    pid = api.project(a, "A project")
    api.paste(a, pid, NOTES)
    rid = api.reqs(a, pid)[0]["id"]
    assert client.get("/api/projects", headers=b).json()["total"] == 0
    for path in ("", "/requirements", f"/requirements/{rid}", "/sources", "/clarifications", "/memory", "/srs",
                 "/search?q=tables", "/conflicts", "/members", "/integrations/github", "/jobs"):
        r = client.get(f"/api/projects/{pid}{path}", headers=b)
        assert r.status_code == 404, (path, r.status_code)
    assert client.post(f"/api/projects/{pid}/requirements/{rid}/approve", headers=b).status_code == 404
    assert client.delete(f"/api/projects/{pid}", headers=b).status_code == 404


def test_cross_project_object_ids_rejected(api, client):
    a = api.login("a@example.com")
    p1, p2 = api.project(a, "one"), api.project(a, "two")
    api.paste(a, p1, NOTES)
    rid = api.reqs(a, p1)[0]["id"]
    assert client.get(f"/api/projects/{p2}/requirements/{rid}", headers=a).status_code == 404
    assert client.patch(f"/api/projects/{p2}/requirements/{rid}", json={"title": "hijack title"}, headers=a).status_code == 404


def test_roles(api, client):
    o, v, e = api.login("o@example.com"), api.login("v@example.com"), api.login("e@example.com")
    pid = api.project(o)
    for email, role in (("v@example.com", "viewer"), ("e@example.com", "editor")):
        assert client.put(f"/api/projects/{pid}/members", json={"email": email, "role": role}, headers=o).status_code == 200
    assert client.get(f"/api/projects/{pid}", headers=v).status_code == 200
    r = client.post(f"/api/projects/{pid}/sources/paste", json={"title": "t", "text": "x y z"}, headers=v)
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    ok = client.post(f"/api/projects/{pid}/sources/paste", json={"title": "t", "text": "Customers must book tables online."}, headers=e)
    assert ok.status_code == 202
    assert client.put(f"/api/projects/{pid}/members", json={"email": "v@example.com", "role": "editor"}, headers=e).status_code == 403
    assert client.delete(f"/api/projects/{pid}", headers=e).status_code == 403
    assert client.patch(f"/api/projects/{pid}", json={"archived": True}, headers=e).status_code != 200


def test_last_owner_protected(api, client):
    o = api.login("o@example.com")
    pid = api.project(o)
    me = client.get("/api/me", headers=o).json()["id"]
    assert client.delete(f"/api/projects/{pid}/members/{me}", headers=o).status_code == 409


def test_project_crud_search_archive_delete(api, client, settings):
    o = api.login("o@example.com")
    p = api.project(o, "Alpha tool")
    api.project(o, "Beta thing")
    assert client.get("/api/projects", params={"q": "alpha"}, headers=o).json()["total"] == 1
    assert client.patch(f"/api/projects/{p}", json={"archived": True}, headers=o).json()["archived"] is True
    assert client.get("/api/projects", headers=o).json()["total"] == 1
    assert client.get("/api/projects", params={"archived": True}, headers=o).json()["total"] == 1
    api.paste(o, p, NOTES)
    assert any(Path(settings.storage_local_dir, p).rglob("*"))
    assert client.delete(f"/api/projects/{p}", headers=o).status_code == 204
    assert client.get(f"/api/projects/{p}", headers=o).status_code == 404
    assert not Path(settings.storage_local_dir, p).exists()  # files removed with the project
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(SourceChunk)) == 0  # chunks + embeddings cascade


def test_validation_error_shape(api, client):
    o = api.login("o@example.com")
    r = client.post("/api/projects", json={"name": ""}, headers=o)
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


def test_health_ready_metrics(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").status_code == 200
    assert "http_requests_total" in client.get("/metrics").text
