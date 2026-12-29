"""Watches channels for finished streams, and turns each one into a few ranked moments for the owner to judge."""
from __future__ import annotations

import shutil
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from . import accounts, checks, learning, moments, twitch
from .clips import MAX_OVERLAP
from .media import Media
from .picker import Pick, Picker
from .tools import ToolFailed

MAX_ATTEMPTS = 3
WAIT = timedelta(minutes=15)  # after a failed try, times the number of tries so far
AT_ONCE = 4                   # parts fetched side by side


def _source(video: str) -> str:
    return f"twitchvod-v{video}"


def _video(source: str) -> int:
    return int(source.removeprefix("twitchvod-v"))


def recover(conn: sqlite3.Connection) -> None:
    """Clipper was closed in the middle of a stream. It starts that stream again."""
    with conn:
        conn.execute("UPDATE streams SET state = 'found', note = NULL WHERE state = 'working'")


def try_again(conn: sqlite3.Connection, stream_id: int) -> None:
    with conn:
        conn.execute("UPDATE streams SET state = 'found', attempts = 0, not_before = NULL, note = NULL "
                     "WHERE id = ? AND state = 'failed'", (stream_id,))


def suggested(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT m.*, s.title AS stream_title, s.source, s.channel, a.name AS set_name FROM moments m "
                        "JOIN streams s ON s.id = m.stream_id JOIN account_sets a ON a.id = s.set_id "
                        "WHERE m.state = 'suggested' ORDER BY m.score DESC, m.id")
    return [{**dict(r), "flags": checks.flags(f"{r['title']} {r['transcript']}")} for r in rows]


def approve(conn: sqlite3.Connection, moment_id: int) -> None:
    with conn:
        conn.execute("UPDATE moments SET state = 'approved', edit = 'waiting' WHERE id = ? AND state = 'suggested'", (moment_id,))


def reject(conn: sqlite3.Connection, moment_id: int, reason: str) -> None:
    with conn:
        done = conn.execute("UPDATE moments SET state = 'rejected', reject_reason = ? WHERE id = ? AND state = 'suggested' "
                            "RETURNING path", (reason.strip(), moment_id)).fetchone()
    if done:
        Path(done["path"]).unlink(missing_ok=True)


class Finder:
    def __init__(self, site: twitch.Twitch, media: Media, picker: Picker, folder: Path):
        self.site, self.media, self.picker, self.folder = site, media, picker, folder

    # ------------------------------------------------------------ watching
    def watch(self, conn: sqlite3.Connection, now: datetime, set_id: int | None = None) -> int:
        """Look for finished streams: in one set if the owner asked, else in every set that is switched on."""
        if accounts.is_paused(conn):
            if set_id is None:
                return 0
            raise accounts.NotAllowed("Everything is paused. Resume first.")
        found = 0
        for s in accounts.list_sets(conn):
            if s["id"] != set_id if set_id is not None else not s["on"]:
                continue
            for source in s["sources"]:
                problem = None
                try:
                    found += self._check(conn, s["id"], twitch.channel(source))
                except (ToolFailed, ValueError) as e:
                    problem = str(e)
                with conn:
                    conn.execute("INSERT INTO channel_checks VALUES (?, ?, ?) ON CONFLICT (channel) DO UPDATE "
                                 "SET at = excluded.at, problem = excluded.problem", (source, now.isoformat(), problem))
        return found

    def _check(self, conn: sqlite3.Connection, set_id: int, channel: str) -> int:
        known = {r["source"] for r in conn.execute("SELECT source FROM streams")}
        seen = [_video(r["source"]) for r in conn.execute("SELECT source FROM streams WHERE channel = ?", (channel,))]
        found = 0
        for v in self.site.recent(channel):  # Twitch numbers its streams in order
            if _source(v.video) in known or (seen and int(v.video) < min(seen)):
                continue
            state = "skipped" if found and not seen else "found"  # a new channel starts with its latest stream only
            if state == "found" and self.site.look(v.video).live:
                continue
            with conn:
                conn.execute("INSERT OR IGNORE INTO streams (set_id, channel, source, title, state) VALUES (?, ?, ?, ?, ?)",
                             (set_id, channel, _source(v.video), v.title, state))
            found += state == "found"
        return found

    # ------------------------------------------------------------ working through one stream
    def work(self, conn: sqlite3.Connection, now: datetime) -> bool:
        """Work through one stream. Returns whether there was one."""
        if accounts.is_paused(conn):
            return False
        with conn:
            s = conn.execute("UPDATE streams SET state = 'working', attempts = attempts + 1, note = 'Starting' WHERE id = ("
                             "SELECT id FROM streams WHERE state = 'found' AND (not_before IS NULL OR not_before <= ?) "
                             "ORDER BY attempts, id LIMIT 1) RETURNING *", (now.isoformat(),)).fetchone()
        if s is None:
            return False
        began, folder = time.monotonic(), self.folder / s["source"]
        try:
            note = self._find(conn, s, folder)
        except Exception as e:  # one bad stream must never stop the others
            why = str(e) if isinstance(e, ToolFailed) else f"Something unexpected went wrong ({type(e).__name__})."
            with conn:
                conn.execute("UPDATE streams SET state = ?, note = ?, not_before = ? WHERE id = ?",
                             ("failed" if s["attempts"] >= MAX_ATTEMPTS else "found", why,
                              (now + WAIT * s["attempts"]).isoformat(), s["id"]))
        else:
            with conn:
                conn.execute("UPDATE streams SET state = 'done', note = ?, took_s = ? WHERE id = ?",
                             (note, round(time.monotonic() - began), s["id"]))
        finally:
            shutil.rmtree(folder / "sound", ignore_errors=True)
        return True

    def _find(self, conn: sqlite3.Connection, s: sqlite3.Row, folder: Path) -> str | None:
        """Returns a note for the owner when there is nothing to suggest."""
        def step(text: str) -> None:
            with conn:
                conn.execute("UPDATE streams SET note = ? WHERE id = ?", (text, s["id"]))

        video = str(_video(s["source"]))
        step("Reading chat")
        stream = self.site.look(video)
        peaks = moments.find(self.site.chat(video, stream.seconds), stream.seconds)
        if not peaks:
            return "Chat had no big reactions in this stream."
        step(f"Fetching sound for {len(peaks)} moments")
        (folder / "sound").mkdir(parents=True, exist_ok=True)
        parts = [(folder / "sound" / f"{n}.wav", m.start) for n, m in enumerate(peaks)]
        with ThreadPoolExecutor(AT_ONCE) as pool:
            list(pool.map(lambda pm: self.media.sound(stream.sound, pm[1].start, pm[1].end, pm[0][0]), zip(parts, peaks)))
        step(f"Listening to {len(peaks)} moments")
        speech = self.media.speech(parts, [m.end - m.start for m in peaks])
        step("Claude is choosing")
        picks = [p for p in self.picker.pick(stream.title, s["channel"], peaks, speech, learning.history(conn, s["set_id"])) if not self._used(conn, s["source"], p)]
        if not picks:
            return "Nothing in this stream was good enough to suggest."
        step(f"Saving {len(picks)} previews")
        files = [folder / f"{int(p.start)}-{int(p.end)}.mp4" for p in picks]
        with ThreadPoolExecutor(AT_ONCE) as pool:
            list(pool.map(lambda pf: self.media.preview(stream.picture, pf[0].start, pf[0].end, pf[1]), zip(picks, files)))
        with conn:
            conn.execute("UPDATE streams SET title = ? WHERE id = ?", (stream.title, s["id"]))
            conn.executemany("INSERT INTO moments (stream_id, start_s, end_s, title, why, score, transcript, chat, path) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             [(s["id"], p.start, p.end, p.title, p.why, p.score, p.said, p.chat, str(f)) for p, f in zip(picks, files)])
        return None

    @staticmethod
    def _used(conn: sqlite3.Connection, source: str, p: Pick) -> bool:
        """Mostly the same moment as a clip that was already made from this stream."""
        for c in conn.execute("SELECT start_s, end_s FROM clips WHERE source = ?", (source,)):
            shared = min(p.end, c["end_s"]) - max(p.start, c["start_s"])
            if shared > MAX_OVERLAP * min(p.end - p.start, c["end_s"] - c["start_s"]):
                return True
        return False
