import os
import sys
import importlib
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Create a TestClient with an isolated SQLite DB."""
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("HABIT_DB", str(db_path))

    # Reload the app module so it picks up the new DB path and re‑initialises.
    if "app" in sys.modules:
        del sys.modules["app"]
    app_module = importlib.import_module("app")
    return TestClient(app_module.app)


def iso_utc_now():
    """Return an ISO‑8601 UTC timestamp without microseconds for comparison."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def test_create_and_get_habit(client):
    # Create a habit
    resp = client.post("/habits", json={"name": "Read book"})
    assert resp.status_code == 201
    data = resp.json()
    assert data["id"] > 0
    assert data["name"] == "Read book"
    # created_at should be a valid ISO‑8601 UTC timestamp
    created_at = datetime.fromisoformat(data["created_at"])
    assert created_at.tzinfo is not None
    assert data["last_done"] is None

    habit_id = data["id"]

    # Retrieve the same habit
    resp = client.get(f"/habits/{habit_id}")
    assert resp.status_code == 200
    fetched = resp.json()
    assert fetched == data


def test_list_and_mark_done(client):
    # Create two habits
    ids = []
    for name in ("Exercise", "Meditate"):
        r = client.post("/habits", json={"name": name})
        assert r.status_code == 201
        ids.append(r.json()["id"])

    # List habits
    r = client.get("/habits")
    assert r.status_code == 200
    habits = r.json()
    assert isinstance(habits, list) and len(habits) == 2
    returned_ids = {h["id"] for h in habits}
    assert set(ids) == returned_ids

    # Mark first habit as done today
    habit_id = ids[0]
    r = client.patch(f"/habits/{habit_id}/done")
    assert r.status_code == 200
    updated = r.json()
    assert updated["id"] == habit_id
    assert updated["last_done"] == date.today().isoformat()

    # Verify the change persists via GET
    r = client.get(f"/habits/{habit_id}")
    assert r.status_code == 200
    assert r.json()["last_done"] == date.today().isoformat()


def test_not_found_errors(client):
    # Non‑existent habit retrieval
    r = client.get("/habits/9999")
    assert r.status_code == 404
    assert r.json()["detail"] == "Habit not found"

    # Non‑existent habit mark‑done
    r = client.patch("/habits/9999/done")
    assert r.status_code == 404
    assert r.json()["detail"] == "Habit not found"
