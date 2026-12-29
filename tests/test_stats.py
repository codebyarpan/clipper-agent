from datetime import datetime, timedelta, timezone

import pytest

from clipper_agent import accounts, clips, posting, schedule, stats
from clipper_agent.posting import NotPosted
from clipper_agent.stats import Seen
from tests.test_poster import FakeSender

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
DAY = timedelta(days=1)


class Counts(FakeSender):
    """One platform that also answers how its posts are doing."""
    def __init__(self):
        super().__init__()
        self.now, self.asked, self.broken = {}, [], None

    def stats(self, account_id, ids):
        self.asked.append((account_id, list(ids)))
        if self.broken:
            raise self.broken
        return {i: self.now.get(i, Seen(gone=True, public=False)) for i in ids}


class World:
    def __init__(self, conn, folder):
        self.conn, self.folder, self.made = conn, folder, 0
        self.on = {p: Counts() for p in accounts.PLATFORMS}
        self.poster, self.checker = posting.Poster(self.on), stats.Checker(self.on)
        self.set = accounts.add_set(conn, "A", ["a"], {p: f"a_{p}" for p in accounts.PLATFORMS}, "Campaign X")
        accounts.switch_on(conn, self.set)
        for a in accounts.list_sets(conn)[0]["accounts"]:
            accounts.connected(conn, a["id"], f"remote-{a['platform']}")

    def post(self, at=NOW, platform="youtube", visibility="public", title=None):
        """A clip posted at that time. Returns the post's number."""
        self.made += 1
        f = self.folder / f"{self.made}.mp4"
        f.write_bytes(f"v{self.made}".encode())
        c = clips.add(self.conn, clips.NewClip(self.set, f"s{self.made}", 0, 30, f, title or f"T{self.made}"))
        clips.approve(self.conn, c)
        schedule.plan(self.conn, at)
        p = self.conn.execute("SELECT id FROM posts WHERE clip_id = ? AND platform = ?", (c, platform)).fetchone()["id"]
        assert self.poster.send(self.conn, p, at, visibility) == "posted"
        return p

    def remote(self, post):
        return self.conn.execute("SELECT remote_id FROM posts WHERE id = ?", (post,)).fetchone()["remote_id"]

    def shows(self, post, views=None, platform="youtube", **more):
        self.on[platform].now[self.remote(post)] = Seen(views=views, **more)


@pytest.fixture
def world(conn, tmp_path):
    return World(conn, tmp_path)


def readings(conn):
    return [(r["post_id"], r["day"], r["views"]) for r in conn.execute("SELECT * FROM readings ORDER BY post_id, day")]


def test_views_are_read_once_a_day(conn, world):
    p = world.post()
    world.shows(p, 10)
    world.checker.check(conn, NOW)
    world.checker.check(conn, NOW + timedelta(hours=2))
    assert world.on["youtube"].asked == [("remote-youtube", ["id1"])]
    world.shows(p, 25)
    world.checker.check(conn, NOW + DAY)
    assert readings(conn) == [(p, "2026-12-28", 10), (p, "2026-12-29", 25)]


def test_the_day_is_the_owners_day(conn, world):
    p = world.post()
    world.shows(p, 1)
    world.checker.check(conn, datetime(2026, 12, 28, 19, 0, tzinfo=timezone.utc))  # half past midnight in India
    assert readings(conn) == [(p, "2026-12-29", 1)]


def test_check_now_reads_again_and_keeps_one_number_a_day(conn, world):
    p = world.post()
    for views in (10, 12):
        world.shows(p, views)
        world.checker.check(conn, NOW, everything=True)
    assert readings(conn) == [(p, "2026-12-28", 12)]


def test_an_unknown_count_never_replaces_a_known_one_or_becomes_zero(conn, world):
    p = world.post()
    world.shows(p, 10)
    world.checker.check(conn, NOW)
    world.shows(p, None)
    world.checker.check(conn, NOW, everything=True)
    world.checker.check(conn, NOW + DAY)
    assert readings(conn) == [(p, "2026-12-28", 10)]


def test_old_posts_and_posts_that_never_went_out_are_left_alone(conn, world):
    world.post(NOW - 91 * DAY)
    p = world.post()
    world.checker.check(conn, NOW)
    assert world.on["youtube"].asked == [("remote-youtube", [world.remote(p)])]
    assert world.on["instagram"].asked == []


def test_one_platform_in_trouble_does_not_stop_the_others(conn, world):
    p = world.post(platform="instagram")
    world.shows(p, 5, "instagram")
    world.post()
    world.on["youtube"].broken = NotPosted("Could not reach YouTube.", retry=True)
    world.checker.check(conn, NOW)
    assert readings(conn) == [(p, "2026-12-28", 5)]
    [t] = stats.troubles(conn)
    assert (t["platform"], t["problem"]) == ("youtube", "Could not reach YouTube.")
    world.checker.check(conn, NOW + timedelta(minutes=30))
    assert len(world.on["youtube"].asked) == 1
    world.on["youtube"].broken = None
    world.checker.check(conn, NOW + timedelta(minutes=61))  # tries again an hour later
    assert len(world.on["youtube"].asked) == 2 and stats.troubles(conn) == []


def test_something_unexpected_is_kept_to_that_account(conn, world):
    world.post()
    world.on["youtube"].broken = KeyError("secret")
    world.checker.check(conn, NOW)
    [t] = stats.troubles(conn)
    assert "KeyError" in t["problem"] and "secret" not in t["problem"]


def test_a_missing_permission_waits_for_tomorrow_and_never_stops_posting(conn, world):
    world.post()
    world.on["youtube"].broken = NotPosted("Meta said: needs read_insights")
    world.checker.check(conn, NOW)
    world.checker.check(conn, NOW + timedelta(hours=3))
    assert len(world.on["youtube"].asked) == 1
    assert all(a["problem"] is None for a in accounts.list_sets(conn)[0]["accounts"])


def test_an_expired_sign_in_is_reported_on_the_account(conn, world):
    world.post()
    world.on["youtube"].broken = NotPosted("Sign in to YouTube again.", sign_in=True)
    world.checker.check(conn, NOW)
    assert [a["problem"] for a in accounts.list_sets(conn)[0]["accounts"] if a["platform"] == "youtube"] == ["Sign in to YouTube again."]


def test_a_suspended_account_pauses_the_platform(conn, world):
    world.post()
    world.on["youtube"].broken = NotPosted("YouTube said: suspended", warning=True)
    world.checker.check(conn, NOW)
    assert "suspended" in accounts.paused_platforms(conn)["youtube"]


# ---------------------------------------------------------------- warnings on one post
def test_a_removed_video_pauses_its_platform_once(conn, world):
    p = world.post(title="Sharks")
    world.shows(p, 5, public=False, trouble="YouTube removed this video: copyright.", warning=True)
    world.checker.check(conn, NOW)
    assert list(accounts.paused_platforms(conn)) == ["youtube"]
    assert "Sharks" in accounts.paused_platforms(conn)["youtube"] and "copyright" in accounts.paused_platforms(conn)["youtube"]
    accounts.clear_warning(conn, "youtube")
    world.checker.check(conn, NOW + DAY)
    assert accounts.paused_platforms(conn) == {}  # the owner already dealt with it


def test_a_post_that_disappears_pauses_the_platform(conn, world):
    p = world.post()
    world.shows(p, 5)
    world.checker.check(conn, NOW)
    world.on["youtube"].now.clear()
    world.checker.check(conn, NOW + DAY)
    assert "no longer there" in accounts.paused_platforms(conn)["youtube"]


def test_a_reel_that_was_never_found_is_only_a_note(conn, world):
    p = world.post(platform="instagram")
    world.checker.check(conn, NOW)  # Meta gives the same answer for "gone" and "not allowed to look"
    assert accounts.paused_platforms(conn) == {}
    assert [n["id"] for n in stats.notes(conn)] == [p]


def test_a_public_video_that_turns_private_pauses_the_platform_but_a_private_test_does_not(conn, world):
    test, real = world.post(visibility="private"), world.post(NOW + timedelta(minutes=1))
    world.shows(test, 1, public=False)
    world.shows(real, 1)
    world.checker.check(conn, NOW, everything=True)
    assert accounts.paused_platforms(conn) == {} and stats.notes(conn) == []
    world.shows(real, 1, public=False)
    world.checker.check(conn, NOW, everything=True)
    assert "private" in accounts.paused_platforms(conn)["youtube"]


def test_a_note_is_shown_until_the_owner_has_seen_it_and_again_if_it_changes(conn, world):
    p = world.post()
    world.shows(p, 5, trouble="It is blocked in 2 countries.")
    world.checker.check(conn, NOW)
    [n] = stats.notes(conn)
    assert (n["id"], n["problem"]) == (p, "It is blocked in 2 countries.") and accounts.paused_platforms(conn) == {}
    stats.noted(conn, p)
    world.checker.check(conn, NOW, everything=True)
    assert stats.notes(conn) == []
    world.shows(p, 5, trouble="It is blocked in 9 countries.")
    world.checker.check(conn, NOW, everything=True)
    assert len(stats.notes(conn)) == 1
    world.shows(p, 5)
    world.checker.check(conn, NOW, everything=True)
    assert stats.notes(conn) == []


# ---------------------------------------------------------------- what the numbers say
def grow(world, conn, post, *views, start=NOW):
    for n, v in enumerate(views):
        world.shows(post, v)
        world.checker.check(conn, start + n * DAY, everything=True)


def test_views_each_day_are_what_was_added_that_day(conn, world):
    p = world.post()
    grow(world, conn, p, 10, 25, 25, 24)  # platforms sometimes take a few views back
    [row] = stats.daily(conn, NOW + 3 * DAY)
    assert row["days"][-4:] == [10, 15, 0, 0]
    assert row["week"] == 25 and row["platform"] == "youtube"


def test_views_from_before_the_week_are_not_counted_in_it(conn, world):
    p = world.post(NOW - 10 * DAY)
    grow(world, conn, p, 100, start=NOW - 9 * DAY)
    grow(world, conn, p, 130, start=NOW)
    [row] = stats.daily(conn, NOW)
    assert row["week"] == 30


def test_the_first_look_at_an_older_post_is_not_a_days_views(conn, world):
    p = world.post(NOW - 30 * DAY)
    grow(world, conn, p, 5000, 5010)
    [row] = stats.daily(conn, NOW + DAY)
    assert row["week"] == 10


def test_low_reach_compares_the_newest_posts_with_the_ones_before(conn, world):
    posts = []
    for n in range(8):
        at = NOW + n * DAY
        p = world.post(at)
        posts.append((p, 1000 if n < 5 else 100))
    for p, views in posts:
        world.shows(p, views)
    for n in range(11):
        world.checker.check(conn, NOW + n * DAY, everything=True)
    account = conn.execute("SELECT id FROM accounts WHERE platform = 'youtube'").fetchone()["id"]
    assert stats.low_reach(conn, account)
    conn.execute("UPDATE readings SET views = 900 WHERE views = 100")
    assert not stats.low_reach(conn, account)


def test_too_few_posts_say_nothing_about_reach(conn, world):
    p = world.post()
    grow(world, conn, p, 1, 1, 1, 1)
    assert not stats.low_reach(conn, conn.execute("SELECT id FROM accounts WHERE platform = 'youtube'").fetchone()["id"])


def test_the_middle_clip_counts_every_platform_and_leaves_out_tests_and_new_clips(conn, world):
    assert stats.middle(conn, NOW) == (None, 0)
    for n, views in enumerate((100, 300, 5000)):
        world.shows(world.post(NOW + n * timedelta(minutes=1)), views)
    c = conn.execute("SELECT clip_id FROM posts WHERE state = 'posted' ORDER BY id LIMIT 1").fetchone()["clip_id"]
    ig = conn.execute("SELECT id FROM posts WHERE clip_id = ? AND platform = 'instagram'", (c,)).fetchone()["id"]
    world.poster.send(conn, ig, NOW + timedelta(minutes=9))
    world.shows(ig, 50, "instagram")
    world.shows(world.post(NOW + timedelta(minutes=5), visibility="private"), 9, public=False)
    world.shows(world.post(NOW + 3 * DAY), 1)
    world.checker.check(conn, NOW + 3 * DAY + timedelta(hours=1))
    assert stats.middle(conn, NOW + 3 * DAY + timedelta(hours=1)) == (300, 3)
    assert sorted(stats.clip_views(conn, NOW + 4 * DAY).values()) == [1, 150, 300, 5000]
