"""Durable intent and receipt storage independent of the selected project/output."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from uuid import uuid4

from cot_core.file_lock import file_lock
from cot_core.settings_store import settings_dir


class UploadBlocked(RuntimeError):
    """An earlier upload may already exist. Resolve it before another send."""


class UploadJournal:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else settings_dir() / "upload_journal.sqlite3"

    @contextmanager
    def exclusive(self):
        """Hold an OS-released lock across mutation, history commit and reconciliation."""
        with file_lock(self.path.with_suffix(".lock"), timeout=0):
            yield

    @contextmanager
    def _database(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS uploads (
                    attempt TEXT PRIMARY KEY, channel TEXT NOT NULL, movie_id TEXT NOT NULL,
                    digest TEXT NOT NULL, review_digest TEXT NOT NULL, movie_path TEXT NOT NULL,
                    history_path TEXT NOT NULL, folder TEXT NOT NULL, title TEXT NOT NULL,
                    created TEXT NOT NULL, state TEXT NOT NULL, youtube_id TEXT,
                    UNIQUE(channel, youtube_id)
                )
            """)
            yield db

    def begin(self, review, movie):
        row = movie.row
        attempt = uuid4().hex
        timestamp = datetime.now(timezone.utc).isoformat()
        with self._database() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("""
                SELECT attempt, state, youtube_id FROM uploads
                 WHERE channel = ? AND (movie_id = ? OR digest = ?) AND state != 'cleared'
                """, (review.channel_id, movie.movie_id, movie.asset_sha256)).fetchone()
            if existing:
                if existing["state"] == "completed":
                    raise UploadBlocked("Already uploaded to this channel as " + existing["youtube_id"])
                raise UploadBlocked("An earlier upload requires reconciliation before retrying. Attempt " +
                                    existing["attempt"][:12])
            db.execute("INSERT INTO uploads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL)",
                       (attempt, review.channel_id, movie.movie_id, movie.asset_sha256, review.digest,
                        movie.path, review.history_path, row["folder_name"], row["title"], timestamp))
        return attempt

    def confirmed(self, attempt, youtube_id):
        if not youtube_id:
            raise ValueError("YouTube did not provide a video ID.")
        with self._database() as db:
            cursor = db.execute("""UPDATE uploads SET state = 'confirmed', youtube_id = ?
                                WHERE attempt = ? AND state = 'pending'""", (youtube_id, attempt))
            if cursor.rowcount != 1:
                raise UploadBlocked("Could not attach the remote receipt to the pending journal entry.")

    def finish(self, attempt, *, no_upload=False):
        before, after = ("pending", "cleared") if no_upload else ("confirmed", "completed")
        with self._database() as db:
            cursor = db.execute("UPDATE uploads SET state = ? WHERE attempt = ? AND state = ?",
                                (after, attempt, before))
            if cursor.rowcount != 1:
                raise UploadBlocked("The journal entry changed. Reload before reconciliation.")

    def outstanding(self):
        if not self.path.is_file():
            return []
        with self._database() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM uploads WHERE state IN ('pending', 'confirmed') ORDER BY created")]
