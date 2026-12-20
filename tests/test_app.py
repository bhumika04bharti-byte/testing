import os
import json
import sqlite3
from datetime import datetime, timezone, timedelta

import pytest
from fastapi.testclient import TestClient

# Ensure the app uses a temporary SQLite file for isolation.
# The fixture will set the env var *before* the app module is imported.
@pytest.fixture(autouse=True)
def set_test_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    # Re‑import the app after the env var is set.
    import importlib
    import app as _app_module  # noqa: F401
    importlib.reload(_app_module)
    return db_path

# Import the app *after* the DB path fixture has run.
from app import app, get_conn

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_bookings():
    """Remove all rows after each test to keep DB clean."""
    yield
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM bookings")
        conn.commit()
    finally:
        conn.close()


def iso_utc(dt: datetime) -> str:
    """Return ISO‑8601 string with Z suffix."""
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def make_booking_payload():
    start = datetime.now(timezone.utc) + timedelta(minutes=5)
    return {
        "room": "A101",
        "machine": "Washer",
        "machine_id": "W1",
        "start_time": iso_utc(start),
        "duration_minutes": 30,
    }


def test_root_returns_html():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    # basic sanity – page contains a form or title
    assert "<html" in resp.text.lower()


def test_create_and_list_booking():
    payload = make_booking_payload()
    # create
    resp = client.post("/bookings", json=payload)
    assert resp.status_code == 201
    data = resp.json()
    for key in ("id", "status", "created_at"):
        assert key in data
    assert data["room"] == payload["room"]
    assert data["status"] == "booked"

    # timestamps are ISO‑8601 UTC strings
    for ts_key in ("start_time", "created_at"):
        dt = datetime.fromisoformat(data[ts_key].replace("Z", "+00:00"))
        assert dt.tzinfo == timezone.utc

    # list
    resp = client.get("/bookings")
    assert resp.status_code == 200
    bookings = resp.json()
    assert isinstance(bookings, list)
    assert any(b["id"] == data["id"] for b in bookings)


def test_status_transitions():
    # create a booking
    payload = make_booking_payload()
    resp = client.post("/bookings", json=payload)
    booking = resp.json()
    bid = booking["id"]

    # booked -> in_use
    resp = client.patch(f"/bookings/{bid}", json={"status": "in_use"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "in_use"

    # in_use -> completed
    resp = client.patch(f"/bookings/{bid}", json={"status": "completed"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "completed"

    # completed -> canceled should be rejected (business rule)
    resp = client.patch(f"/bookings/{bid}", json={"status": "canceled"})
    assert resp.status_code == 400  # Bad request for illegal transition


def test_delete_cancellable_booking():
    # create
    payload = make_booking_payload()
    resp = client.post("/bookings", json=payload)
    bid = resp.json()["id"]

    # delete while still booked
    resp = client.delete(f"/bookings/{bid}")
    assert resp.status_code == 204

    # ensure it is gone
    resp = client.get("/bookings")
    assert resp.status_code == 200
    assert all(b["id"] != bid for b in resp.json())


def test_delete_non_cancellable_booking():
    # create and move to in_use
    payload = make_booking_payload()
    resp = client.post("/bookings", json=payload)
    bid = resp.json()["id"]
    client.patch(f"/bookings/{bid}", json={"status": "in_use"})

    # attempt delete – should fail
    resp = client.delete(f"/bookings/{bid}")
    assert resp.status_code == 400  # cannot delete once in use

    # booking still present
    resp = client.get("/bookings")
    assert any(b["id"] == bid for b in resp.json())
