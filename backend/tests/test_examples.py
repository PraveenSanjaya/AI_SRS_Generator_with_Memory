"""Verify interactive example project catalog and end-to-end creation for any signed-in user."""
from fastapi.testclient import TestClient


def test_examples_catalog_and_launch_all_three(client: TestClient, api):
    h1 = api.login("alice@example.com")
    h2 = api.login("bob@example.com")

    res = client.get("/api/projects/examples", headers=h1)
    assert res.status_code == 200
    items = res.json()["items"]
    slugs = [x["slug"] for x in items]
    assert slugs == ["table-talk", "campus-clinic", "swift-library"]

    for slug in slugs:
        created = client.post(f"/api/projects/examples/{slug}", headers=h1)
        assert created.status_code == 201
        data = created.json()
        assert data["is_demo"] is True
        assert data["source_count"] >= 2
        assert data["requirement_total"] >= 4
        assert data["requirements"].get("approved", 0) >= 3
        assert data["latest_srs"]["version"] == 1

        # Re-launching the same example returns the existing project instead of duplicating
        again = client.post(f"/api/projects/examples/{slug}", headers=h1)
        assert again.status_code == 201
        assert again.json()["id"] == data["id"]

        # Another user cannot access Alice's example project
        assert client.get(f"/api/projects/{data['id']}", headers=h2).status_code == 404

    # Unknown slug returns 404
    assert client.post("/api/projects/examples/does-not-exist", headers=h1).status_code == 404
