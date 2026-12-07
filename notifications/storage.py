from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_state (
    day TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'pending',
    started_at TEXT,
    completed_at TEXT,
    snoozed_until TEXT,
    email_thread_id TEXT,
    email_message_id TEXT,
    last_checkpoint TEXT,
    acknowledged_checkpoint TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    event_key TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    checkpoint TEXT NOT NULL,
    stage TEXT NOT NULL,
    preferred_channel TEXT NOT NULL,
    actual_channel TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    scheduled_at TEXT NOT NULL,
    sent_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
CREATE TABLE IF NOT EXISTS processed_messages (
    message_id TEXT PRIMARY KEY,
    processed_at TEXT NOT NULL,
    command TEXT
);
CREATE TABLE IF NOT EXISTS channel_usage (
    day TEXT NOT NULL,
    channel TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(day, channel)
);
CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_day ON events(day, status);
"""


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(str(self.path))
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def ensure_day(self, day: date, now: datetime) -> Dict[str, Any]:
        value = day.isoformat()
        with self.connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO daily_state(day, updated_at) VALUES (?, ?)",
                (value, now.isoformat()),
            )
            row = connection.execute(
                "SELECT * FROM daily_state WHERE day = ?", (value,)
            ).fetchone()
        return dict(row)

    def get_day(self, day: date) -> Optional[Dict[str, Any]]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM daily_state WHERE day = ?", (day.isoformat(),)
            ).fetchone()
        return dict(row) if row else None

    def update_day(self, day: date, now: datetime, **values: Any) -> None:
        if not values:
            return
        values["updated_at"] = now.isoformat()
        assignments = ", ".join(f"{key} = ?" for key in values)
        params = list(values.values()) + [day.isoformat()]
        with self.connect() as connection:
            connection.execute(
                f"UPDATE daily_state SET {assignments} WHERE day = ?", params
            )

    def mark_older_incomplete_missed(self, day: date, now: datetime) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                UPDATE daily_state SET status = 'missed', updated_at = ?
                WHERE day < ? AND status IN ('pending', 'started')
                """,
                (now.isoformat(), day.isoformat()),
            )

    def missed_count(self) -> int:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM daily_state WHERE status = 'missed'"
            ).fetchone()
        return int(row["count"])

    def completion_stats(self) -> Dict[str, int]:
        with self.connect() as connection:
            done = int(
                connection.execute(
                    "SELECT COUNT(*) AS count FROM daily_state WHERE status = 'done'"
                ).fetchone()["count"]
            )
            rows = connection.execute(
                "SELECT status FROM daily_state ORDER BY day DESC"
            ).fetchall()
        streak = 0
        for row in rows:
            if row["status"] == "done":
                streak += 1
            else:
                break
        return {"completed": done, "streak": streak}

    def get_event(self, event_key: str) -> Optional[Dict[str, Any]]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM events WHERE event_key = ?", (event_key,)
            ).fetchone()
        return dict(row) if row else None

    def create_event(
        self,
        event_key: str,
        day: date,
        checkpoint: str,
        stage: str,
        preferred_channel: str,
        scheduled_at: datetime,
    ) -> Dict[str, Any]:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO events(
                    event_key, day, checkpoint, stage, preferred_channel, scheduled_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_key,
                    day.isoformat(),
                    checkpoint,
                    stage,
                    preferred_channel,
                    scheduled_at.isoformat(),
                ),
            )
            row = connection.execute(
                "SELECT * FROM events WHERE event_key = ?", (event_key,)
            ).fetchone()
        return dict(row)

    def mark_event_sent(
        self, event_key: str, channel: str, now: datetime, attempts: int
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                UPDATE events SET status = 'sent', actual_channel = ?, sent_at = ?,
                    attempts = ?, error = NULL WHERE event_key = ?
                """,
                (channel, now.isoformat(), attempts, event_key),
            )

    def mark_event_failed(
        self, event_key: str, error: str, attempts: int
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE events SET status = 'failed', attempts = ?, error = ? WHERE event_key = ?",
                (attempts, error[:500], event_key),
            )

    def channel_usage(self, day: date, channel: str) -> int:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT count FROM channel_usage WHERE day = ? AND channel = ?",
                (day.isoformat(), channel),
            ).fetchone()
        return int(row["count"]) if row else 0

    def increment_channel_usage(self, day: date, channel: str) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO channel_usage(day, channel, count) VALUES (?, ?, 1)
                ON CONFLICT(day, channel) DO UPDATE SET count = count + 1
                """,
                (day.isoformat(), channel),
            )

    def message_processed(self, message_id: str) -> bool:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM processed_messages WHERE message_id = ?", (message_id,)
            ).fetchone()
        return row is not None

    def mark_message_processed(
        self, message_id: str, now: datetime, command: Optional[str]
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO processed_messages(message_id, processed_at, command)
                VALUES (?, ?, ?)
                """,
                (message_id, now.isoformat(), command),
            )

    def get_meta(self, key: str) -> Optional[str]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT value FROM metadata WHERE key = ?", (key,)
            ).fetchone()
        return str(row["value"]) if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO metadata(key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def recent_events(self, limit: int = 10) -> List[Dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM events ORDER BY scheduled_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

