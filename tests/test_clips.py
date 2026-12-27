import pytest

from clipper_agent import accounts, checks, clips


@pytest.fixture
def set_id(conn):
    return accounts.add_set(conn, "A", ["a"], {"instagram": "a", "youtube": "a"}, "Campaign")


@pytest.fixture
def make(tmp_path, set_id):
    count = iter(range(1000))

    def _make(start=0, end=30, source="stream1", content=None, **kw):
        n = next(count)
        f = tmp_path / f"clip{n}.mp4"
        f.write_bytes((content or f"video {n}").encode())
        return clips.NewClip(set_id=set_id, source=source, start=start, end=end, path=f,
                             title=kw.pop("title", f"Title {n}"), **kw)
    return _make


def schedule_by_hand(conn, clip_id, state="scheduled"):
    a = conn.execute("SELECT id, platform FROM accounts LIMIT 1").fetchone()
    with conn:
        conn.execute("INSERT INTO posts (clip_id, account_id, platform, at, state) VALUES (?, ?, ?, ?, ?)",
                     (clip_id, a["id"], a["platform"], "2026-12-28T01:00:00+00:00", state))


def test_same_file_is_refused_even_under_another_name(conn, make):
    clips.add(conn, make(0, 30, content="same"))
    with pytest.raises(clips.Duplicate):
        clips.add(conn, make(500, 530, content="same"))


def test_overlap_over_half_of_the_shorter_clip_is_refused(conn, make):
    clips.add(conn, make(100, 140))
    with pytest.raises(clips.Duplicate):
        clips.add(conn, make(129, 149))  # 11 of its 20 seconds are already used
    clips.add(conn, make(130, 150))  # exactly half is fine


def test_same_times_in_another_stream_are_fine(conn, make):
    clips.add(conn, make(100, 140))
    clips.add(conn, make(100, 140, source="stream2"))
    assert len(clips.waiting(conn)) == 2


def test_rejected_clip_leaves_room_for_a_better_cut(conn, make):
    first = clips.add(conn, make(100, 140))
    clips.reject(conn, first, "starts too late")
    second = clips.add(conn, make(95, 140))
    assert [c["id"] for c in clips.waiting(conn)] == [second]
    assert clips.get(conn, first)["reject_reason"] == "starts too late"


@pytest.mark.parametrize("seconds,ok", [(2.9, False), (3, True), (90, True), (90.5, False)])
def test_length_must_be_3_to_90_seconds(conn, make, seconds, ok):
    if ok:
        assert clips.add(conn, make(0, seconds))
    else:
        with pytest.raises(ValueError):
            clips.add(conn, make(0, seconds))


def test_approve_saves_the_edited_text(conn, make):
    i = clips.add(conn, make(title="Old", caption="old"))
    clips.approve(conn, i, title='He said "no" <3 😭', caption="new")
    c = clips.get(conn, i)
    assert (c["state"], c["title"], c["caption"]) == ("approved", 'He said "no" <3 😭', "new")


def test_a_clip_cannot_be_approved_without_a_title(conn, make):
    i = clips.add(conn, make())
    with pytest.raises(ValueError):
        clips.approve(conn, i, title="  ")
    assert clips.get(conn, i)["state"] == "waiting"


def test_approving_twice_changes_nothing(conn, make):
    i = clips.add(conn, make())
    clips.approve(conn, i, title="First")
    clips.approve(conn, i, title="Second tab")
    assert clips.get(conn, i)["title"] == "First"


def test_a_rejected_clip_cannot_be_approved(conn, make):
    i = clips.add(conn, make())
    clips.reject(conn, i, "boring")
    with pytest.raises(clips.NotReady):
        clips.approve(conn, i)


def test_rejecting_an_approved_clip_cancels_its_posts(conn, make):
    i = clips.add(conn, make())
    clips.approve(conn, i)
    schedule_by_hand(conn, i)
    clips.reject(conn, i, "changed my mind")
    assert conn.execute("SELECT count(*) FROM posts").fetchone()[0] == 0
    assert clips.get(conn, i)["state"] == "rejected"


def test_a_clip_that_already_went_out_cannot_be_rejected(conn, make):
    i = clips.add(conn, make())
    clips.approve(conn, i)
    schedule_by_hand(conn, i, state="posted")
    with pytest.raises(clips.NotReady):
        clips.reject(conn, i, "too late")
    assert conn.execute("SELECT count(*) FROM posts").fetchone()[0] == 1


def test_slurs_are_flagged_and_ordinary_words_are_not(conn, make):
    assert checks.flags("that nigga is crazy") == ["slur"]
    assert checks.flags("NIGGAS!") == ["slur"]
    assert checks.flags("a snigger in Niger, damn, what the fuck") == []
    i = clips.add(conn, make(transcript="my nigga"))
    assert clips.get(conn, i)["flags"] == ["slur"]


def test_flags_follow_the_edited_text(conn, make):
    i = clips.add(conn, make(title="what a faggot"))
    assert clips.waiting(conn)[0]["flags"] == ["slur"]
    clips.approve(conn, i, title="What a moment")
    assert clips.get(conn, i)["flags"] == []


def test_a_title_stays_on_one_line(conn, make):
    i = clips.add(conn, make())
    clips.approve(conn, i, title="Two\r\nlines  here")
    assert clips.get(conn, i)["title"] == "Two lines here"
