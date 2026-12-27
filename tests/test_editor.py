import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from clipper_agent import accounts, clips, editor, finder
from clipper_agent.director import UNSURE, Plan
from clipper_agent.framing import Box, Frame
from clipper_agent.media import Line, Word
from clipper_agent.render import Made
from clipper_agent.tools import ToolFailed
from clipper_agent.twitch import Stream

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
FRAME = Frame((Box(0, 0, 960, 1080, 5, 5), Box(960, 0, 960, 1080, 5, 5)), True)
OTHER = Frame((Box(0, 0, 1920, 1080, 5, 5),), True)


class Stand:
    """Stands in for Twitch, ffmpeg, the voice and Claude."""
    def __init__(self):
        self.calls, self.broken, self.plan = [], {}, Plan(FRAME, "New title", "Before it.", "After it.", "A line #irl", [])
        self.voice, self.made, self.size, self.changes = [2.0, 3.0], {}, (1920, 1080), []
        self.lasts, self.scenes = 43.0, []

    def _step(self, name, *what):
        self.calls.append((name, *what))
        if self.broken.get(name, 0):
            self.broken[name] -= 1
            raise ToolFailed(f"{name} broke")

    def look(self, video):
        self._step("look", video)
        return Stream("S", 3600, False, "https://v/a", "https://v/p", "https://v/best")

    def section(self, address, start, end, to):
        self._step("section", address, start, end)
        to.write_bytes(b"raw")

    def length(self, path):
        return self.lasts

    def shape(self, path):
        return self.size

    def jumps(self, path, start, end):
        self._step("jumps", start, end)
        return [t for t in self.changes if start <= t <= end]

    def sound(self, address, start, end, to):
        to.write_bytes(b"wav")

    def stills(self, path, times, folder):
        self.times = times
        return [folder / "still.jpg" for _ in times]

    def speech(self, parts, lengths):
        self._step("speech")
        return [[Line(1, 2, "early", (Word(1, 2, "early"),)), Line(8, 10, "the moment", (Word(8, 9, "the"), Word(9, 10, "moment"))),
                 Line(40, 41, "late", (Word(40, 41, "late"),))]]

    def direct(self, title, channel, why, said, frames, width, height, voice):
        self._step("direct", [x.text for x in said], voice)
        return self.plan if voice else Plan(FRAME, "New title", "", "", "A line #irl", [])

    def reframe(self, pictures, count, width, height):
        self._step("reframe", count)
        return self.scenes

    def speak(self, lines, folder):
        self._step("speak", *lines)
        return [(folder / f"{n}.wav", self.voice[n]) for n in range(len(lines))]

    def render(self, raw, cut, words, plan, voices, to):
        self._step("render", cut, words, plan, voices)
        to.write_bytes(f"video {len(self.calls)}".encode())
        return Made(**{"seconds": cut.end - cut.start, "width": 1080, "height": 1920, "loudness": -14.0, "black": 0.0, "frozen": 0.0, **self.made})


@pytest.fixture
def stand():
    return Stand()


@pytest.fixture
def edit(stand, tmp_path):
    return editor.Editor(stand, stand, stand, stand, stand, tmp_path)


@pytest.fixture
def moment(conn):
    s = accounts.add_set(conn, "A", ["twitch.tv/a"], {})
    conn.execute("INSERT INTO streams (id, set_id, channel, source, title, state) VALUES (1, ?, 'twitch.tv/a', 'twitchvod-v3', 'S', 'done')", (s,))
    conn.execute("INSERT INTO moments (id, stream_id, start_s, end_s, title, why, score, transcript, chat, path) "
                 "VALUES (5, 1, 100, 130, 'Old', 'Funny', 80, 'x', 'lol', '/none.mp4')")
    conn.commit()
    return 5


def row(conn, what="edit, edit_note, edit_tries, clip_id"):
    return dict(conn.execute(f"SELECT {what} FROM moments WHERE id = 5").fetchone())


def test_nothing_is_edited_before_it_is_approved(conn, edit, moment, stand):
    assert edit.work(conn, NOW) is False and stand.calls == []


def test_an_approved_moment_becomes_a_clip_to_approve(conn, edit, moment, stand):
    finder.approve(conn, moment)
    assert edit.work(conn, NOW) is True
    [c] = clips.waiting(conn)
    assert (c["title"], c["caption"], c["source"], c["start_s"], c["end_s"], c["transcript"]) == (
        "New title", "A line #irl", "twitchvod-v3", 100, 130, "the moment")
    assert Path(c["path"]).is_file() and row(conn)["edit"] == "done" and row(conn)["clip_id"] == c["id"]
    assert ("section", "https://v/best", 93, 136) in stand.calls  # a little extra on both sides for the narration
    assert ("direct", ["the moment"], True) in stand.calls
    assert len(stand.times) == 6 and stand.times[0] < 7 and stand.times[-1] > 37  # looks at both sides too


def test_the_narration_plays_beside_the_moment_and_never_over_it(conn, edit, moment, stand):
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [(_, cut, words, _, voices)] = [c for c in stand.calls if c[0] == "render"]
    opens, closes = 100 - 93 - cut.start, 130 - 93 - cut.start  # the moment inside the finished clip
    assert voices[0].start + 2.0 <= opens and voices[1].start >= closes and voices[1].start + 3.0 <= cut.end - cut.start
    assert [w.text for w in words] == ["the", "moment"] and words[0].start == pytest.approx(8 - cut.start)
    assert cut.quiet_until == pytest.approx(opens) and cut.quiet_from == pytest.approx(closes)


def test_each_part_gets_its_own_framing_when_the_layout_changes(conn, edit, moment, stand):
    stand.changes = [20.0, 20.4, 35.0, 42.5]  # a change can take a moment, and the last one is too near the end to matter
    stand.scenes = [FRAME, OTHER, FRAME]
    stand.plan = replace(stand.plan, steady=(True, False), notes=[UNSURE, "Mind this"])
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [(_, cut, _, plan, _)] = [c for c in stand.calls if c[0] == "render"]
    assert plan.scenes == ((0, FRAME), (20.4, OTHER), (35.0, FRAME))
    assert (cut.good_from, cut.good_until) == (0, None)  # nothing has to be held
    assert clips.waiting(conn)[0]["notes"] == ["Mind this"]
    assert ("reframe", 3) in stand.calls and len(stand.times) == 6 and 20.4 < stand.times[2] < stand.times[3] < 35


def test_a_part_with_the_same_framing_is_not_a_new_part(conn, edit, moment, stand):
    nearly = Frame(tuple(replace(b, x=b.x + 4) for b in FRAME.boxes), True)
    stand.changes, stand.scenes = [20.0], [FRAME, nearly]
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [(_, _, _, plan, _)] = [c for c in stand.calls if c[0] == "render"]
    assert plan.scenes == () and plan.frame == FRAME


def test_an_unsure_part_is_pointed_out(conn, edit, moment, stand):
    stand.changes, stand.scenes = [20.0], [FRAME, replace(OTHER, sure=False)]
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    assert clips.waiting(conn)[0]["notes"] == [UNSURE]


def test_a_layout_that_differs_without_a_clear_change_is_held_at_the_edge(conn, edit, moment, stand):
    stand.plan = replace(stand.plan, steady=(False, False))
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [(_, cut, _, _, _)] = [c for c in stand.calls if c[0] == "render"]
    assert (cut.good_from, cut.good_until) == (cut.quiet_until, cut.quiet_from)


def test_a_moving_camera_is_never_held(conn, edit, moment, stand):
    stand.plan, stand.changes = replace(stand.plan, frame=Frame(FRAME.boxes[:1], True), steady=(False, False)), [35.0]
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [(_, cut, _, _, _)] = [c for c in stand.calls if c[0] == "render"]
    assert (cut.good_from, cut.good_until) == (0, None)


@pytest.mark.parametrize("frozen, told", [(5.0, False), (12.0, True)])
def test_a_picture_held_for_the_narrator_is_not_a_warning(conn, edit, moment, stand, frozen, told):
    stand.plan, stand.made = replace(stand.plan, steady=(True, False)), {"frozen": frozen}
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    assert bool(clips.waiting(conn)[0]["notes"]) is told


def test_narration_is_dropped_before_a_clip_gets_too_long(conn, edit, moment, stand):
    conn.execute("UPDATE moments SET end_s = 186")
    conn.commit()
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [(_, cut, _, _, voices)] = [c for c in stand.calls if c[0] == "render"]
    assert [v.text for v in voices] == ["Before it."] and cut.end - cut.start <= 90


def test_no_opening_line_when_the_moment_starts_the_stream(conn, edit, moment, stand):
    conn.execute("UPDATE moments SET start_s = 1, end_s = 31")
    conn.commit()
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [(_, cut, _, _, voices)] = [c for c in stand.calls if c[0] == "render"]
    assert [v.text for v in voices] == ["After it."] and cut.start >= 0


@pytest.mark.parametrize("lasts, closing", [(38.0, False), (36.0, False), (41.0, True)])
def test_a_moment_at_the_end_of_the_stream_uses_only_the_video_there_is(conn, edit, moment, stand, lasts, closing):
    stand.lasts = lasts
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [(_, cut, _, _, voices)] = [c for c in stand.calls if c[0] == "render"]
    assert cut.end <= lasts and max(stand.times) < lasts and ("After it." in [v.text for v in voices]) is closing


def test_the_campaigns_rules_are_followed(conn, edit, moment, stand):
    s = accounts.list_sets(conn)[0]["id"]
    accounts.set_rules(conn, s, tags="#Tag, #irl  @them", voice=False, longest=20, avoid="moment, politics")
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [c] = clips.waiting(conn)
    assert c["caption"] == "A line #irl #Tag @them"
    assert not any(x[0] == "speak" and len(x) > 1 for x in stand.calls)
    assert len(c["notes"]) == 2 and "20 seconds" in c["notes"][0] and "moment" in c["notes"][1]


@pytest.mark.parametrize("made, says", [({"loudness": None}, "sound"), ({"loudness": -60.0}, "sound"), ({"black": 3.0}, "black"),
                                        ({"width": 1920, "height": 1080}, "upright"), ({"seconds": 1.0}, "seconds long")])
def test_a_broken_video_never_reaches_the_queue(conn, edit, moment, stand, made, says):
    stand.made = made
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    assert clips.waiting(conn) == [] and row(conn)["edit"] == "failed" and says in row(conn)["edit_note"]


def test_a_frozen_picture_is_pointed_out(conn, edit, moment, stand):
    stand.made = {"frozen": 6.0}
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    assert "still for 6 seconds" in clips.waiting(conn)[0]["notes"][0]


def test_a_failing_step_is_tried_three_times_then_shown(conn, edit, moment, stand):
    finder.approve(conn, moment)
    stand.broken = {"direct": 3}
    for n in range(3):
        assert edit.work(conn, NOW + timedelta(hours=n))
        assert edit.work(conn, NOW + timedelta(hours=n)) is False  # it waits before the next try
    assert row(conn) == {"edit": "failed", "edit_note": "direct broke", "edit_tries": 3, "clip_id": None}
    editor.try_again(conn, moment)
    edit.work(conn, NOW + timedelta(hours=5))
    assert len(clips.waiting(conn)) == 1
    assert len([c for c in stand.calls if c[0] == "section"]) == 1  # the video is not fetched again


def test_a_moment_that_is_already_a_clip_stops_with_the_reason(conn, edit, moment, stand, video):
    clips.add(conn, clips.NewClip(1, "twitchvod-v3", 101, 129, video, "Same"))
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    assert row(conn)["edit"] == "failed" and "same moment" in row(conn)["edit_note"]


def test_nothing_is_edited_while_paused_and_a_cut_off_edit_starts_over(conn, edit, moment, stand):
    finder.approve(conn, moment)
    accounts.pause_all(conn)
    assert edit.work(conn, NOW) is False
    accounts.resume_all(conn)
    conn.execute("UPDATE moments SET edit = 'working'")
    conn.commit()
    editor.recover(conn)
    assert edit.work(conn, NOW) is True


def test_the_owner_can_change_the_words_and_framing_and_have_it_made_again(conn, edit, moment, stand):
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [before] = clips.waiting(conn)
    conn.execute("UPDATE moments SET plan = ?", (replace(stand.plan, scenes=((0, FRAME), (9, OTHER))).dump(),))
    conn.commit()
    editor.change(conn, before["id"], title="Mine", opening="", closing="After it.", whole=True)
    assert clips.waiting(conn) == []  # hidden until the new one is ready
    edit.work(conn, NOW)
    [after] = clips.waiting(conn)
    assert (after["id"], after["title"], after["caption"]) == (before["id"], "Mine", before["caption"])
    assert after["path"] != before["path"] and not Path(before["path"]).exists()
    (_, _, _, plan, voices) = [c for c in stand.calls if c[0] == "render"][-1]
    assert len(plan.frame.boxes) == 1 and plan.scenes == () and [v.text for v in voices] == ["After it."]
    assert len([c for c in stand.calls if c[0] in ("section", "direct", "speech")]) == 3


def test_a_decided_clip_cannot_be_made_again(conn, edit, moment):
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    [c] = clips.waiting(conn)
    clips.approve(conn, c["id"])
    with pytest.raises(clips.NotReady):
        editor.change(conn, c["id"], title="Mine", opening="", closing="", whole=False)


def test_the_big_video_is_removed_once_the_owner_has_decided(conn, edit, moment, tmp_path):
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    assert list(tmp_path.glob("streams/*/raw-5*"))
    clips.reject(conn, clips.waiting(conn)[0]["id"], "no")
    edit.work(conn, NOW)
    assert not list(tmp_path.glob("streams/*/raw-5*"))


def test_the_plan_is_kept(conn, edit, moment):
    finder.approve(conn, moment)
    edit.work(conn, NOW)
    assert json.loads(row(conn, "plan")["plan"])["title"] == "New title"
