import os
from typing import List

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path) -> TestClient:
    """
    Create a TestClient that uses an isolated SQLite database located in ``tmp_path``.
    The environment variable ``MESS_DB`` is set **before** importing the FastAPI app
    so that the app picks up the temporary path.
    """
    os.environ["MESS_DB"] = str(tmp_path / "test.db")

    # Import after the env var is set so the app uses the temporary DB.
    from app import app, init_db  # noqa: E402

    # Ensure fresh tables for each test.
    init_db()

    return TestClient(app)


def _create_bill(client: TestClient, participants: List[str]) -> int:
    resp = client.post("/bills", json={"participants": participants})
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert "bill_id" in data and isinstance(data["bill_id"], int)
    return data["bill_id"]


def _add_expense(
    client: TestClient, bill_id: int, payer: str, amount: float, description: str | None = None
) -> int:
    payload = {"payer": payer, "amount": amount}
    if description is not None:
        payload["description"] = description
    resp = client.post(f"/bills/{bill_id}/expenses", json=payload)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert "expense_id" in data and isinstance(data["expense_id"], int)
    return data["expense_id"]


def _get_balances(client: TestClient, bill_id: int) -> dict:
    resp = client.get(f"/bills/{bill_id}/balances")
    assert resp.status_code == 200, resp.text
    balances = resp.json()
    # Convert list of dicts to name→balance mapping for easier assertions.
    return {item["name"]: round(item["balance"], 2) for item in balances}


def test_create_bill_initial_balances(client: TestClient):
    """A newly created bill should report zero balance for every participant."""
    participants = ["Alice", "Bob", "Charlie"]
    bill_id = _create_bill(client, participants)

    balances = _get_balances(client, bill_id)
    assert set(balances.keys()) == set(participants)
    assert all(b == 0.0 for b in balances.values())


def test_single_expense_balances(client: TestClient):
    """Adding a single expense should correctly compute owed amounts."""
    participants = ["Alice", "Bob", "Charlie"]
    bill_id = _create_bill(client, participants)

    _add_expense(client, bill_id, payer="Alice", amount=30.0)

    balances = _get_balances(client, bill_id)
    # Split 30 among 3 participants => each share = 10
    # Alice paid 30, so net +20; others owe -10 each.
    assert balances["Alice"] == 20.0
    assert balances["Bob"] == -10.0
    assert balances["Charlie"] == -10.0


def test_multiple_expenses_balances(client: TestClient):
    """Multiple expenses should aggregate correctly."""
    participants = ["Alice", "Bob", "Charlie"]
    bill_id = _create_bill(client, participants)

    _add_expense(client, bill_id, payer="Alice", amount=30.0)
    _add_expense(client, bill_id, payer="Bob", amount=15.0)

    balances = _get_balances(client, bill_id)
    # Total spent = 45, each share = 15
    # Alice paid 30 => +15, Bob paid 15 => 0, Charlie paid 0 => -15
    assert balances["Alice"] == 15.0
    assert balances["Bob"] == 0.0
    assert balances["Charlie"] == -15.0


def test_settle_resets_balances(client: TestClient):
    """Settling a bill should delete all expenses and bring balances back to zero."""
    participants = ["Alice", "Bob", "Charlie"]
    bill_id = _create_bill(client, participants)

    _add_expense(client, bill_id, payer="Alice", amount=30.0)
    _add_expense(client, bill_id, payer="Bob", amount=15.0)

    # Verify non‑zero balances before settlement.
    pre_balances = _get_balances(client, bill_id)
    assert any(b != 0.0 for b in pre_balances.values())

    # Perform settlement.
    resp = client.patch(f"/bills/{bill_id}/settle")
    assert resp.status_code == 200, resp.text
    assert resp.json().get("detail") == "settlement recorded"

    # After settlement all balances must be zero.
    post_balances = _get_balances(client, bill_id)
    assert all(b == 0.0 for b in post_balances.values())


def test_invalid_operations_return_errors(client: TestClient):
    """Invalid bill IDs or malformed payloads should yield appropriate HTTP errors."""
    # Non‑existent bill for balances.
    resp = client.get("/bills/9999/balances")
    assert resp.status_code == 404

    # Create a bill with empty participants list – should be rejected by Pydantic.
    resp = client.post("/bills", json={"participants": []})
    assert resp.status_code == 422

    # Add expense with negative amount – also rejected.
    bill_id = _create_bill(client, ["Dave", "Eve"])
    resp = client.post(f"/bills/{bill_id}/expenses", json={"payer": "Dave", "amount": -5})
    assert resp.status_code == 422
