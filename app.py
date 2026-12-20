"""Simple Habit Tracker API.

Routes:
- POST   /habits               -> create a habit (JSON: {"name": str})
- GET    /habits               -> list all habits
- GET    /habits/{habit_id}    -> retrieve a single habit
- PATCH  /habits/{habit_id}/done -> mark habit as done for today (no body)

All responses use the HabitOut schema:
{
    "id": int,
    "name": str,
    "created_at": str,   # ISO‑8601 UTC timestamp
    "last_done": str | None   # ISO‑8601 date (YYYY‑MM‑DD) of last completion
}
"""

import os
import sqlite3
from datetime import datetime, timezone, date
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Path
from pydantic import BaseModel, Field

app = FastAPI()

DB_PATH = os.getenv("HABIT_DB", "habits.db")


def get_connection():
    return sqlite3.connect(DB_PATH)


def init_db():
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS habits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_done TEXT
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


init_db()


class HabitBase(BaseModel):
    name: str = Field(..., min_length=1)


class HabitCreate(HabitBase):
    pass


class HabitOut(HabitBase):
    id: int
    created_at: str
    last_done: Optional[str] = None

    class Config:
        orm_mode = True


def habit_row_to_model(row) -> HabitOut:
    return HabitOut(
        id=row[0],
        name=row[1],
        created_at=row[2],
        last_done=row[3],
    )


@app.post("/habits", response_model=HabitOut, status_code=201)
def create_habit(payload: HabitCreate):
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO habits (name, created_at) VALUES (?, ?)",
            (payload.name, now_iso),
        )
        habit_id = cur.lastrowid
        conn.commit()
        cur.execute(
            "SELECT id, name, created_at, last_done FROM habits WHERE id = ?",
            (habit_id,),
        )
        row = cur.fetchone()
        return habit_row_to_model(row)
    finally:
        conn.close()


@app.get("/habits", response_model=List[HabitOut])
def list_habits():
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, name, created_at, last_done FROM habits")
        rows = cur.fetchall()
        return [habit_row_to_model(r) for r in rows]
    finally:
        conn.close()


@app.get("/habits/{habit_id}", response_model=HabitOut)
def get_habit(habit_id: int = Path(..., gt=0)):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, name, created_at, last_done FROM habits WHERE id = ?",
            (habit_id,),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Habit not found")
        return habit_row_to_model(row)
    finally:
        conn.close()


@app.patch("/habits/{habit_id}/done", response_model=HabitOut)
def mark_done(habit_id: int = Path(..., gt=0)):
    today_str = date.today().isoformat()
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM habits WHERE id = ?", (habit_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Habit not found")
        cur.execute(
            "UPDATE habits SET last_done = ? WHERE id = ?",
            (today_str, habit_id),
        )
        conn.commit()
        cur.execute(
            "SELECT id, name, created_at, last_done FROM habits WHERE id = ?",
            (habit_id,),
        )
        row = cur.fetchone()
        return habit_row_to_model(row)
    finally:
        conn.close()
