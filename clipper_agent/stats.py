"""Reads each post's numbers once a day, notices what a platform did to it, and says what the numbers mean."""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import median
from typing import Protocol

from . import accounts
from .schedule import HOME

WATCHED_DAYS = 90
AGE = 3             # a clip is judged once it has been up this many days
RETRY = timedelta(hours=1)
RECENT, BEFORE, COLLAPSE, WORTH = 3, 5, 0.3, 100


@dataclass(frozen=True)
class Seen:
    """One post as its platform describes it now. None means not known, which is not the same as zero."""
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    public: bool = True
    gone: bool = False
    trouble: str | None = None
    warning: bool = False       # serious enough to pause the platform
    unread: str | None = None   # why its numbers could not be read


class Reader(Protocol):
    def stats(self, account_id: str, ids: list[str]) -> dict[str, Seen]: ...


def number(value: object) -> int | None:
    try:
        return int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None


def _day(at: datetime | str) -> date:
    return (datetime.fromisoformat(at) if isinstance(at, str) else at).astimezone(HOME).date()


class Checker:
    def __init__(self, readers: dict[str, Reader]):
        self.readers = readers

    def check(self, conn: sqlite3.Connection, now: datetime, everything: bool = False) -> None:
        """Read every account that has not been read today. Safe to run as often as you like."""
        for a in conn.execute("SELECT a.id, a.platform, a.remote_id, c.at, c.again FROM accounts a LEFT JOIN account_checks c "
                              "ON c.account_id = a.id WHERE a.remote_id IS NOT NULL ORDER BY a.id").fetchall():
            again = a["again"] and datetime.fromisoformat(a["again"]) <= now
            if not (everything or again or a["at"] is None or _day(a["at"]) < _day(now)):
                continue
            posts = conn.execute(
                "SELECT p.id, p.platform, p.remote_id, p.account_id, c.title FROM posts p JOIN clips c ON c.id = p.clip_id WHERE p.account_id = ? "
                "AND p.state = 'posted' AND p.remote_id != '' AND p.at >= ? ORDER BY p.id",
                (a["id"], (now - timedelta(days=WATCHED_DAYS)).isoformat())).fetchall()
            if posts:
                problem, retry = self._read(conn, a, posts, now)
                with conn:
                    conn.execute("INSERT OR REPLACE INTO account_checks VALUES (?, ?, ?, ?)",
                                 (a["id"], now.isoformat(), problem, (now + RETRY).isoformat() if retry else None))

    def _read(self, conn: sqlite3.Connection, a: sqlite3.Row, posts: list[sqlite3.Row], now: datetime) -> tuple[str | None, bool]:
        """Returns what went wrong, if anything, and whether to try again today."""
        try:
            seen = self.readers[a["platform"]].stats(a["remote_id"], [p["remote_id"] for p in posts])
            for p in posts:
                self._keep(conn, p, seen[p["remote_id"]], _day(now).isoformat())
        except Exception as e:  # one account in trouble must never stop the others
            if getattr(e, "sign_in", False):
                accounts.report_problem(conn, a["id"], str(e))
            if getattr(e, "warning", False):
                accounts.report_warning(conn, a["id"], str(e))
            known = hasattr(e, "retry")
            return str(e) if known else f"Something unexpected went wrong ({type(e).__name__}).", bool(known and e.retry)
        return next((s.unread for s in seen.values() if s.unread), None), False

    @staticmethod
    def _keep(conn: sqlite3.Connection, p: sqlite3.Row, s: Seen, day: str) -> None:
        with conn:
            conn.execute("INSERT OR IGNORE INTO post_watch (post_id) VALUES (?)", (p["id"],))
        before = conn.execute("SELECT * FROM post_watch WHERE post_id = ?", (p["id"],)).fetchone()
        problem, pause = s.trouble, s.warning
        if s.gone and (before["found"] or p["platform"] == "youtube"):
            problem, pause = "It is no longer there. If you deleted it yourself, nothing is wrong.", True
        elif s.gone:  # Meta says the same thing when we are not allowed to look
            problem = "It could not be found. Check that it is still on the account."
        elif not problem and before["public"] and not s.public:
            problem, pause = "It was public and is now private. If you did that yourself, nothing is wrong.", True
        new = problem is not None and problem != before["problem"]
        with conn:
            if s.views is not None:
                conn.execute("INSERT OR REPLACE INTO readings VALUES (?, ?, ?, ?, ?)", (p["id"], day, s.views, s.likes, s.comments))
            conn.execute("UPDATE post_watch SET public = ?, found = found OR ?, problem = ?, noted = ? WHERE post_id = ?",
                         (s.public, not s.gone, problem, pause if new else before["noted"], p["id"]))
        if new and pause:
            accounts.report_warning(conn, p["account_id"], f'"{p["title"]}". {problem}')


# ---------------------------------------------------------------- what the owner should know
def troubles(conn: sqlite3.Connection) -> list[dict]:
    """Accounts whose numbers could not be read."""
    return [dict(r) for r in conn.execute("SELECT a.platform, a.handle, c.problem, c.again FROM account_checks c JOIN accounts a "
                                          "ON a.id = c.account_id WHERE c.problem IS NOT NULL ORDER BY a.id")]


def notes(conn: sqlite3.Connection) -> list[dict]:
    """What a platform did to one post, where it was not serious enough to pause anything."""
    return [dict(r) for r in conn.execute("SELECT p.id, p.platform, p.url, c.title, w.problem FROM post_watch w JOIN posts p ON p.id = w.post_id "
                                          "JOIN clips c ON c.id = p.clip_id WHERE w.problem IS NOT NULL AND NOT w.noted ORDER BY p.id")]


def noted(conn: sqlite3.Connection, post_id: int) -> None:
    with conn:
        conn.execute("UPDATE post_watch SET noted = 1 WHERE post_id = ?", (post_id,))


# ---------------------------------------------------------------- what the numbers say
def _readings(conn: sqlite3.Connection, account_id: int | None = None, public: bool = False) -> dict[int, dict]:
    """Every post that has numbers, oldest first, with its readings in order."""
    out: dict[int, dict] = {}
    for r in conn.execute("SELECT p.id, p.clip_id, p.account_id, p.at, r.day, r.views FROM readings r JOIN posts p ON p.id = r.post_id "
                          "JOIN post_watch w ON w.post_id = p.id WHERE (? IS NULL OR p.account_id = ?) AND (NOT ? OR w.public) "
                          "ORDER BY p.at, p.id, r.day", (account_id, account_id, public)):
        out.setdefault(r["id"], {"clip": r["clip_id"], "account": r["account_id"], "at": r["at"], "read": []})["read"].append(
            (date.fromisoformat(r["day"]), r["views"]))
    return out


def daily(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    """Views each account gained on each of the last 7 days. After a day with the Mac off, the next day has both."""
    today, gained = _day(now), defaultdict(lambda: [0] * 7)
    for p in _readings(conn).values():
        before = 0 if p["read"][0][0] - _day(p["at"]) <= timedelta(days=7) else p["read"][0][1]
        for day, views in p["read"]:
            ago = (today - day).days
            row = gained[p["account"]]
            if 0 <= ago < 7:
                row[6 - ago] += max(0, views - before)
            before = views
    return [{"id": a["id"], "platform": a["platform"], "handle": a["handle"], "days": gained[a["id"]], "week": sum(gained[a["id"]])}
            for a in conn.execute("SELECT id, platform, handle FROM accounts ORDER BY id").fetchall() if a["id"] in gained]


def early(conn: sqlite3.Connection, account_id: int | None = None) -> list[dict]:
    """Views each public post had when it was 3 days old, so old and new posts can be compared fairly."""
    out = []
    for p in _readings(conn, account_id, public=True).values():
        first = _day(p["at"]) + timedelta(days=AGE)
        views = next((v for day, v in p["read"] if first <= day <= first + timedelta(days=4)), None)
        if views is not None:
            out.append({"clip": p["clip"], "account": p["account"], "views": views})
    return out


def low_reach(conn: sqlite3.Connection, account_id: int) -> bool:
    """The last few posts did far worse than the ones before them."""
    views = [p["views"] for p in early(conn, account_id)]
    if len(views) < RECENT + BEFORE:
        return False
    usual = median(views[:-RECENT])
    return usual >= WORTH and median(views[-RECENT:]) < COLLAPSE * usual


def clip_views(conn: sqlite3.Connection, now: datetime, age: int = 0) -> dict[int, int]:
    """Total views of each clip across its platforms, for clips first posted at least that many days ago."""
    total, first = defaultdict(int), {}
    for p in _readings(conn, public=True).values():
        total[p["clip"]] += p["read"][-1][1]
        first.setdefault(p["clip"], p["at"])
    return {c: v for c, v in total.items() if datetime.fromisoformat(first[c]) <= now - timedelta(days=age)}


def middle(conn: sqlite3.Connection, now: datetime) -> tuple[int | None, int]:
    """The number the plan's go or stop decision uses, and how many clips it comes from."""
    views = list(clip_views(conn, now, AGE).values())
    return (round(median(views)) if views else None), len(views)
