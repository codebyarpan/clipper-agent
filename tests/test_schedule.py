from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from clipper_agent import accounts, clips, schedule

NEW_YORK = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def build(conn, tmp_path):
    """build(sets, clips_each) makes switched-on sets with approved clips."""
    count = iter(range(10_000))

    def add_clip(set_id):
        n = next(count)
        f = tmp_path / f"{n}.mp4"
        f.write_bytes(f"video {n}".encode())
        i = clips.add(conn, clips.NewClip(set_id, f"stream{n}", 0, 30, f, f"Title {n}"))
        clips.approve(conn, i)
        return i

    def _build(sets, clips_each, on=True):
        accounts.allow_sets(conn, 10)
        made = []
        for n in range(sets):
            s = accounts.add_set(conn, f"Set {n}", [f"s{n}"], {p: f"{p}{n}" for p in accounts.PLATFORMS}, "Campaign")
            if on:
                accounts.switch_on(conn, s)
            made.append(s)
            for _ in range(clips_each):
                add_clip(s)
        return made
    return _build


def posts(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM posts ORDER BY at, id")]


def ny(post):
    return datetime.fromisoformat(post["at"]).astimezone(NEW_YORK)


def test_approved_clip_gets_one_time_on_each_platform(conn, build):
    build(1, 1)
    assert schedule.plan(conn, NOW) == 3
    made = posts(conn)
    assert {p["platform"] for p in made} == set(accounts.PLATFORMS)
    assert {ny(p).strftime("%Y-%m-%d %H:%M") for p in made} == {"2026-12-28 19:30"}


def test_a_waiting_clip_gets_no_time(conn, build, tmp_path):
    [s] = build(1, 0)
    f = tmp_path / "w.mp4"
    f.write_bytes(b"w")
    clips.add(conn, clips.NewClip(s, "x", 0, 30, f, "Waiting"))
    assert schedule.plan(conn, NOW) == 0


def test_planning_twice_adds_nothing(conn, build):
    build(2, 2)
    assert schedule.plan(conn, NOW) == 12
    assert schedule.plan(conn, NOW) == 0


def test_one_clip_a_day_per_account(conn, build):
    build(1, 5)
    schedule.plan(conn, NOW)
    per_day = Counter((p["account_id"], ny(p).date()) for p in posts(conn))
    assert set(per_day.values()) == {1}
    assert len({ny(p).date() for p in posts(conn)}) == 5


def test_too_close_to_todays_time_means_tomorrow(conn, build):
    build(1, 1)
    schedule.plan(conn, datetime(2026, 12, 28, 19, 10, tzinfo=NEW_YORK))
    assert {ny(p).date().isoformat() for p in posts(conn)} == {"2026-12-29"}


def test_ten_sets_for_a_week_have_no_clashes_or_repeats(conn, build):
    build(10, 7)
    assert schedule.plan(conn, NOW) == 210
    made = posts(conn)
    assert max(Counter((p["platform"], p["at"]) for p in made).values()) == 1
    assert max(Counter((p["platform"], p["clip_id"]) for p in made).values()) == 1
    assert max(Counter((p["account_id"], ny(p).date()) for p in made).values()) == 1
    assert len({ny(p).date() for p in made}) == 7
    assert {ny(p).strftime("%H:%M") for p in made} == {
        "19:30", "19:40", "19:50", "20:00", "20:10", "20:20", "20:30", "20:40", "20:50", "21:00"}


def test_switched_off_sets_get_no_times_and_post_nothing(conn, build):
    [s] = build(1, 1, on=False)
    assert schedule.plan(conn, NOW) == 0
    accounts.switch_on(conn, s)
    schedule.plan(conn, NOW)
    accounts.switch_off(conn, s)
    at = datetime.fromisoformat(posts(conn)[0]["at"])
    assert schedule.due(conn, at) == []


def test_time_stays_the_same_in_new_york_when_clocks_change(conn, build):
    build(1, 4)
    schedule.plan(conn, datetime(2027, 3, 12, 12, 0, tzinfo=timezone.utc))  # clocks change on 14 March 2027
    assert {ny(p).strftime("%H:%M") for p in posts(conn)} == {"19:30"}
    assert sorted({ny(p).date().isoformat() for p in posts(conn)}) == [
        "2027-03-12", "2027-03-13", "2027-03-14", "2027-03-15"]


def test_due_at_its_time_and_not_before(conn, build):
    build(1, 1)
    schedule.plan(conn, NOW)
    at = datetime.fromisoformat(posts(conn)[0]["at"])
    assert schedule.due(conn, at - timedelta(minutes=1)) == []
    ready = schedule.due(conn, at)
    assert len(ready) == 3
    assert {"id", "platform", "handle", "path", "title", "caption"} <= set(ready[0])


def test_missed_posts_each_move_to_their_own_day(conn, build):
    build(1, 3)
    schedule.plan(conn, NOW)
    back = NOW + timedelta(days=4)  # the Mac slept through all three
    assert schedule.due(conn, back) == []
    assert schedule.roll_missed(conn, back) == 9
    made = posts(conn)
    assert max(Counter((p["account_id"], ny(p).date()) for p in made).values()) == 1
    assert all(datetime.fromisoformat(p["at"]) > back for p in made)
    assert schedule.roll_missed(conn, back) == 0


def test_a_little_late_still_goes_out(conn, build):
    build(1, 1)
    schedule.plan(conn, NOW)
    at = datetime.fromisoformat(posts(conn)[0]["at"])
    assert schedule.roll_missed(conn, at + timedelta(minutes=45)) == 0
    assert len(schedule.due(conn, at + timedelta(minutes=45))) == 3


def test_nothing_is_due_while_paused(conn, build):
    build(1, 1)
    schedule.plan(conn, NOW)
    at = datetime.fromisoformat(posts(conn)[0]["at"])
    accounts.pause_all(conn)
    assert schedule.due(conn, at) == []
    accounts.resume_all(conn)
    assert len(schedule.due(conn, at)) == 3


def test_a_warning_stops_only_that_platform_in_every_set(conn, build):
    build(2, 1)
    schedule.plan(conn, NOW)
    yt = next(a for a in accounts.list_sets(conn)[0]["accounts"] if a["platform"] == "youtube")
    accounts.report_warning(conn, yt["id"], "Spam warning")
    later = datetime.fromisoformat(posts(conn)[-1]["at"])
    assert Counter(p["platform"] for p in schedule.due(conn, later)) == {"instagram": 2, "facebook": 2}


def test_missing_file_fails_only_that_post(conn, build):
    build(2, 1)
    schedule.plan(conn, NOW)
    gone = clips.get(conn, 1)
    __import__("os").unlink(gone["path"])
    later = datetime.fromisoformat(posts(conn)[-1]["at"])
    assert {p["clip_id"] for p in schedule.due(conn, later)} == {2}
    failed = [p for p in posts(conn) if p["state"] == "failed"]
    assert len(failed) == 3 and "video file is missing" in failed[0]["error"]


def test_a_posted_clip_is_never_due_again(conn, build):
    build(1, 1)
    schedule.plan(conn, NOW)
    at = datetime.fromisoformat(posts(conn)[0]["at"])
    first = schedule.due(conn, at)[0]
    schedule.mark_posted(conn, first["id"], "remote-1")
    assert first["id"] not in {p["id"] for p in schedule.due(conn, at)}
    assert schedule.roll_missed(conn, at + timedelta(days=2)) == 2


def test_upcoming_is_in_time_order_and_stops_at_the_limit(conn, build):
    build(1, 10)
    schedule.plan(conn, NOW)
    soon = schedule.upcoming(conn, NOW, days=7)
    assert len(soon) == 21
    assert [p["at"] for p in soon] == sorted(p["at"] for p in soon)
