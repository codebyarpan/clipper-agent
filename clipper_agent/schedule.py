"""Posting times: one clip a day per account, in the US evening, one account set at a time."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import accounts

HOME = ZoneInfo("Asia/Kolkata")
AUDIENCE = ZoneInfo("America/New_York")
BASE_TIME = time(19, 30)
SPACING_MINUTES = 10  # ten sets run from 7:30pm to 9:00pm, so uploads never pile up
LEAD_MINUTES = 30
GRACE_MINUTES = 60


def _slot(day: date, position: int) -> datetime:
    local = datetime.combine(day, BASE_TIME) + timedelta(minutes=SPACING_MINUTES * position)
    return local.replace(tzinfo=AUDIENCE).astimezone(timezone.utc)


def _day(at: str) -> date:
    return datetime.fromisoformat(at).astimezone(AUDIENCE).date()


def _utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _next_free(conn: sqlite3.Connection, account_id: int, position: int, now: datetime) -> str:
    taken = {_day(r["at"]) for r in conn.execute("SELECT at FROM posts WHERE account_id = ?", (account_id,))}
    day = now.astimezone(AUDIENCE).date()
    while day in taken or _slot(day, position) < now + timedelta(minutes=LEAD_MINUTES):
        day += timedelta(days=1)
    return _utc(_slot(day, position))


def _positions(conn: sqlite3.Connection) -> dict[int, int]:
    return {r["id"]: n for n, r in enumerate(conn.execute("SELECT id FROM account_sets ORDER BY id").fetchall())}


def plan(conn: sqlite3.Connection, now: datetime) -> int:
    """Give every approved clip a time on each account of its set. Safe to run as often as you like."""
    positions, made = _positions(conn), 0
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        todo = conn.execute(
            "SELECT c.id AS clip_id, c.set_id, a.id AS account_id, a.platform FROM clips c "
            "JOIN account_sets s ON s.id = c.set_id AND s.switched_on "
            "JOIN accounts a ON a.set_id = c.set_id "
            "WHERE c.state = 'approved' AND NOT EXISTS "
            "  (SELECT 1 FROM posts p WHERE p.clip_id = c.id AND p.platform = a.platform) "
            "ORDER BY c.id, a.id").fetchall()
        for t in todo:
            at = _next_free(conn, t["account_id"], positions[t["set_id"]], now)
            conn.execute("INSERT INTO posts (clip_id, account_id, platform, at) VALUES (?, ?, ?, ?)",
                         (t["clip_id"], t["account_id"], t["platform"], at))
            made += 1
    return made


_ACTIVE = ("SELECT p.*, a.handle, s.id AS set_id, s.name AS set_name, c.path, c.title, c.caption FROM posts p "
           "JOIN accounts a ON a.id = p.account_id JOIN account_sets s ON s.id = a.set_id AND s.switched_on "
           "JOIN clips c ON c.id = p.clip_id WHERE p.state = 'scheduled' ")


def _allowed(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict]:
    if accounts.is_paused(conn):
        return []
    stopped = accounts.paused_platforms(conn)
    return [dict(r) for r in rows if r["platform"] not in stopped]


def roll_missed(conn: sqlite3.Connection, now: datetime) -> int:
    """Move posts whose time passed, for example while the Mac was asleep. Each gets its own later day."""
    positions = _positions(conn)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        late = _allowed(conn, conn.execute(_ACTIVE + "AND p.at < ? ORDER BY p.at, p.id",
                                           (_utc(now - timedelta(minutes=GRACE_MINUTES)),)).fetchall())
        for p in late:
            conn.execute("UPDATE posts SET at = ? WHERE id = ?",
                         (_next_free(conn, p["account_id"], positions[p["set_id"]], now), p["id"]))
    return len(late)


def reschedule(conn: sqlite3.Connection, post_id: int, now: datetime) -> None:
    """Give one post a fresh start at its account's next free time."""
    p = conn.execute("SELECT p.account_id, a.set_id FROM posts p JOIN accounts a ON a.id = p.account_id "
                     "WHERE p.id = ?", (post_id,)).fetchone()
    with conn:
        conn.execute("UPDATE posts SET state = 'scheduled', attempts = 0, error = NULL, at = ? WHERE id = ?",
                     (_next_free(conn, p["account_id"], _positions(conn)[p["set_id"]], now), post_id))


def due(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    rows = conn.execute(_ACTIVE + "AND p.at <= ? AND p.at >= ? ORDER BY p.at, p.id",
                        (_utc(now), _utc(now - timedelta(minutes=GRACE_MINUTES)))).fetchall()
    ready = []
    for p in _allowed(conn, rows):
        if Path(p["path"]).is_file():
            ready.append(p)
        else:
            mark_failed(conn, p["id"], "The video file is missing.")
    return ready


def upcoming(conn: sqlite3.Connection, now: datetime, days: int = 7) -> list[dict]:
    rows = conn.execute(_ACTIVE + "AND p.at >= ? AND p.at < ? ORDER BY p.at, p.id",
                        (_utc(now), _utc(now + timedelta(days=days)))).fetchall()
    return [dict(r) for r in rows]


def mark_posted(conn: sqlite3.Connection, post_id: int, remote_id: str, url: str = "", public: bool | None = None) -> None:
    with conn:
        conn.execute("INSERT OR IGNORE INTO post_watch (post_id, campaign, public) SELECT p.id, s.permission, ? FROM posts p "
                     "JOIN accounts a ON a.id = p.account_id JOIN account_sets s ON s.id = a.set_id WHERE p.id = ?", (public, post_id))
        conn.execute("UPDATE posts SET state = 'posted', remote_id = ?, url = ?, error = NULL WHERE id = ?",
                     (remote_id, url, post_id))


def mark_failed(conn: sqlite3.Connection, post_id: int, error: str) -> None:
    with conn:
        conn.execute("UPDATE posts SET state = 'failed', error = ? WHERE id = ?", (error, post_id))
