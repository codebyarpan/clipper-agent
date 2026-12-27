from datetime import datetime, timedelta, timezone

import pytest

from clipper_agent import accounts, clips, posting, schedule

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


class FakeSender:
    """Stands in for one platform: does what `then` says and remembers what it was given."""

    def __init__(self):
        self.sent, self.then = [], None

    def send(self, account_id, path, title, caption, visibility):
        self.sent.append((account_id, title, caption, visibility))
        if isinstance(self.then, Exception):
            raise self.then
        return f"id{len(self.sent)}", f"https://example.test/{len(self.sent)}"


@pytest.fixture
def world(conn, tmp_path):
    senders = {p: FakeSender() for p in accounts.PLATFORMS}
    s = accounts.add_set(conn, "A", ["a"], {p: f"a_{p}" for p in accounts.PLATFORMS}, "Campaign")
    accounts.switch_on(conn, s)
    for n in range(3):
        f = tmp_path / f"{n}.mp4"
        f.write_bytes(f"v{n}".encode())
        clips.approve(conn, clips.add(conn, clips.NewClip(s, f"s{n}", 0, 30, f, f"T{n}", f"C{n}")))
    for a in accounts.list_sets(conn)[0]["accounts"]:
        accounts.connected(conn, a["id"], f"remote-{a['platform']}")
    schedule.plan(conn, NOW)
    return posting.Poster(senders), senders


def first(conn, platform="youtube"):
    return dict(conn.execute("SELECT * FROM posts WHERE platform = ? ORDER BY at", (platform,)).fetchone())


def row(conn, post_id):
    return dict(conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone())


def test_a_test_post_goes_to_that_account_with_that_text(conn, world):
    poster, senders = world
    p = first(conn)
    assert poster.send(conn, p["id"], NOW, "private") == "posted"
    assert senders["youtube"].sent == [("remote-youtube", "T0", "C0", "private")]
    assert senders["instagram"].sent == [] and senders["facebook"].sent == []
    after = row(conn, p["id"])
    assert (after["state"], after["remote_id"], after["url"]) == ("posted", "id1", "https://example.test/1")
    assert datetime.fromisoformat(after["at"]) == NOW


def test_the_same_post_cannot_go_out_twice(conn, world):
    poster, senders = world
    p = first(conn)
    poster.send(conn, p["id"], NOW)
    with pytest.raises(accounts.NotAllowed):
        poster.send(conn, p["id"], NOW)
    assert len(senders["youtube"].sent) == 1


@pytest.mark.parametrize("stop", ["pause", "warning", "off", "not connected", "problem"])
def test_nothing_is_sent_when_it_should_not_be(conn, world, stop):
    poster, senders = world
    p = first(conn)
    if stop == "pause":
        accounts.pause_all(conn)
    elif stop == "warning":
        accounts.report_warning(conn, p["account_id"], "Spam")
    elif stop == "off":
        accounts.switch_off(conn, 1)
    elif stop == "not connected":
        conn.execute("UPDATE accounts SET remote_id = NULL")
        conn.commit()
    else:
        accounts.report_problem(conn, p["account_id"], "Sign in again")
    with pytest.raises(accounts.NotAllowed):
        poster.send(conn, p["id"], NOW)
    assert senders["youtube"].sent == []
    assert row(conn, p["id"])["state"] == "scheduled"


def test_a_missing_video_is_not_sent(conn, world):
    poster, senders = world
    p = first(conn)
    __import__("os").unlink(clips.get(conn, p["clip_id"])["path"])
    assert poster.send(conn, p["id"], NOW) == "failed"
    assert senders["youtube"].sent == []


def test_a_brief_problem_is_tried_three_times_then_shown(conn, world):
    poster, senders = world
    senders["youtube"].then = posting.NotPosted("YouTube is busy.", retry=True)
    p = first(conn)
    assert [poster.send(conn, p["id"], NOW) for _ in range(3)] == ["scheduled", "scheduled", "failed"]
    after = row(conn, p["id"])
    assert (after["error"], after["at"]) == ("YouTube is busy.", p["at"])


def test_a_clear_refusal_is_not_tried_again(conn, world):
    poster, senders = world
    senders["youtube"].then = posting.NotPosted("Title too long.")
    assert poster.send(conn, first(conn)["id"], NOW) == "failed"


@pytest.mark.parametrize("trouble", [posting.Unsure("The connection dropped."), RuntimeError("surprise")])
def test_when_it_might_be_out_it_asks_and_never_retries(conn, world, trouble):
    poster, senders = world
    senders["youtube"].then = trouble
    p = first(conn)
    assert poster.send(conn, p["id"], NOW) == "unsure"
    with pytest.raises(accounts.NotAllowed):
        poster.send(conn, p["id"], NOW)
    schedule.roll_missed(conn, NOW + timedelta(days=9))
    assert row(conn, p["id"])["state"] == "unsure"
    with pytest.raises(clips.NotReady):  # it may be public, so rejecting must not forget it
        clips.reject(conn, p["clip_id"], "x")


def test_owner_settles_an_unsure_post(conn, world):
    poster, senders = world
    senders["youtube"].then = posting.Unsure("?")
    a, b = [r["id"] for r in conn.execute("SELECT id FROM posts WHERE platform = 'youtube' ORDER BY at LIMIT 2")]
    poster.send(conn, a, NOW)
    poster.send(conn, b, NOW)
    posting.settle(conn, a, True, NOW)
    posting.settle(conn, b, False, NOW)
    assert row(conn, a)["state"] == "posted"
    assert row(conn, b)["state"] == "scheduled" and datetime.fromisoformat(row(conn, b)["at"]) > NOW


def test_a_failed_post_can_be_tried_again(conn, world):
    poster, senders = world
    senders["youtube"].then = posting.NotPosted("Title too long.")
    p = first(conn)
    poster.send(conn, p["id"], NOW)
    posting.try_again(conn, p["id"], NOW)
    after = row(conn, p["id"])
    assert (after["state"], after["attempts"], after["error"]) == ("scheduled", 0, None)


def test_stopping_halfway_leaves_it_unsure_not_repeated(conn, world):
    p = first(conn)
    conn.execute("UPDATE posts SET state = 'posting' WHERE id = ?", (p["id"],))
    conn.commit()
    posting.recover(conn)
    assert row(conn, p["id"])["state"] == "unsure"


def test_an_expired_sign_in_stops_that_account_and_keeps_the_post(conn, world):
    poster, senders = world
    senders["youtube"].then = posting.NotPosted("Sign in to YouTube again.", sign_in=True)
    p = first(conn)
    assert poster.send(conn, p["id"], NOW) == "scheduled"
    yt = next(a for a in accounts.list_sets(conn)[0]["accounts"] if a["platform"] == "youtube")
    assert yt["problem"] == "Sign in to YouTube again."
    accounts.connected(conn, yt["id"], "remote-youtube")
    assert accounts.list_sets(conn)[0]["accounts"][1]["problem"] is None


def test_a_platform_warning_pauses_the_platform(conn, world):
    poster, senders = world
    senders["youtube"].then = posting.NotPosted("Temporarily blocked.", warning=True)
    poster.send(conn, first(conn)["id"], NOW)
    assert "Temporarily blocked." in accounts.paused_platforms(conn)["youtube"]


def test_scheduled_posting_is_off_until_a_test_worked_and_the_owner_turns_it_on(conn, world):
    poster, senders = world
    p = first(conn)
    due = datetime.fromisoformat(p["at"])
    poster.tick(conn, due)
    assert all(s.sent == [] for s in senders.values())
    with pytest.raises(accounts.NotAllowed):
        accounts.set_live(conn, p["account_id"], True)
    poster.send(conn, p["id"], NOW, "private")
    accounts.set_live(conn, p["account_id"], True)
    second = first_scheduled = dict(conn.execute(
        "SELECT * FROM posts WHERE platform = 'youtube' AND state = 'scheduled' ORDER BY at").fetchone())
    poster.tick(conn, datetime.fromisoformat(second["at"]))
    assert row(conn, first_scheduled["id"])["state"] == "posted"
    assert senders["youtube"].sent[-1][3] == "public"
    assert len(senders["youtube"].sent) == 2 and senders["facebook"].sent == []


def test_reconnecting_to_a_different_channel_needs_a_new_test(conn, world):
    poster, _ = world
    p = first(conn)
    poster.send(conn, p["id"], NOW)
    accounts.set_live(conn, p["account_id"], True)
    accounts.connected(conn, p["account_id"], "another-channel")
    yt = next(a for a in accounts.list_sets(conn)[0]["accounts"] if a["platform"] == "youtube")
    assert yt["live"] is False
