"""FastAPI app for splitting mess bills among students.

Routes
------
POST   /bills                     -> create a bill with participants
    201: {"bill_id": int}
POST   /bills/{bill_id}/expenses  -> add an expense
    201: {"expense_id": int}
GET    /bills/{bill_id}/balances  -> current balances per participant
    200: [{"name": str, "balance": float}]
PATCH  /bills/{bill_id}/settle    -> settle all debts for a bill (deletes expenses)
    200: {"detail": "settlement recorded"}

Balance convention:
    positive balance  = participant is owed money
    negative balance = participant owes money
All monetary values are rounded to two decimal places.
"""

import os
import sqlite3
from datetime import datetime, timezone
from typing import List, Literal, Optional

from fastapi import FastAPI, HTTPException, Path, Body
from pydantic import BaseModel, Field

# ----------------------------------------------------------------------
# DB utilities
# ----------------------------------------------------------------------
DB_PATH = os.getenv("MESS_DB", "mess.db")


def get_conn():
    return sqlite3.connect(DB_PATH)


def init_db():
    """Create tables if they do not exist."""
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS participants (
                bill_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                UNIQUE(bill_id, name),
                FOREIGN KEY(bill_id) REFERENCES bills(id) ON DELETE CASCADE
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_id INTEGER NOT NULL,
                payer TEXT NOT NULL,
                amount REAL NOT NULL,
                description TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(bill_id) REFERENCES bills(id) ON DELETE CASCADE
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


# ----------------------------------------------------------------------
# Pydantic models
# ----------------------------------------------------------------------
class BillCreate(BaseModel):
    participants: List[str] = Field(..., min_items=1)


class ExpenseCreate(BaseModel):
    payer: str
    amount: float = Field(..., gt=0)
    description: Optional[str] = None


class BalanceOut(BaseModel):
    name: str
    balance: float


# ----------------------------------------------------------------------
# FastAPI app
# ----------------------------------------------------------------------
app = FastAPI()


@app.post("/bills", status_code=201)
def create_bill(payload: BillCreate):
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO bills (created_at) VALUES (?)",
            (datetime.now(timezone.utc).isoformat(),),
        )
        bill_id = cur.lastrowid
        for name in payload.participants:
            cur.execute(
                "INSERT INTO participants (bill_id, name) VALUES (?, ?)",
                (bill_id, name),
            )
        conn.commit()
        return {"bill_id": bill_id}
    finally:
        conn.close()


@app.post("/bills/{bill_id}/expenses", status_code=201)
def add_expense(
    bill_id: int = Path(..., gt=0),
    payload: ExpenseCreate = Body(...),
):
    conn = get_conn()
    try:
        cur = conn.cursor()
        # Verify bill exists
        cur.execute("SELECT 1 FROM bills WHERE id = ?", (bill_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Bill not found")
        # Verify payer belongs to bill
        cur.execute(
            "SELECT 1 FROM participants WHERE bill_id = ? AND name = ?",
            (bill_id, payload.payer),
        )
        if not cur.fetchone():
            raise HTTPException(status_code=400, detail="Payer not part of bill")
        cur.execute(
            """
            INSERT INTO expenses (bill_id, payer, amount, description, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                bill_id,
                payload.payer,
                round(payload.amount, 2),
                payload.description,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        expense_id = cur.lastrowid
        conn.commit()
        return {"expense_id": expense_id}
    finally:
        conn.close()


def compute_balances(bill_id: int, conn: sqlite3.Connection) -> List[BalanceOut]:
    """Return a list of BalanceOut for each participant in the bill."""
    cur = conn.cursor()
    # Get participants
    cur.execute(
        "SELECT name FROM participants WHERE bill_id = ?", (bill_id,)
    )
    participants = [row[0] for row in cur.fetchall()]

    # Initialize balances dict
    balances = {name: 0.0 for name in participants}

    # Sum expenses
    cur.execute(
        "SELECT payer, amount FROM expenses WHERE bill_id = ?", (bill_id,)
    )
    for payer, amount in cur.fetchall():
        # The payer is owed the amount split equally among participants
        share = round(amount / len(participants), 2)
        for name in participants:
            if name == payer:
                balances[name] += amount - share  # payer keeps his share
            else:
                balances[name] -= share

    # Round final balances
    result = [
        BalanceOut(name=name, balance=round(bal, 2)) for name, bal in balances.items()
    ]
    return result


@app.get("/bills/{bill_id}/balances", response_model=List[BalanceOut])
def get_balances(bill_id: int = Path(..., gt=0)):
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM bills WHERE id = ?", (bill_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Bill not found")
        return compute_balances(bill_id, conn)
    finally:
        conn.close()


@app.patch("/bills/{bill_id}/settle")
def settle_bill(bill_id: int = Path(..., gt=0)):
    """Settle all debts for a bill. Implementation deletes all expenses,
    which results in zero balances for every participant."""
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM bills WHERE id = ?", (bill_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Bill not found")
        # Delete all expenses for this bill
        cur.execute("DELETE FROM expenses WHERE bill_id = ?", (bill_id,))
        conn.commit()
        return {"detail": "settlement recorded"}
    finally:
        conn.close()


# ----------------------------------------------------------------------
# Startup hook
# ----------------------------------------------------------------------
@app.on_event("startup")
def on_startup():
    init_db()
