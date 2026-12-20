import sqlite3
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

# Import the FastAPI app after the module is loaded.
from app import app, get_connection

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_db():
    """Remove all rows from the bookmarks table before each test."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM bookmarks")
        conn.commit()
    finally:
        conn.close()


def test_create_bookmark_success():
    payload = {"url": "https://example.com", "title": "Example"}
    resp = client.post("/bookmarks", json=payload)
    assert resp.status_code == 201
    data = resp.json()
    # Basic field checks
    assert isinstance(data["id"], int)
    assert data["url"] == payload["url"]
    assert data["title"] == payload["title"]
    # created_at must be a valid ISO8601 UTC string
    created = datetime.fromisoformat(data["created_at"])
    assert created.tzinfo is not None

    # Verify it appears in the list endpoint
    list_resp = client.get("/bookmarks")
    assert list_resp.status_code == 200
    assert list_resp.json() == [data]


def test_create_bookmark_invalid_url():
    # URL does not match the required pattern
    payload = {"url": "ftp://invalid", "title": "Bad"}
    resp = client.post("/bookmarks", json=payload)
    assert resp.status_code == 422
    # FastAPI returns a validation error structure; ensure the field is mentioned
    errors = resp.json()["detail"]
    assert any(err["loc"] == ["body", "url"] for err in errors)


def test_list_bookmarks_multiple():
    # Create two bookmarks
    first = client.post(
        "/bookmarks", json={"url": "https://first.com", "title": "First"}
    ).json()
    second = client.post(
        "/bookmarks", json={"url": "https://second.com"}  # title omitted -> null
    ).json()

    resp = client.get("/bookmarks")
    assert resp.status_code == 200
    data = resp.json()
    # Should be ordered by insertion (id)
    assert data == [first, second]

    # Verify fields of the second entry
    assert data[1]["title"] is None
    assert data[1]["url"] == "https://second.com"


def test_delete_bookmark_success_and_not_found():
    # Create a bookmark to delete
    bookmark = client.post(
        "/bookmarks", json={"url": "https://tobedeleted.com", "title": "Temp"}
    ).json()
    bookmark_id = bookmark["id"]

    # Delete it
    del_resp = client.delete(f"/bookmarks/{bookmark_id}")
    assert del_resp.status_code == 204

    # Ensure it no longer appears in the list
    list_resp = client.get("/bookmarks")
    assert list_resp.status_code == 200
    assert list_resp.json() == []

    # Deleting again should yield 404
    not_found_resp = client.delete(f"/bookmarks/{bookmark_id}")
    assert not_found_resp.status_code == 404
    assert not_found_resp.json()["detail"] == "Bookmark not found"
