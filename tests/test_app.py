import pytest
from fastapi.testclient import TestClient
from app import app, init_db

@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    init_db()
    return TestClient(app)

def test_create_and_list_items(client):
    payload = {"title": "Keys", "description": "Silver keys", "status": "lost", "reporter": "Alice"}
    response = client.post("/items", json=payload)
    assert response.status_code == 201
    
    res = client.get("/items")
    assert len(res.json()) == 1
    assert res.json()[0]["title"] == "Keys"

def test_search_items(client):
    client.post("/items", json={"title": "Wallet", "status": "lost", "reporter": "Bob"})
    client.post("/items", json={"title": "Phone", "status": "found", "reporter": "Charlie"})
    
    res = client.get("/items?q=Wall")
    assert len(res.json()) == 1
    assert res.json()[0]["title"] == "Wallet"

def test_filter_by_status(client):
    client.post("/items", json={"title": "A", "status": "lost", "reporter": "X"})
    client.post("/items", json={"title": "B", "status": "found", "reporter": "Y"})
    
    res = client.get("/items?status=lost")
    assert len(res.json()) == 1
    assert res.json()[0]["status"] == "lost"

def test_update_to_claimed(client):
    post_res = client.post("/items", json={"title": "Bag", "status": "lost", "reporter": "Dave"})
    item_id = post_res.json()["id"]
    
    patch_res = client.patch(f"/items/{item_id}", json={"status": "claimed"})
    assert patch_res.status_code == 200
    
    get_res = client.get("/items")
    assert get_res.json()[0]["status"] == "claimed"

def test_invalid_status_transition(client):
    post_res = client.post("/items", json={"title": "Book", "status": "lost", "reporter": "Eve"})
    item_id = post_res.json()["id"]
    
    # Attempt to change lost to found (not allowed)
    patch_res = client.patch(f"/items/{item_id}", json={"status": "found"})
    assert patch_res.status_code == 400
