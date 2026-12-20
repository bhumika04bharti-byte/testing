"""FastAPI Lost‑and‑Found Tracker.

Routes
------
POST   /items          – create a lost/found report.
GET    /items          – list items, optional query params:
                         * q: keyword searched in title/description (case‑insensitive)
                         * status: filter by "lost", "found", or "claimed"
PATCH  /items/{item_id} – update status; only transition to "claimed" is allowed.
"""

import os
import sqlite3
from datetime import datetime, timezone
from typing import Literal, Optional, List
from fastapi import FastAPI, HTTPException, status, Query
from pydantic import BaseModel, Field

app = FastAPI()
Status = Literal["lost", "found", "claimed"]

def get_conn():
    db_path = os.getenv("DB_PATH", "campus.db")
    return sqlite3.connect(db_path)

def init_db():
    conn = get_conn()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT,
                status TEXT NOT NULL,
                reporter TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.commit()
    finally:
        conn.close()

@app.on_event("startup")
def startup():
    init_db()

class ItemCreate(BaseModel):
    title: str
    description: Optional[str] = None
    status: Status
    reporter: str

class ItemUpdate(BaseModel):
    status: Status

@app.post("/items", status_code=status.HTTP_201_CREATED)
def create_item(item: ItemCreate):
    conn = get_conn()
    try:
        cursor = conn.execute(
            "INSERT INTO items (title, description, status, reporter, created_at) VALUES (?, ?, ?, ?, ?)",
            (item.title, item.description, item.status, item.reporter, datetime.now(timezone.utc).isoformat())
        )
        item_id = cursor.lastrowid
        conn.commit()
        return {"id": item_id, **item.model_dump()}
    finally:
        conn.close()

@app.get("/items")
def list_items(q: Optional[str] = None, status: Optional[Status] = None):
    conn = get_conn()
    try:
        query = "SELECT id, title, description, status, reporter, created_at FROM items WHERE 1=1"
        params = []
        if q:
            query += " AND (title LIKE ? OR description LIKE ?)"
            params.extend([f"%{q}%", f"%{q}%"])
        if status:
            query += " AND status = ?"
            params.append(status)
        
        cursor = conn.execute(query, params)
        rows = cursor.fetchall()
        return [{"id": r[0], "title": r[1], "description": r[2], "status": r[3], "reporter": r[4], "created_at": r[5]} for r in rows]
    finally:
        conn.close()

@app.patch("/items/{item_id}")
def update_item(item_id: int, update: ItemUpdate):
    if update.status != "claimed":
        raise HTTPException(status_code=400, detail="Only transition to 'claimed' is allowed.")
    
    conn = get_conn()
    try:
        cursor = conn.execute("UPDATE items SET status = ? WHERE id = ?", (update.status, item_id))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Item not found")
        conn.commit()
        return {"id": item_id, "status": update.status}
    finally:
        conn.close()
