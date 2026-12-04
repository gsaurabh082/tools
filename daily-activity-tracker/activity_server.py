"""Local API and SQLite storage for the Daily Activity Tracker."""
from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Iterator, Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = Path.home() / ".devhub" / "daily-activities.sqlite3"
ASSETS_DIR = BASE_DIR / "assets"

app = FastAPI(title="Daily Activity Tracker", docs_url=None, redoc_url=None)
app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def initialize_database() -> None:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with database() as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS activities (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                date TEXT NOT NULL,
                duration INTEGER NOT NULL DEFAULT 0,
                reference TEXT NOT NULL DEFAULT '',
                people TEXT NOT NULL DEFAULT '',
                details TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_activities_date ON activities(date DESC, created_at DESC)"
        )


class ActivityInput(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    category: Literal["Jira", "Wiki", "Team", "Meeting", "Development", "Support", "Other"]
    date: date
    duration: int = Field(default=0, ge=0, le=1440)
    reference: str = Field(default="", max_length=300)
    people: str = Field(default="", max_length=180)
    details: str = Field(default="", max_length=2000)


class ActivityImport(ActivityInput):
    id: str | None = Field(default=None, max_length=64)


class ImportInput(BaseModel):
    activities: list[ActivityImport]


def activity_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "category": row["category"],
        "date": row["date"],
        "duration": row["duration"],
        "reference": row["reference"],
        "people": row["people"],
        "details": row["details"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def insert_activity(
    connection: sqlite3.Connection,
    activity: ActivityInput,
    activity_id: str | None = None,
) -> str:
    if not activity.title.strip():
        raise HTTPException(422, "Activity title must not be empty")
    activity_id = activity_id or str(uuid.uuid4())
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    connection.execute(
        """INSERT OR IGNORE INTO activities
           (id, title, category, date, duration, reference, people, details, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            activity_id,
            activity.title.strip(),
            activity.category,
            activity.date.isoformat(),
            activity.duration,
            activity.reference.strip(),
            activity.people.strip(),
            activity.details.strip(),
            now,
            now,
        ),
    )
    return activity_id


@app.on_event("startup")
def startup() -> None:
    initialize_database()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html")


@app.get("/api/activities")
def list_activities() -> list[dict]:
    with database() as connection:
        rows = connection.execute(
            "SELECT * FROM activities ORDER BY date DESC, created_at DESC"
        ).fetchall()
    return [activity_dict(row) for row in rows]


@app.post("/api/activities", status_code=201)
def create_activity(activity: ActivityInput) -> dict:
    with database() as connection:
        activity_id = insert_activity(connection, activity)
        row = connection.execute("SELECT * FROM activities WHERE id = ?", (activity_id,)).fetchone()
    return activity_dict(row)


@app.put("/api/activities/{activity_id}")
def update_activity(activity_id: str, activity: ActivityInput) -> dict:
    if not activity.title.strip():
        raise HTTPException(422, "Activity title must not be empty")
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with database() as connection:
        result = connection.execute(
            """UPDATE activities SET title = ?, category = ?, date = ?, duration = ?,
               reference = ?, people = ?, details = ?, updated_at = ? WHERE id = ?""",
            (
                activity.title.strip(), activity.category, activity.date.isoformat(),
                activity.duration, activity.reference.strip(), activity.people.strip(),
                activity.details.strip(), now, activity_id,
            ),
        )
        if result.rowcount == 0:
            raise HTTPException(404, "Activity not found")
        row = connection.execute("SELECT * FROM activities WHERE id = ?", (activity_id,)).fetchone()
    return activity_dict(row)


@app.delete("/api/activities/{activity_id}", status_code=204)
def delete_activity(activity_id: str) -> Response:
    with database() as connection:
        result = connection.execute("DELETE FROM activities WHERE id = ?", (activity_id,))
        if result.rowcount == 0:
            raise HTTPException(404, "Activity not found")
    return Response(status_code=204)


@app.get("/api/activities/export")
def export_activities() -> dict:
    return {"exportedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
            "activities": list_activities()}


@app.post("/api/activities/import")
def import_activities(payload: ImportInput) -> dict:
    with database() as connection:
        before = connection.total_changes
        for activity in payload.activities:
            insert_activity(connection, activity, activity.id)
        imported = connection.total_changes - before
    return {"imported": imported}
