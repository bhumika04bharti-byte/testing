"""FastAPI laundry booking tracker.

Routes:
- POST   /bookings          -> create booking (201)
- GET    /bookings          -> list bookings (200)
- PATCH  /bookings/{id}     -> partial update, status transitions (200)
- DELETE /bookings/{id}     -> delete if cancellable (204)
- GET    /                  -> simple HTML UI (200)

JSON keys: id, room, machine, machine_id, start_time (ISO UTC), duration_minutes,
status (booked|in_use|completed|canceled), created_at (ISO UTC).

All timestamps are stored and returned as ISO‑8601 strings in UTC.
"""
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional, List

from fastapi import FastAPI, HTTPException, Path, Body, status
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field, validator

# ----------------------------------------------------------------------
# Database utilities
# ----------------------------------------------------------------------
DB_PATH = os.getenv("DB_PATH", "laundry.db")


def get_conn() -> sqlite3.Connection:
    """Return a new SQLite connection to the configured DB."""
    return sqlite3.connect(DB_PATH)


def init_db() -> None:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bookings (
                id TEXT PRIMARY KEY,
                room TEXT NOT NULL,
                machine TEXT NOT NULL,
                machine_id TEXT NOT NULL,
                start_time TEXT NOT NULL,
                duration_minutes INTEGER NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


init_db()

# ----------------------------------------------------------------------
# Pydantic models
# ----------------------------------------------------------------------
StatusLiteral = Literal["booked", "in_use", "completed", "canceled"]


class BookingBase(BaseModel):
    room: str = Field(..., min_length=1)
    machine: str = Field(..., min_length=1)
    machine_id: str = Field(..., min_length=1)
    start_time: datetime = Field(..., description="ISO‑8601 UTC datetime")
    duration_minutes: int = Field(..., gt=0)

    @validator("start_time")
    def ensure_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("start_time must be timezone‑aware")
        return v.astimezone(timezone.utc)


class BookingCreate(BookingBase):
    pass


class BookingOut(BookingBase):
    id: str
    status: StatusLiteral
    created_at: datetime

    class Config:
        from_attributes = True


class BookingUpdate(BaseModel):
    room: Optional[str] = None
    machine: Optional[str] = None
    machine_id: Optional[str] = None
    start_time: Optional[datetime] = None
    duration_minutes: Optional[int] = None
    status: Optional[StatusLiteral] = None

    @validator("start_time")
    def ensure_utc(cls, v: Optional[datetime]) -> Optional[datetime]:
        if v is not None and v.tzinfo is None:
            raise ValueError("start_time must be timezone‑aware")
        return v.astimezone(timezone.utc) if v is not None else v


# ----------------------------------------------------------------------
# FastAPI app
# ----------------------------------------------------------------------
app = FastAPI()


# ----------------------------------------------------------------------
# Helper functions
# ----------------------------------------------------------------------
def _row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row[0],
        "room": row[1],
        "machine": row[2],
        "machine_id": row[3],
        "start_time": row[4],
        "duration_minutes": row[5],
        "status": row[6],
        "created_at": row[7],
    }


def _allowed_status_transition(current: str, new: str) -> bool:
    transitions = {
        "booked": {"in_use", "canceled"},
        "in_use": {"completed"},
        "completed": set(),
        "canceled": set(),
    }
    return new in transitions.get(current, set())


# ----------------------------------------------------------------------
# Routes
# ----------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def root():
    """Serve a minimal UI for manual testing."""
    html_content = """
<!DOCTYPE html>
<html>
<head>
    <title>Hostel Laundry Booking Tracker</title>
    <style>
        body {font-family: Arial, sans-serif; margin: 2rem;}
        table {border-collapse: collapse; width: 100%;}
        th, td {border: 1px solid #ddd; padding: 8px;}
        th {background-color: #f2f2f2;}
    </style>
</head>
<body>
    <h1>Laundry Bookings</h1>
    <div id="app">Loading...</div>
    <script>
        async function load() {
            const resp = await fetch('/bookings');
            const data = await resp.json();
            const container = document.getElementById('app');
            if (data.length === 0) {
                container.innerHTML = '<p>No bookings yet.</p>';
                return;
            }
            let html = '<table><tr><th>ID</th><th>Room</th><th>Machine</th><th>Start</th><th>Duration</th><th>Status</th></tr>';
            data.forEach(b => {
                html += `<tr>
                    <td>${b.id}</td>
                    <td>${b.room}</td>
                    <td>${b.machine} (${b.machine_id})</td>
                    <td>${b.start_time}</td>
                    <td>${b.duration_minutes} min</td>
                    <td>${b.status}</td>
                </tr>`;
            });
            html += '</table>';
            container.innerHTML = html;
        }
        load();
    </script>
</body>
</html>
"""
    return HTMLResponse(content=html_content)


@app.post("/bookings", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
def create_booking(payload: BookingCreate = Body(...)):
    booking_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO bookings (id, room, machine, machine_id, start_time,
                duration_minutes, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                booking_id,
                payload.room,
                payload.machine,
                payload.machine_id,
                payload.start_time.isoformat(),
                payload.duration_minutes,
                "booked",
                now.isoformat(),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    out = BookingOut(
        id=booking_id,
        room=payload.room,
        machine=payload.machine,
        machine_id=payload.machine_id,
        start_time=payload.start_time,
        duration_minutes=payload.duration_minutes,
        status="booked",
        created_at=now,
    )
    return out


@app.get("/bookings", response_model=List[BookingOut])
def list_bookings():
    conn = get_conn()
    try:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM bookings ORDER BY start_time")
        rows = cur.fetchall()
        result = []
        for row in rows:
            data = _row_to_dict(row)
            data["start_time"] = datetime.fromisoformat(data["start_time"])
            data["created_at"] = datetime.fromisoformat(data["created_at"])
            result.append(BookingOut(**data))
        return result
    finally:
        conn.close()


@app.patch("/bookings/{booking_id}", response_model=BookingOut)
def update_booking(
    booking_id: str = Path(..., description="Booking UUID"),
    payload: BookingUpdate = Body(...),
):
    conn = get_conn()
    try:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Booking not found")
        data = _row_to_dict(row)

        # Handle status transition validation
        if payload.status is not None:
            if not _allowed_status_transition(data["status"], payload.status):
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid status transition from {data['status']} to {payload.status}",
                )
            data["status"] = payload.status

        # Update mutable fields if provided
        for field in ("room", "machine", "machine_id", "start_time", "duration_minutes"):
            val = getattr(payload, field)
            if val is not None:
                if field == "start_time":
                    data[field] = val.isoformat()
                else:
                    data[field] = val

        # Persist changes
        cur.execute(
            """
            UPDATE bookings
            SET room = ?, machine = ?, machine_id = ?, start_time = ?, duration_minutes = ?, status = ?
            WHERE id = ?
            """,
            (
                data["room"],
                data["machine"],
                data["machine_id"],
                data["start_time"],
                data["duration_minutes"],
                data["status"],
                booking_id,
            ),
        )
        conn.commit()

        # Prepare response
        data["start_time"] = datetime.fromisoformat(data["start_time"])
        data["created_at"] = datetime.fromisoformat(data["created_at"])
        return BookingOut(**data)
    finally:
        conn.close()


@app.delete("/bookings/{booking_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_booking(booking_id: str = Path(...)):
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT status FROM bookings WHERE id = ?", (booking_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Booking not found")
        status_current = row[0]
        if status_current not in ("booked", "canceled"):
            raise HTTPException(
                status_code=400,
                detail="Only bookings that are not in use can be deleted",
            )
        cur.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
        conn.commit()
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
    finally:
        conn.close()
