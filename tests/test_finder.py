from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from clipper_agent import accounts, clips, finder
from clipper_agent.media import Line
from clipper_agent.picker import Pick
from clipper_agent.tools import ToolFailed
from clipper_agent.twitch import Listed, Stream

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
CHAT = sorted([(t, "hi") for t in range(0, 3600, 2)] + [(1800 + n % 8, "LMFAO") for n in range(60)])


class Stand:
    """Stands in for Twitch, the sound tools and Claude."""
    def __init__(self):
        self.listed = {"twitch.tv/a": [Listed("3", "Newest", 3600), Listed("2", "Older", 3600), Listed("1", "Oldest", 3600)]}
        self.live, self.broken, self.said, self.fetched = set(), {}, CHAT, []
        self.picks = [Pick(1760, 1800, "Best", "Funny", 90, "What a slip", "lmfao x60"), Pick(1730, 1755, "Next", "Also funny", 60, "Hm", "lol x9")]

    def _maybe_break(self, step):
        if self.broken.get(step, 0):
            self.broken[step] -= 1
            raise ToolFailed(f"{step} broke")

    def recent(self, name, count=5):
        self._maybe_break("list")
        return self.listed.get(name, [])

    def look(self, video):
        self._maybe_break("look")
        return Stream(f"Stream {video}", 3600, video in self.live, "https://v/a", "https://v/p")

    def chat(self, video, seconds):
        self._maybe_break("chat")
        return self.said

    def sound(self, address, start, end, to):
        self.fetched.append((address, start, end))
        to.write_bytes(b"sound")

    def speech(self, parts, lengths):
        self._maybe_break("speech")
        assert all(p.is_file() for p, _ in parts)
        return [[Line(offset, offset + 5, "words")] for _, offset in parts]

    def pick(self, title, channel, moments, speech, history):
        self.history = history
        self._maybe_break("claude")
        return self.picks

    def preview(self, address, start, end, to):
        self._maybe_break("preview")
        to.write_bytes(b"video")


@pytest.fixture
def stand():
    return Stand()


@pytest.fixture
def find(stand, tmp_path):
    return finder.Finder(stand, stand, stand, tmp_path / "streams")


@pytest.fixture
def on(conn):
    s = accounts.add_set(conn, "A", ["twitch.tv/a"], {"youtube": "a"}, "Campaign")
    accounts.switch_on(conn, s)
    return s


def states(conn):
    return {r["source"]: r["state"] for r in conn.execute("SELECT source, state FROM streams")}


def test_a_new_channel_starts_with_its_latest_finished_stream_only(conn, find, stand, on):
    stand.live = {"3"}
    find.watch(conn, NOW)
    assert states(conn) == {"twitchvod-v2": "found", "twitchvod-v1": "skipped"}
    stand.live = set()  # the live one has ended, and a newer one has appeared
    stand.listed["twitch.tv/a"].insert(0, Listed("4", "Next day", 3600))
    find.watch(conn, NOW)
    find.watch(conn, NOW)
    assert states(conn) == {"twitchvod-v4": "found", "twitchvod-v3": "found", "twitchvod-v2": "found", "twitchvod-v1": "skipped"}


def test_an_old_stream_that_shows_up_again_is_not_new(conn, find, stand, on):
    stand.listed["twitch.tv/a"] = [Listed("30", "Now", 3600), Listed("20", "Before", 3600)]
    find.watch(conn, NOW)
    stand.listed["twitch.tv/a"] = [Listed("20", "Before", 3600), Listed("10", "Long ago", 3600)]  # the newest was deleted
    find.watch(conn, NOW)
    assert states(conn) == {"twitchvod-v30": "found", "twitchvod-v20": "skipped"}


def test_only_switched_on_sets_are_watched_by_themselves(conn, find, on):
    accounts.switch_off(conn, on)
    find.watch(conn, NOW)
    assert states(conn) == {}
    find.watch(conn, NOW, on)  # the owner pressed the button for this set
    assert states(conn)["twitchvod-v3"] == "found"


def test_nothing_is_looked_for_or_worked_on_while_paused(conn, find, on):
    find.watch(conn, NOW)
    accounts.pause_all(conn)
    stand_states = states(conn)
    with pytest.raises(accounts.NotAllowed, match="paused"):
        find.watch(conn, NOW, on)
    find.watch(conn, NOW)
    assert find.work(conn, NOW) is False and states(conn) == stand_states


def test_one_channel_that_fails_does_not_stop_the_others(conn, find, stand, on):
    b = accounts.add_set(conn, "B", ["youtube.com/@b", "twitch.tv/b"], {"youtube": "b"}, "Campaign")
    accounts.switch_on(conn, b)
    stand.listed["twitch.tv/b"] = [Listed("9", "B", 3600)]
    stand.broken = {"list": 1}
    find.watch(conn, NOW)
    assert states(conn) == {"twitchvod-v9": "found"}
    checked = {r["channel"]: r["problem"] for r in conn.execute("SELECT * FROM channel_checks")}
    assert checked["twitch.tv/a"] == "list broke" and checked["twitch.tv/b"] is None and "Twitch" in checked["youtube.com/@b"]
    find.watch(conn, NOW)
    assert conn.execute("SELECT problem FROM channel_checks WHERE channel = 'twitch.tv/a'").fetchone()[0] is None


def test_a_stream_becomes_ranked_suggestions(conn, find, stand, on, tmp_path):
    find.watch(conn, NOW)
    assert find.work(conn, NOW) is True
    first, second = finder.suggested(conn)
    assert (first["title"], first["score"], first["set_name"], first["transcript"]) == ("Best", 90, "A", "What a slip")
    assert (first["start_s"], first["end_s"], first["stream_title"]) == (1760, 1800, "Stream 3")
    assert Path(first["path"]).read_bytes() == b"video" and second["title"] == "Next"
    [(address, start, end)] = stand.fetched  # only the part around the flood was fetched, not the whole stream
    assert address == "https://v/a" and end - start < 180
    assert not list(tmp_path.glob("streams/**/*.wav"))
    s = dict(conn.execute("SELECT * FROM streams WHERE state = 'done'").fetchone())
    assert s["took_s"] is not None and s["note"] is None
    assert find.work(conn, NOW) is False


def test_nothing_is_ever_suggested_twice(conn, find, stand, on, tmp_path, video):
    clips.add(conn, clips.NewClip(on, "twitchvod-v3", 1765, 1800, video, "Already made"))
    find.watch(conn, NOW)
    find.work(conn, NOW)
    assert [m["title"] for m in finder.suggested(conn)] == ["Next"]


def test_a_stream_without_big_reactions_says_so(conn, find, stand, on):
    stand.said = [(1, "hi")]
    find.watch(conn, NOW)
    find.work(conn, NOW)
    s = conn.execute("SELECT state, note FROM streams WHERE source = 'twitchvod-v3'").fetchone()
    assert s["state"] == "done" and "no big reactions" in s["note"].lower() and stand.fetched == []


def test_a_failing_step_is_tried_three_times_then_shown(conn, find, stand, on):
    find.watch(conn, NOW)
    stand.broken = {"claude": 3}
    for n in range(3):
        find.work(conn, NOW + timedelta(hours=n))
    s = conn.execute("SELECT id, state, note, attempts FROM streams WHERE source = 'twitchvod-v3'").fetchone()
    assert (s["state"], s["note"], s["attempts"]) == ("failed", "claude broke", 3)
    assert find.work(conn, NOW + timedelta(hours=9)) is False
    finder.try_again(conn, s["id"])
    find.work(conn, NOW + timedelta(hours=9))
    assert len(finder.suggested(conn)) == 2


def test_a_failed_try_waits_a_little_and_lets_other_streams_go_first(conn, find, stand, on):
    stand.listed["twitch.tv/a"] = [Listed("1", "One", 3600)]
    find.watch(conn, NOW)
    stand.broken = {"chat": 1}
    find.work(conn, NOW)
    assert find.work(conn, NOW + timedelta(minutes=1)) is False
    stand.listed["twitch.tv/a"].insert(0, Listed("2", "Two", 3600))
    find.watch(conn, NOW)
    find.work(conn, NOW + timedelta(hours=1))
    assert states(conn) == {"twitchvod-v1": "found", "twitchvod-v2": "done"}


def test_a_surprise_inside_a_step_does_not_leave_the_stream_stuck(conn, find, stand, on):
    find.watch(conn, NOW)
    stand.picks = None
    find.work(conn, NOW)
    s = conn.execute("SELECT state, note FROM streams WHERE source = 'twitchvod-v3'").fetchone()
    assert s["state"] == "found" and "TypeError" in s["note"]


def test_a_broken_try_leaves_no_half_finished_suggestions(conn, find, stand, on):
    find.watch(conn, NOW)
    stand.broken = {"preview": 1}
    find.work(conn, NOW)
    assert finder.suggested(conn) == []


def test_work_cut_off_by_closing_clipper_starts_over(conn, find, on):
    find.watch(conn, NOW)
    conn.execute("UPDATE streams SET state = 'working' WHERE source = 'twitchvod-v3'")
    conn.commit()
    finder.recover(conn)
    assert states(conn)["twitchvod-v3"] == "found"


def test_approve_keeps_a_moment_and_reject_removes_its_preview(conn, find, on):
    find.watch(conn, NOW)
    find.work(conn, NOW)
    first, second = finder.suggested(conn)
    finder.approve(conn, first["id"])
    finder.reject(conn, second["id"], "Not funny")
    assert finder.suggested(conn) == []
    assert Path(first["path"]).is_file() and not Path(second["path"]).exists()
    rows = {r["id"]: (r["state"], r["reject_reason"]) for r in conn.execute("SELECT * FROM moments")}
    assert rows == {first["id"]: ("approved", None), second["id"]: ("rejected", "Not funny")}
    finder.approve(conn, second["id"])  # an old tab can't bring it back
    assert conn.execute("SELECT state FROM moments WHERE id = ?", (second["id"],)).fetchone()[0] == "rejected"


def test_speech_with_a_slur_is_flagged(conn, find, stand, on):
    stand.picks = [Pick(1760, 1800, "T", "W", 50, "you retard", "lol")]
    find.watch(conn, NOW)
    find.work(conn, NOW)
    assert finder.suggested(conn)[0]["flags"] == ["slur"]


def test_claude_hears_what_the_owner_turned_down_before(conn, on, find, stand, tmp_path):
    f = tmp_path / "old.mp4"
    f.write_bytes(b"old")
    clips.reject(conn, clips.add(conn, clips.NewClip(on, "old", 0, 30, f, "A kiss")), "too weird")
    find.watch(conn, NOW)
    find.work(conn, NOW)
    assert "too weird" in stand.history
