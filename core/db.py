from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS athlete_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL DEFAULT 'Climber',
    flash_grade TEXT NOT NULL DEFAULT 'V4',
    project_grade TEXT NOT NULL DEFAULT 'V6',
    home_gear_json TEXT NOT NULL DEFAULT '{"hangboard_edges_mm": [20], "pullup_bar": true}',
    injury_notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS training_blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal TEXT NOT NULL,
    start_date TEXT NOT NULL,
    current_week INTEGER NOT NULL DEFAULT 1 CHECK (current_week BETWEEN 1 AND 4),
    is_deload INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS weekly_schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    block_id INTEGER REFERENCES training_blocks(id),
    week_start TEXT NOT NULL,
    session_date TEXT NOT NULL,
    location TEXT NOT NULL CHECK (location IN ('gym', 'home')),
    session_type TEXT NOT NULL,
    focus_notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned', 'completed', 'skipped')),
    UNIQUE(session_date, location)
);

CREATE TABLE IF NOT EXISTS session_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_date TEXT NOT NULL,
    location TEXT NOT NULL CHECK (location IN ('gym', 'home')),
    session_type TEXT NOT NULL,
    exercises_json TEXT NOT NULL DEFAULT '[]',
    rpe INTEGER CHECK (rpe BETWEEN 1 AND 10),
    finger_health INTEGER CHECK (finger_health BETWEEN 1 AND 5),
    skin_status INTEGER CHECK (skin_status BETWEEN 1 AND 5),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS video_analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES session_logs(id),
    source_uri TEXT NOT NULL,
    grade TEXT NOT NULL DEFAULT '',
    wall_angle TEXT NOT NULL DEFAULT '',
    timestamped_notes_json TEXT NOT NULL DEFAULT '[]',
    issue_tags_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS plan_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    source TEXT NOT NULL CHECK (source IN ('video_feedback', 'recovery_guardrail', 'schedule_shift', 'coach_suggestion')),
    linked_video_id INTEGER REFERENCES video_analyses(id),
    diff_payload_json TEXT NOT NULL,
    rationale TEXT NOT NULL,
    user_feedback TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at TEXT
);
"""


class Database:
    def __init__(self, db_path: str | Path = "coach.db") -> None:
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            conn.execute("INSERT OR IGNORE INTO athlete_profile (id) VALUES (1);")

    def get_recent_logs(self, limit: int = 10) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM session_logs ORDER BY session_date DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_week_schedule(self, week_start: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM weekly_schedule WHERE week_start = ? ORDER BY session_date ASC",
                (week_start,),
            ).fetchall()
        return [dict(r) for r in rows]

    def log_session(
        self,
        session_date: str,
        location: str,
        session_type: str,
        exercises: list[dict[str, Any]] | None = None,
        rpe: int | None = None,
        finger_health: int | None = None,
        skin_status: int | None = None,
        notes: str = "",
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO session_logs
                    (session_date, location, session_type, exercises_json, rpe, finger_health, skin_status, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_date,
                    location,
                    session_type,
                    json.dumps(exercises or []),
                    rpe,
                    finger_health,
                    skin_status,
                    notes,
                ),
            )
            return int(cur.lastrowid)
