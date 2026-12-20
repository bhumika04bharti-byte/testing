import pytest
import os
from fastapi.testclient import TestClient
from app import app, init_db

@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    init_db()
    return TestClient(app)

def test_create_and_list_items(client):
    payload = {"title": "Keys", "description": "Silver keychain", "type": "lost"}
    response = client.post("/items", json=payload)
    assert response.status_code == 201
    
    data = client.get("/items").json()
    assert len(data) == 1
    assert data[0]["title"] == "Keys"
    assert data[0]["status"] == "open"

def test_search_items(client):
    client.post("/items", json={"title": "Wallet", "description": "Leather", "type": "lost"})
    client.post("/items", json={"title": "Phone", "description": "iPhone", "type": "found"})
    
    res = client.get("/items?q=leather")
    assert len(res.json()) == 1
    assert res.json()[0]["title"] == "Wallet"

def test_filter_by_status(client):
    item = client.post("/items", json={"title": "Book", "description": "Math", "type": "lost"}).json()
    client.patch(f"/items/{item['id']}", json={"status": "claimed"})
    
    res = client.get("/items?status=claimed")
    assert len(res.json()) == 1
    assert res.json()[0]["status"] == "claimed"

def test_mark_as_claimed_success(client):
    item = client.post("/items", json={"title": "Bag", "description": "Blue", "type": "lost"}).json()
    res = client.patch(f"/items/{item['id']}", json={"status": "claimed"})
    assert res.status_code == 200
    assert res.json()["status"] == "claimed"

def test_invalid_status_transition(client):
    item = client.post("/items", json={"title": "Pen", "description": "Blue", "type": "lost"}).json()
    client.patch(f"/items/{item['id']}", json={"status": "claimed"})
    
    # Attempt to claim again
    res = client.patch(f"/items/{item['id']}", json={"status": "claimed"})
    assert res.status_code == 400

def test_item_not_found(client):
    res = client.patch("/items/999", json={"status": "claimed"})
    assert res.status_code == 404
