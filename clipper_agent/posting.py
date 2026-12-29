"""Sends one post at a time, and makes sure nothing ever goes out twice."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from . import accounts, schedule

MAX_ATTEMPTS = 3


class NotPosted(Exception):
    """It certainly did not go out. The message is shown to the owner."""

    def __init__(self, message: str, retry: bool = False, sign_in: bool = False, warning: bool = False,
                 gone: bool = False):
        super().__init__(message)
        self.retry, self.sign_in, self.warning, self.gone = retry, sign_in, warning, gone


class Unsure(Exception):
    """It may have gone out, so it must not be sent again until the owner has looked."""


class Sender(Protocol):
    def send(self, account_id: str, path: Path, title: str, caption: str, visibility: str) -> tuple[str, str]: ...


class Poster:
    def __init__(self, senders: dict[str, Sender]):
        self.senders = senders

    def check(self, conn: sqlite3.Connection, post_id: int) -> dict:
        """Everything about a post that is ready to send, or NotAllowed with the reason."""
        p = conn.execute(
            "SELECT p.*, a.handle, a.remote_id AS account_remote, a.problem, s.name AS set_name, s.switched_on, "
            "c.path, c.title, c.caption, c.state AS clip_state FROM posts p JOIN accounts a ON a.id = p.account_id "
            "JOIN account_sets s ON s.id = a.set_id JOIN clips c ON c.id = p.clip_id WHERE p.id = ?",
            (post_id,)).fetchone()
        stopped = accounts.paused_platforms(conn)
        for wrong, why in (
                (p is None, "No such post."),
                (p and p["state"] != "scheduled", "This post was already sent, or is being sent."),
                (p and p["clip_state"] != "approved", "Approve this clip first."),
                (accounts.is_paused(conn), "Everything is paused."),
                (p and p["platform"] in stopped, "This platform is paused because of a warning."),
                (p and not p["switched_on"], "This account set is switched off."),
                (p and not p["account_remote"], "Sign in to this account first."),
                (p and p["problem"], p and p["problem"])):
            if wrong:
                raise accounts.NotAllowed(why)
        return dict(p)

    def send(self, conn: sqlite3.Connection, post_id: int, now: datetime, visibility: str = "public") -> str:
        """Returns the state the post ended in."""
        p = self.check(conn, post_id)
        if not Path(p["path"]).is_file():
            schedule.mark_failed(conn, post_id, "The video file is missing.")
            return "failed"
        with conn:  # claimed before anything is sent, so a second press or a second tab can't send it too
            claimed = conn.execute("UPDATE posts SET state = 'posting', attempts = attempts + 1 "
                                   "WHERE id = ? AND state = 'scheduled'", (post_id,)).rowcount
        if not claimed:
            raise accounts.NotAllowed("This post is already being sent.")
        try:
            remote_id, url = self.senders[p["platform"]].send(p["account_remote"], Path(p["path"]), p["title"],
                                                              p["caption"], visibility)
        except NotPosted as e:
            return self._not_posted(conn, p, e)
        except Exception as e:  # anything unexpected might have happened after it went out
            text = str(e) if isinstance(e, Unsure) else f"Something unexpected happened ({type(e).__name__})."
            return self._finish(conn, post_id, "unsure", text)
        schedule.mark_posted(conn, post_id, remote_id, url, visibility == "public")
        with conn:
            conn.execute("UPDATE posts SET at = ? WHERE id = ?", (now.astimezone(timezone.utc).isoformat(), post_id))
            conn.execute("UPDATE accounts SET tested = 1 WHERE id = ?", (p["account_id"],))
        return "posted"

    def _finish(self, conn: sqlite3.Connection, post_id: int, state: str, error: str) -> str:
        with conn:
            conn.execute("UPDATE posts SET state = ?, error = ? WHERE id = ?", (state, error, post_id))
        return state

    def _not_posted(self, conn: sqlite3.Connection, p: dict, e: NotPosted) -> str:
        if e.sign_in:
            accounts.report_problem(conn, p["account_id"], str(e))
        if e.warning:
            accounts.report_warning(conn, p["account_id"], str(e))
        again = e.sign_in or e.warning or (e.retry and p["attempts"] + 1 < MAX_ATTEMPTS)
        return self._finish(conn, p["id"], "scheduled" if again else "failed", str(e))

    def tick(self, conn: sqlite3.Connection, now: datetime) -> None:
        """Send what is due, on accounts the owner has turned on. Runs every minute while the page is open."""
        schedule.roll_missed(conn, now)
        schedule.plan(conn, now)
        ready = {r["id"] for r in conn.execute(
            "SELECT id FROM accounts WHERE live AND remote_id IS NOT NULL AND problem IS NULL")}
        for p in schedule.due(conn, now):
            if p["account_id"] in ready:
                try:
                    self.send(conn, p["id"], now)
                except accounts.NotAllowed:
                    pass  # paused, or a warning arrived, since the list was made


def settle(conn: sqlite3.Connection, post_id: int, is_there: bool, now: datetime) -> None:
    """The owner looked at the account and says whether an unsure post is there."""
    p = conn.execute("SELECT state FROM posts WHERE id = ?", (post_id,)).fetchone()
    if p is None or p["state"] != "unsure":
        raise accounts.NotAllowed("There is nothing to settle for this post.")
    if is_there:
        schedule.mark_posted(conn, post_id, "")
    else:
        schedule.reschedule(conn, post_id, now)


def try_again(conn: sqlite3.Connection, post_id: int, now: datetime) -> None:
    p = conn.execute("SELECT state FROM posts WHERE id = ?", (post_id,)).fetchone()
    if p is None or p["state"] != "failed":
        raise accounts.NotAllowed("Only a post that failed can be tried again.")
    schedule.reschedule(conn, post_id, now)


def recover(conn: sqlite3.Connection) -> None:
    """At start: anything left halfway may have gone out."""
    with conn:
        conn.execute("UPDATE posts SET state = 'unsure', error = 'Clipper stopped while sending this.' "
                     "WHERE state = 'posting'")
