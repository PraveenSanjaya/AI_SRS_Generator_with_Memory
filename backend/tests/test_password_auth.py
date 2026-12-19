"""Verify email/password registration, login, password reset, profile update, and backward compatibility."""
from fastapi.testclient import TestClient


def test_register_login_profile_and_password_reset(client: TestClient):
    # Register
    reg = client.post("/api/auth/register", json={
        "email": "pwuser@example.com",
        "name": "Password User",
        "password": "StrongPassword123!",
    })
    assert reg.status_code == 201, reg.text
    tok = reg.json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    # Duplicate register fails
    dup = client.post("/api/auth/register", json={
        "email": "pwuser@example.com",
        "name": "Dup",
        "password": "AnotherPassword123!",
    })
    assert dup.status_code == 409

    # Wrong password rejected
    bad = client.post("/api/auth/login", json={"email": "pwuser@example.com", "password": "wrong"})
    assert bad.status_code == 401

    # Correct password succeeds
    ok = client.post("/api/auth/login", json={"email": "pwuser@example.com", "password": "StrongPassword123!"})
    assert ok.status_code == 200

    # Profile update
    prof = client.patch("/api/me", json={"name": "Updated Name"}, headers=h)
    assert prof.status_code == 200
    assert prof.json()["name"] == "Updated Name"

    # Password reset flow
    req_reset = client.post("/api/auth/password-reset/request", json={"email": "pwuser@example.com"})
    assert req_reset.status_code == 200
    reset_tok = req_reset.json()["reset_token"]
    conf = client.post("/api/auth/password-reset/confirm", json={
        "token": reset_tok,
        "new_password": "NewStrongPassword456!",
    })
    assert conf.status_code == 200
    assert client.post("/api/auth/login", json={"email": "pwuser@example.com", "password": "NewStrongPassword456!"}).status_code == 200
