import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional

from app.config import APP_CACHE_DB


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(APP_CACHE_DB)
    conn.row_factory = sqlite3.Row
    return conn


def init_cache_db() -> None:
    """Initialize SQLite cache tables if they do not exist."""
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS videos (
                video_id TEXT PRIMARY KEY,
                source_type TEXT NOT NULL,
                source_ref TEXT NOT NULL,
                title TEXT NOT NULL,
                duration REAL NOT NULL DEFAULT 0,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def get_cached_video(video_id: str) -> Optional[dict[str, Any]]:
    """Retrieve a cached video payload by video_id."""
    init_cache_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM videos WHERE video_id = ?",
            (video_id,),
        ).fetchone()
    if not row:
        return None
    payload = json.loads(row["data_json"])
    payload.setdefault("source_type", row["source_type"])
    payload.setdefault("source_ref", row["source_ref"])
    payload.setdefault("duration", row["duration"])
    return payload


def get_video_record(video_id: str) -> Optional[dict[str, Any]]:
    """Return raw metadata row for media lookup."""
    init_cache_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT video_id, source_type, source_ref, title, duration, created_at, updated_at FROM videos WHERE video_id = ?",
            (video_id,),
        ).fetchone()
    return dict(row) if row else None


def save_cached_video(
    video_id: str,
    source_type: str,
    source_ref: str,
    title: str,
    duration: float,
    payload: dict[str, Any],
) -> None:
    """Insert or update a processed video JSON payload in SQLite cache."""
    init_cache_db()
    now = datetime.now(timezone.utc).isoformat()
    serialized = json.dumps(payload, ensure_ascii=False)
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO videos (video_id, source_type, source_ref, title, duration, data_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(video_id) DO UPDATE SET
                source_type = excluded.source_type,
                source_ref = excluded.source_ref,
                title = excluded.title,
                duration = excluded.duration,
                data_json = excluded.data_json,
                updated_at = excluded.updated_at
            """,
            (video_id, source_type, source_ref, title, duration, serialized, now, now),
        )
        conn.commit()


def list_cached_videos(limit: int = 30) -> list[dict[str, Any]]:
    """List recently processed videos."""
    init_cache_db()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT video_id, source_type, source_ref, title, duration, updated_at
            FROM videos
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def delete_cached_video(video_id: str) -> bool:
    """Delete a cached video entry by video_id."""
    init_cache_db()
    with _connect() as conn:
        cur = conn.execute("DELETE FROM videos WHERE video_id = ?", (video_id,))
        conn.commit()
        return cur.rowcount > 0


def delete_other_cached_videos(keep_video_id: str) -> int:
    """Delete all cached video rows except keep_video_id."""
    init_cache_db()
    with _connect() as conn:
        cur = conn.execute("DELETE FROM videos WHERE video_id != ?", (keep_video_id,))
        conn.commit()
        return cur.rowcount
