"""FastAPI Lost‑and‑Found Tracker

Routes:
- POST /items          : create a lost/found report, returns 201 with item data.
- GET  /items          : list items, optional query params:
    * q (str)          : keyword search in title/description (case‑insensitive)
    * status (Literal["open","claimed"]) : filter by status
  Returns 200 with list of items.
- PATCH /items/{item_id}: update partial fields (currently only `status`), returns 200.
  Accepts `status` = "claimed" only if current status is "open".
  Returns 404 if item not found, 400 for invalid transition.

All monetary/numeric fields are plain floats (none used here). Dates are ISO‑8601 strings in UTC.
"""

import os
import sqlite3
from datetime import datetime, timezone
from typing import Literal, Optional, List

from fastapi import FastAPI, HTTPException, Query, Path
from pydantic import BaseModel, Field

app = FastAPI(title="Campus Lost‑and‑Found Tracker")

# ---------- SQLite helpers ----------
def get_conn() -> sqlite3.Connection:
    db_path = os.getenv("DB_PATH", "lostfound.db")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def init_db() -> None:
    conn = get_conn()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                type TEXT NOT NULL,
                status TEXT NOT NULL,
                reported_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()

@app.on_event("startup")
def on_startup():
    init_db()

# ---------- Pydantic models ----------
ItemType = Literal["lost", "found"]
ItemStatus = Literal["open", "claimed"]

class ItemCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=1000)
    type: ItemType

class ItemRead(BaseModel):
    id: int
    title: str
    description: str
    type: ItemType
    status: ItemStatus
    reported_at: str  # ISO‑8601 UTC

class ItemUpdate(BaseModel):
    status: Optional[ItemStatus] = None

# ---------- CRUD operations ----------
def insert_item(item: ItemCreate) -> ItemRead:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO items (title, description, type, status, reported_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (item.title, item.description, item.type, "open", now),
        )
        item_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    return ItemRead(
        id=item_id,
        title=item.title,
        description=item.description,
        type=item.type,
        status="open",
        reported_at=now,
    )

def query_items(keyword: Optional[str], status: Optional[ItemStatus]) -> List[ItemRead]:
    sql = "SELECT * FROM items WHERE 1=1"
    params: List = []
    if keyword:
        sql += " AND (LOWER(title) LIKE ? OR LOWER(description) LIKE ?)"
        kw = f"%{keyword.lower()}%"
        params.extend([kw, kw])
    if status:
        sql += " AND status = ?"
        params.append(status)
    conn = get_conn()
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return [
        ItemRead(
            id=row["id"],
            title=row["title"],
            description=row["description"],
            type=row["type"],
            status=row["status"],
            reported_at=row["reported_at"],
        )
        for row in rows
    ]

def get_item(item_id: int) -> Optional[ItemRead]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return ItemRead(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        type=row["type"],
        status=row["status"],
        reported_at=row["reported_at"],
    )

def update_item_status(item_id: int, new_status: ItemStatus) -> ItemRead:
    conn = get_conn()
    try:
        cur = conn.execute("SELECT status FROM items WHERE id = ?", (item_id,))
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Item not found")
        current_status = row["status"]
        if current_status == "claimed":
            raise HTTPException(status_code=400, detail="Item already claimed")
        if current_status != "open" or new_status != "claimed":
            raise HTTPException(status_code=400, detail="Invalid status transition")
        conn.execute(
            "UPDATE items SET status = ? WHERE id = ?", (new_status, item_id)
        )
        conn.commit()
    finally:
        conn.close()
    # Return refreshed record
    updated = get_item(item_id)
    assert updated is not None
    return updated

# ---------- API endpoints ----------
@app.post("/items", response_model=ItemRead, status_code=201)
def create_item(item: ItemCreate):
    return insert_item(item)

@app.get("/items", response_model=List[ItemRead])
def list_items(
    q: Optional[str] = Query(None, description="Keyword search"),
    status: Optional[ItemStatus] = Query(None, description="Filter by status"),
):
    return query_items(q, status)

@app.patch("/items/{item_id}", response_model=ItemRead)
def patch_item(
    item_id: int = Path(..., ge=1),
    update: ItemUpdate = ...,
):
    if update.status is None:
        raise HTTPException(status_code=400, detail="No updatable fields provided")
    return update_item_status(item_id, update.status)
