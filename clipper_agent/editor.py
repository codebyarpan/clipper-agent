"""Turns a moment the owner approved into a finished clip, checks it, and puts it in the queue for a last look."""
from __future__ import annotations

import json
import re
import sqlite3
import tempfile
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from . import accounts, checks, clips, framing
from .director import UNSURE, Director, Plan
from .media import Line, Media, Word
from .render import Cut, Made, Render, Voice
from .speaker import Speaker
from .tools import ToolFailed
from .twitch import Twitch

MAX_ATTEMPTS = 3
WAIT = timedelta(minutes=15)
LEAD, TAIL = 7, 6           # seconds fetched before and after the moment, for the narrator to speak over
BEFORE, AFTER = 0.15, 0.25  # a breath around each spoken line
STILLS = 4
SHORTEST_PART, MOST_PARTS = 1.5, 8  # when the layout changes during a moment


class CheckFailed(ToolFailed):
    """Trying again would give the same result."""


def recover(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("UPDATE moments SET edit = 'waiting', edit_note = NULL WHERE edit = 'working'")


def try_again(conn: sqlite3.Connection, moment_id: int) -> None:
    with conn:
        conn.execute("UPDATE moments SET edit = 'waiting', edit_tries = 0, edit_after = NULL, edit_note = NULL "
                     "WHERE id = ? AND edit = 'failed'", (moment_id,))


def leave_out(conn: sqlite3.Connection, moment_id: int) -> None:
    """Give up on a failed edit. A clip that was being made again stays as it was."""
    with conn:
        conn.execute("UPDATE moments SET edit = 'done', edit_note = NULL, plan = old_plan WHERE id = ? AND edit = 'failed' "
                     "AND clip_id IS NOT NULL", (moment_id,))
        conn.execute("UPDATE moments SET state = 'rejected', reject_reason = 'Could not be edited', edit = NULL WHERE id = ? "
                     "AND edit = 'failed'", (moment_id,))


def in_progress(conn: sqlite3.Connection) -> list[dict]:
    """Approved moments that are not finished clips yet."""
    return [dict(r) for r in conn.execute("SELECT id, title, edit, edit_note, edit_after, clip_id FROM moments "
                                          "WHERE edit IN ('waiting', 'working', 'failed') ORDER BY edit = 'working' DESC, score DESC, id")]


def words(conn: sqlite3.Connection, clip_id: int) -> Plan | None:
    """What is written and spoken in a clip that can be made again."""
    m = conn.execute("SELECT plan FROM moments WHERE clip_id = ? AND edit = 'done'", (clip_id,)).fetchone()
    return Plan.load(m["plan"]) if m else None


def change(conn: sqlite3.Connection, clip_id: int, title: str, opening: str, closing: str, whole: bool) -> None:
    """Use the owner's words, and make the video again from the footage that is already here."""
    m = conn.execute("SELECT m.id, m.plan FROM moments m JOIN clips c ON c.id = m.clip_id "
                     "WHERE c.id = ? AND c.state = 'waiting' AND m.edit = 'done'", (clip_id,)).fetchone()
    if m is None:
        raise clips.NotReady("This clip can't be made again.")
    title, opening, closing = (" ".join(x.split()) for x in (title, opening, closing))
    if not title:
        raise ValueError("The clip needs a title.")
    plan = replace(Plan.load(m["plan"]), title=title, opening=opening, closing=closing)
    if whole:
        plan = replace(plan, frame=framing.Frame((), True), scenes=())  # filled in once the size of the video is known
    with conn:
        conn.execute("UPDATE moments SET edit = 'waiting', edit_tries = 0, edit_after = NULL, edit_note = NULL, old_plan = plan, plan = ? "
                     "WHERE id = ?", (plan.dump(), m["id"]))


class Editor:
    def __init__(self, site: Twitch, media: Media, director: Director, speaker: Speaker, render: Render, folder: Path):
        self.site, self.media, self.director, self.speaker, self.render, self.folder = site, media, director, speaker, render, folder

    def work(self, conn: sqlite3.Connection, now: datetime) -> bool:
        """Edit one approved moment. Returns whether there was one."""
        self._tidy(conn)
        if accounts.is_paused(conn):
            return False
        with conn:
            m = conn.execute(
                "UPDATE moments SET edit = 'working', edit_tries = edit_tries + 1, edit_note = 'Starting' WHERE id = ("
                "SELECT id FROM moments WHERE edit = 'waiting' AND (edit_after IS NULL OR edit_after <= ?) "
                "ORDER BY edit_tries, score DESC, id LIMIT 1) RETURNING *", (now.isoformat(),)).fetchone()
        if m is None:
            return False
        try:
            self._edit(conn, m)
        except Exception as e:  # one bad clip must never stop the others
            known = isinstance(e, (ToolFailed, clips.Duplicate, clips.NotReady, ValueError))
            final = isinstance(e, (CheckFailed, clips.Duplicate, clips.NotReady)) or m["edit_tries"] >= MAX_ATTEMPTS
            with conn:
                conn.execute("UPDATE moments SET edit = ?, edit_note = ?, edit_after = ? WHERE id = ?",
                             ("failed" if final else "waiting",
                              str(e) if known else f"Something unexpected went wrong ({type(e).__name__}).",
                              (now + WAIT * m["edit_tries"]).isoformat(), m["id"]))
        return True

    def _raw(self, source: str, moment_id: int) -> Path:
        return self.folder / "streams" / source / f"raw-{moment_id}.mp4"

    def _tidy(self, conn: sqlite3.Connection) -> None:
        """The big fetched video goes once the owner has decided on the clip."""
        for r in conn.execute("SELECT m.id, s.source FROM moments m JOIN streams s ON s.id = m.stream_id "
                              "LEFT JOIN clips c ON c.id = m.clip_id WHERE (m.edit = 'done' AND c.state != 'waiting') "
                              "OR m.state = 'rejected'"):
            self._raw(r["source"], r["id"]).unlink(missing_ok=True)
            self._raw(r["source"], r["id"]).with_suffix(".json").unlink(missing_ok=True)

    def _edit(self, conn: sqlite3.Connection, m: sqlite3.Row) -> None:
        def step(text: str) -> None:
            with conn:
                conn.execute("UPDATE moments SET edit_note = ? WHERE id = ?", (text, m["id"]))

        s = conn.execute("SELECT * FROM streams WHERE id = ?", (m["stream_id"],)).fetchone()
        rules, raw = accounts.rules(conn, s["set_id"]), self._raw(s["source"], m["id"])
        first = max(0, m["start_s"] - LEAD)
        opens, closes = m["start_s"] - first, m["end_s"] - first  # the moment inside the fetched video
        if not raw.is_file():
            step("Fetching the video")
            raw.parent.mkdir(parents=True, exist_ok=True)
            part = raw.with_name(f"part-{m['id']}.mp4")
            self.media.section(self.site.look(s["source"].removeprefix("twitchvod-v")).best, first, m["end_s"] + TAIL, part)
            part.replace(raw)
        width, height = self.media.shape(raw)
        there = self.media.length(raw)  # less than asked for when the stream ends here
        closes = min(closes, there)
        step("Listening")
        said = [x for x in self._heard(raw, min(closes + TAIL, there)) if x.end > opens and x.start < closes]
        with tempfile.TemporaryDirectory() as t:
            folder = Path(t)
            if m["plan"]:
                plan = Plan.load(m["plan"])
                if not plan.frame.boxes:
                    plan = replace(plan, frame=framing.whole(width, height, sure=True), notes=[], steady=(True, True))
            else:
                step("Claude is choosing the framing and words")
                gap = (closes - opens) / STILLS
                times = [max(0, opens - 3), *(opens + gap * (n + 0.5) for n in range(STILLS)), closes + 3]
                times = [min(t, there - 0.3) for t in times]
                stills = self.media.stills(raw, times, folder)
                plan = self.director.direct(m["title"], s["channel"], m["why"], said, stills, width, height, rules["voice"])
                plan = self._parts(raw, plan, there, folder, width, height)
                plan = replace(plan, caption=self._tagged(plan.caption, rules["tags"]))
            with conn:
                conn.execute("UPDATE moments SET plan = ? WHERE id = ?", (plan.dump(), m["id"]))
            step("Recording the narration")
            cut, voices = self._narrate(plan, opens, closes, there, rules["longest"], folder)
            cut = self._held(plan, cut)
            words = [Word(round(w.start - cut.start, 2), round(w.end - cut.start, 2), w.text) for x in said for w in x.words
                     if w.start >= opens - 0.2 and w.end <= closes + 0.3]
            step("Making the clip")
            to = self._free(m["id"])
            made = self.render.render(raw, cut, words, plan, voices, to)
        try:
            text = " ".join(x.text for x in said)
            self._check(made)
            self._queue(conn, m, s, plan, text, to, plan.notes + self._remarks(made, cut, plan, text, rules))
        except Exception:
            to.unlink(missing_ok=True)
            raise

    def _heard(self, raw: Path, length: float) -> list[Line]:
        """What is said, with the time of each word. Kept beside the video, so making it again is quick."""
        kept = raw.with_suffix(".json")
        if kept.is_file():
            return [Line(a, b, t, tuple(Word(*w) for w in ws)) for a, b, t, ws in json.loads(kept.read_text(encoding="utf-8"))]
        with tempfile.TemporaryDirectory() as t:
            self.media.sound(str(raw), 0, length, Path(t) / "sound.wav")
            [lines] = self.media.speech([(Path(t) / "sound.wav", 0)], [length])
        kept.write_text(json.dumps([[x.start, x.end, x.text, [[w.start, w.end, w.text] for w in x.words]] for x in lines]), encoding="utf-8")
        return lines

    def _narrate(self, plan: Plan, opens: float, closes: float, there: float, longest: int, folder: Path) -> tuple[Cut, list[Voice]]:
        """Room for each spoken line is made before and after the moment. A line without room is left out."""
        lines = [x for x in (plan.opening, plan.closing) if x]
        spoken = dict(zip(lines, self.speaker.speak(lines, folder)))
        start, end, voices = opens, closes, []
        if plan.opening:
            path, seconds = spoken[plan.opening]
            need = BEFORE + seconds + AFTER
            if need <= opens and closes - opens + need <= longest:
                start = opens - need
                voices.append(Voice(path, BEFORE, seconds, plan.opening))
        if plan.closing:
            path, seconds = spoken[plan.closing]
            need = AFTER + seconds + AFTER
            if closes + need <= there and closes - start + need <= longest:
                end = closes + need
                voices.append(Voice(path, closes - start + AFTER, seconds, plan.closing))
        return Cut(start, end, opens - start, closes - start), voices

    def _parts(self, raw: Path, plan: Plan, there: float, folder: Path, width: int, height: int) -> Plan:
        """Separate boxes can move during a moment. Then every part gets its own framing."""
        if len(plan.frame.boxes) == 1:
            return plan  # one camera: a swing of the camera is not a change of layout
        starts = [0.0]
        for t in self.media.jumps(raw, 0, there):
            if t - starts[-1] >= SHORTEST_PART:
                starts.append(t)
            elif len(starts) > 1:
                starts[-1] = t  # still changing
        if there - starts[-1] < SHORTEST_PART:
            starts.pop()
        if not 2 <= len(starts) <= MOST_PARTS:
            return plan
        times = [a + (b - a) * share for a, b in zip(starts, [*starts[1:], there]) for share in (0.3, 0.7)]
        frames = self.director.reframe(self.media.stills(raw, times, folder), len(starts), width, height)
        scenes = [(starts[0], frames[0])]
        for at, f in zip(starts[1:], frames[1:]):
            if not framing.same(scenes[-1][1], f, width):
                scenes.append((at, f))
        notes = [n for n in plan.notes if n != UNSURE]
        return replace(plan, frame=frames[0], scenes=tuple(scenes) if len(scenes) > 1 else (), steady=(True, True),
                       notes=notes if all(f.sure for f in frames) else [UNSURE, *notes])

    @staticmethod
    def _held(plan: Plan, cut: Cut) -> Cut:
        """Where the framing does not fit just before or after the moment, keep the nearest good picture."""
        if len(plan.frame.boxes) == 1:
            return cut
        return replace(cut, good_from=0 if plan.steady[0] else cut.quiet_until, good_until=None if plan.steady[1] else cut.quiet_from)

    def _free(self, moment_id: int) -> Path:
        folder, n = self.folder / "clips", 1
        folder.mkdir(parents=True, exist_ok=True)
        while (to := folder / f"{moment_id}-{n}.mp4").exists():
            n += 1
        return to

    @staticmethod
    def _tagged(caption: str, tags: str) -> str:
        have = caption.lower().split()
        return " ".join([caption, *(t for t in tags.split() if t.lower() not in have)]).strip()

    @staticmethod
    def _check(made: Made) -> None:
        if (made.width, made.height) != (framing.WIDE, framing.TALL):
            raise CheckFailed("The video did not come out upright.")
        if not clips.MIN_SECONDS <= made.seconds <= clips.MAX_SECONDS + 0.5:
            raise CheckFailed(f"The video is {made.seconds:.0f} seconds long. It must be {clips.MIN_SECONDS} to {clips.MAX_SECONDS}.")
        if made.loudness is None or made.loudness < -45:
            raise CheckFailed("The video has no sound.")
        if made.black >= 2:
            raise CheckFailed(f"The picture is black for {made.black:.0f} seconds.")

    @staticmethod
    def _remarks(made: Made, cut: Cut, plan: Plan, said: str, rules: dict) -> list[str]:
        """Things only the owner can judge."""
        out = []
        if made.seconds > rules["longest"] + 0.5:
            out.append(f"Longer than the {rules['longest']} seconds this campaign allows.")
        text = " ".join((plan.title, plan.opening, plan.closing, plan.caption, said))
        found = [w for w in (x.strip() for x in rules["avoid"].split(",")) if w and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.I)]
        if found:
            out.append(f"Mentions something this campaign avoids: {', '.join(found)}.")
        meant = min(cut.good_from, cut.quiet_until)  # held on purpose while the narrator speaks
        if cut.good_until is not None:
            meant += cut.end - cut.start - max(cut.good_until, cut.quiet_from)
        if made.frozen - meant >= 4:
            out.append(f"The picture stands still for {made.frozen - meant:.0f} seconds.")
        return out

    def _queue(self, conn: sqlite3.Connection, m: sqlite3.Row, s: sqlite3.Row, plan: Plan, said: str, to: Path, notes: list[str]) -> None:
        if checks.flags(" ".join((plan.title, plan.opening, plan.closing, plan.caption))):
            notes = [*notes, "The title, caption or narration contains a slur."]
        if m["clip_id"]:
            old = clips.replace_video(conn, m["clip_id"], to, plan.title, notes)
            clip_id = m["clip_id"]
            if old != to and old.parent == to.parent:  # only ever a file made here
                old.unlink(missing_ok=True)
        else:
            clip_id = clips.add(conn, clips.NewClip(s["set_id"], s["source"], m["start_s"], m["end_s"], to, plan.title,
                                                    plan.caption, said, notes))
        with conn:
            conn.execute("UPDATE moments SET edit = 'done', edit_note = NULL, clip_id = ? WHERE id = ?", (clip_id, m["id"]))
