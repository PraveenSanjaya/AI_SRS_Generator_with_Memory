"""Verify conversational AI chat with RAG citations, requirement/decision creation, and isolation."""
from fastapi.testclient import TestClient

from tests.conftest import NOTES


def test_chat_rag_memory_and_isolation(client: TestClient, api):
    h1 = api.login("chat-owner@example.com")
    h2 = api.login("chat-other@example.com")
    pid = api.project(h1, "Chat Proj")
    other_pid = api.project(h2, "Other Proj")

    api.paste(h1, pid, NOTES, "Kickoff notes")

    # 1. Ask a question grounded in uploaded sources
    r1 = client.post(f"/api/projects/{pid}/chat", json={"message": "What do the notes say about double bookings?"}, headers=h1)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["assistant_message"]["role"] == "assistant"
    assert "double bookings" in d1["assistant_message"]["content"].lower()
    assert len(d1["citations"]) >= 1
    assert d1["citations"][0]["source_title"] == "Kickoff notes"

    # 2. Create a draft requirement directly from chat (never auto-approved)
    r2 = client.post(f"/api/projects/{pid}/chat", json={"message": "add requirement: Customers must receive an SMS reminder 1 hour before booking."}, headers=h1)
    assert r2.status_code == 200
    d2 = r2.json()
    assert len(d2["created_requirements"]) == 1
    assert d2["created_requirements"][0]["status"] == "draft"

    # 3. Record a proposed decision directly from chat
    r3 = client.post(f"/api/projects/{pid}/chat", json={"message": "decision: Maximum party size for online reservations is 10 guests."}, headers=h1)
    assert r3.status_code == 200
    d3 = r3.json()
    assert len(d3["created_decisions"]) == 1
    assert d3["created_decisions"][0]["approval_state"] == "proposed"

    # 4. Conversation persists across requests
    hist = client.get(f"/api/projects/{pid}/messages", headers=h1)
    assert hist.status_code == 200
    assert len(hist.json()["items"]) == 6  # 3 user + 3 assistant

    # 5. Another user cannot chat in or read this project's conversation
    assert client.post(f"/api/projects/{pid}/chat", json={"message": "hello"}, headers=h2).status_code == 404
    assert client.get(f"/api/projects/{pid}/messages", headers=h2).status_code == 404
    r_other = client.post(f"/api/projects/{other_pid}/chat", json={"message": "double bookings"}, headers=h2)
    assert r_other.status_code == 200
    assert r_other.json()["citations"] == []
