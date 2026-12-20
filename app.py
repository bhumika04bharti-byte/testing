"""Bookmark Manager API.

Routes:
- POST /bookmarks
  - Create a new bookmark.
  - Request JSON: {"url": "<url>", "title": "<optional title>"}
  - Response 201: {"id": <int>, "url": "<url>", "title": "<title|null>", "created_at": "<ISO8601 UTC>"}
- GET /bookmarks
  - List all bookmarks.
  - Response 200: [{"id": <int>, "url": "<url>", "title": "<title|null>", "created_at": "<ISO8601 UTC>"}]
- DELETE /bookmarks/{bookmark_id}
  - Delete a bookmark by its integer ID.
  - Response 204 on success, 404 if not found.
"""

import os
import sqlite3
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

app = FastAPI()

DB_PATH = os.getenv("BOOKMARK_DB", "bookmarks.db")


def get_connection():
    return sqlite3.connect(DB_PATH)


def init_db():
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bookmarks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                title TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


init_db()


class BookmarkCreate(BaseModel):
    url: str = Field(..., pattern=r"^https?://")
    title: Optional[str] = None


class Bookmark(BookmarkCreate):
    id: int
    created_at: str


def row_to_bookmark(row: sqlite3.Row) -> Bookmark:
    return Bookmark(
        id=row[0],
        url=row[1],
        title=row[2],
        created_at=row[3],
    )


@app.post("/bookmarks", response_model=Bookmark, status_code=status.HTTP_201_CREATED)
def create_bookmark(payload: BookmarkCreate):
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO bookmarks (url, title, created_at) VALUES (?, ?, ?)",
            (payload.url, payload.title, now),
        )
        bookmark_id = cur.lastrowid
        conn.commit()
        cur.execute("SELECT * FROM bookmarks WHERE id = ?", (bookmark_id,))
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=500, detail="Failed to retrieve created bookmark")
        return row_to_bookmark(row)
    finally:
        conn.close()


@app.get("/bookmarks", response_model=List[Bookmark])
def list_bookmarks():
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM bookmarks ORDER BY id")
        rows = cur.fetchall()
        return [row_to_bookmark(row) for row in rows]
    finally:
        conn.close()


@app.delete("/bookmarks/{bookmark_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_bookmark(bookmark_id: int):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Bookmark not found")
        conn.commit()
    finally:
        conn.close()
