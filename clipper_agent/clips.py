"""The clip queue: waiting, then approved or rejected. Nothing is ever queued twice."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from . import checks

MIN_SECONDS, MAX_SECONDS = 3, 90
MAX_OVERLAP = 0.5  # of the shorter clip


class Duplicate(Exception):
    pass


class NotReady(Exception):
    pass


@dataclass
class NewClip:
    set_id: int
    source: str  # which stream it was cut from
    start: float
    end: float
    path: Path
    title: str
    caption: str = ""
    transcript: str = ""
    notes: list[str] = field(default_factory=list)  # what the checks were unsure about


def _fingerprint(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def add(conn: sqlite3.Connection, clip: NewClip) -> int:
    length = clip.end - clip.start
    if not MIN_SECONDS <= length <= MAX_SECONDS:
        raise ValueError(f"{length:.1f}s long; clips must be {MIN_SECONDS} to {MAX_SECONDS} seconds")
    mark = _fingerprint(clip.path)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM clips WHERE fingerprint = ?", (mark,)).fetchone():
            raise Duplicate("this exact video is already in the queue")
        used = conn.execute("SELECT id, title, start_s, end_s FROM clips WHERE source = ? AND state != 'rejected'",
                            (clip.source,))
        for c in used:
            shared = min(clip.end, c["end_s"]) - max(clip.start, c["start_s"])
            if shared > MAX_OVERLAP * min(length, c["end_s"] - c["start_s"]):
                raise Duplicate(f"mostly the same moment as \"{c['title']}\"")
        return conn.execute(
            "INSERT INTO clips (set_id, source, start_s, end_s, path, fingerprint, title, caption, transcript, notes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (clip.set_id, clip.source, clip.start, clip.end, str(clip.path), mark, clip.title.strip(),
             clip.caption.strip(), clip.transcript, json.dumps(clip.notes))).lastrowid


def _with_flags(row: sqlite3.Row) -> dict:
    c = dict(row)
    c["notes"] = json.loads(c["notes"])
    c["flags"] = checks.flags(" ".join((c["title"], c["caption"], c["transcript"])))
    return c


def get(conn: sqlite3.Connection, clip_id: int) -> dict:
    row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
    if row is None:
        raise NotReady("No such clip.")
    return _with_flags(row)


def waiting(conn: sqlite3.Connection) -> list[dict]:
    return [_with_flags(r) for r in conn.execute(
        "SELECT * FROM clips WHERE state = 'waiting' AND NOT EXISTS (SELECT 1 FROM moments WHERE clip_id = clips.id AND edit != 'done') "
        "ORDER BY id")]


def replace_video(conn: sqlite3.Connection, clip_id: int, path: Path, title: str, notes: list[str]) -> Path:
    """The same clip, made again. Returns the file it had before."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        c = conn.execute("SELECT path FROM clips WHERE id = ? AND state = 'waiting'", (clip_id,)).fetchone()
        if c is None:
            raise NotReady("This clip has already been decided.")
        conn.execute("UPDATE clips SET path = ?, fingerprint = ?, title = ?, notes = ? WHERE id = ?",
                     (str(path), _fingerprint(path), title, json.dumps(notes), clip_id))
    return Path(c["path"])


def approve(conn: sqlite3.Connection, clip_id: int, title: str | None = None, caption: str | None = None) -> None:
    c = get(conn, clip_id)
    if c["state"] == "rejected":
        raise NotReady("This clip was rejected.")
    title = c["title"] if title is None else " ".join(title.split())
    if not title:
        raise ValueError("The clip needs a title.")
    with conn:  # only a waiting clip changes, so a second press or a second tab does nothing
        conn.execute("UPDATE clips SET state = 'approved', title = ?, caption = ? WHERE id = ? AND state = 'waiting'",
                     (title, c["caption"] if caption is None else caption.strip(), clip_id))


def reject(conn: sqlite3.Connection, clip_id: int, reason: str) -> None:
    get(conn, clip_id)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM posts WHERE clip_id = ? AND state IN ('posting', 'posted', 'unsure')",
                        (clip_id,)).fetchone():
            raise NotReady("This clip has already been posted, or may have been. Delete it on the platform instead.")
        conn.execute("DELETE FROM posts WHERE clip_id = ?", (clip_id,))
        conn.execute("UPDATE clips SET state = 'rejected', reject_reason = ? WHERE id = ?", (reason.strip(), clip_id))
