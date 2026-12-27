import pytest

from clipper_agent import accounts, db


def handles(n):
    return {p: f"{p}_{n}" for p in accounts.PLATFORMS}


def new_set(conn, n, permission="Campaign rules, 27 Dec"):
    return accounts.add_set(conn, f"Set {n}", [f"source{n}"], handles(n), permission)


def test_set_keeps_its_sources_and_handles(conn):
    accounts.add_set(conn, "Streamer A", ["twitch.tv/a", "youtube.com/@a"], {"instagram": "a_clips", "youtube": "a_shorts"})
    [s] = accounts.list_sets(conn)
    assert s["name"] == "Streamer A"
    assert s["sources"] == ["twitch.tv/a", "youtube.com/@a"]
    assert {a["platform"]: a["handle"] for a in s["accounts"]} == {"instagram": "a_clips", "youtube": "a_shorts"}
    assert s["on"] is False


def test_unknown_platform_is_refused_and_nothing_is_saved(conn):
    with pytest.raises(ValueError):
        accounts.add_set(conn, "A", ["a"], {"instagram": "a", "tiktok": "a"})
    assert accounts.list_sets(conn) == []


def test_cannot_switch_on_without_permission(conn):
    i = new_set(conn, 1, permission=None)
    with pytest.raises(accounts.NotAllowed):
        accounts.switch_on(conn, i)
    accounts.set_permission(conn, i, "Campaign X")
    accounts.switch_on(conn, i)
    assert accounts.list_sets(conn)[0]["on"] is True


def test_blank_permission_does_not_count(conn):
    i = new_set(conn, 1, permission="   ")
    with pytest.raises(accounts.NotAllowed):
        accounts.switch_on(conn, i)


def test_fourth_set_waits_for_the_next_step(conn):
    ids = [new_set(conn, n) for n in range(4)]
    for i in ids[:3]:
        accounts.switch_on(conn, i)
    accounts.switch_on(conn, ids[0])  # already on: fine, takes no extra place
    with pytest.raises(accounts.NotAllowed):
        accounts.switch_on(conn, ids[3])
    accounts.allow_sets(conn, 6)
    accounts.switch_on(conn, ids[3])
    assert sum(s["on"] for s in accounts.list_sets(conn)) == 4


def test_only_3_6_or_10_sets_can_be_allowed(conn):
    assert accounts.allowed_sets(conn) == 3
    with pytest.raises(ValueError):
        accounts.allow_sets(conn, 30)
    assert accounts.allowed_sets(conn) == 3


def test_no_more_than_10_sets(conn):
    for n in range(10):
        new_set(conn, n)
    with pytest.raises(accounts.NotAllowed):
        new_set(conn, 11)


def test_same_handle_cannot_be_in_two_sets(conn):
    accounts.add_set(conn, "A", ["a"], {"instagram": "clips"})
    with pytest.raises(accounts.NotAllowed):
        accounts.add_set(conn, "B", ["b"], {"instagram": "@Clips"})
    assert [s["name"] for s in accounts.list_sets(conn)] == ["A"]


def test_warning_pauses_that_platform_only(conn):
    new_set(conn, 1)
    ig = next(a for a in accounts.list_sets(conn)[0]["accounts"] if a["platform"] == "instagram")
    accounts.report_warning(conn, ig["id"], "Reach limited")
    assert accounts.paused_platforms(conn) == {"instagram": "instagram_1: Reach limited"}
    assert accounts.is_paused(conn) is False
    accounts.clear_warning(conn, "instagram")
    assert accounts.paused_platforms(conn) == {}


def test_pause_survives_a_restart(tmp_path):
    first = db.connect(tmp_path / "x.db")
    accounts.pause_all(first)
    first.close()
    again = db.connect(tmp_path / "x.db")
    assert accounts.is_paused(again) is True
    accounts.resume_all(again)
    assert accounts.is_paused(again) is False
    again.close()


def test_account_can_be_added_to_a_set_later(conn):
    i = accounts.add_set(conn, "A", ["a"], {"instagram": "a_clips"})
    accounts.add_account(conn, i, "youtube", " @a_shorts ")
    assert {a["platform"]: a["handle"] for a in accounts.list_sets(conn)[0]["accounts"]} == {
        "instagram": "a_clips", "youtube": "a_shorts"}


def test_added_account_follows_the_same_rules(conn):
    a = accounts.add_set(conn, "A", ["a"], {"instagram": "clips"})
    b = accounts.add_set(conn, "B", ["b"], {})
    with pytest.raises(accounts.NotAllowed):
        accounts.add_account(conn, b, "instagram", "CLIPS")  # already used by A
    with pytest.raises(accounts.NotAllowed):
        accounts.add_account(conn, a, "instagram", "second")  # A already has one
    with pytest.raises(ValueError):
        accounts.add_account(conn, b, "tiktok", "b")
    with pytest.raises(ValueError):
        accounts.add_account(conn, b, "youtube", " @ ")


def test_channels_can_be_added_and_taken_away_later(conn):
    s = accounts.add_set(conn, "A", [], {})
    accounts.add_source(conn, s, "https://www.twitch.tv/Some_One")
    accounts.add_source(conn, s, "twitch.tv/some_one")
    assert accounts.list_sets(conn)[0]["sources"] == ["twitch.tv/some_one"]
    with pytest.raises(ValueError, match="Twitch"):
        accounts.add_source(conn, s, "youtube.com/@a")
    accounts.remove_source(conn, s, "twitch.tv/some_one")
    assert accounts.list_sets(conn)[0]["sources"] == []


def test_a_channel_belongs_to_one_set(conn):
    accounts.add_set(conn, "A", ["twitch.tv/x"], {})
    b = accounts.add_set(conn, "B", [], {})
    with pytest.raises(accounts.NotAllowed, match="another set"):
        accounts.add_source(conn, b, "twitch.tv/X")


def test_campaign_rules_have_safe_starting_values_and_are_tidied(conn):
    s = accounts.add_set(conn, "A", [], {})
    assert accounts.rules(conn, s) == {"tags": "", "voice": True, "longest": 90, "avoid": ""}
    accounts.set_rules(conn, s, tags=" #a,#b ", voice=False, longest=60, avoid=" x , y ")
    assert accounts.rules(conn, s) == {"tags": "#a #b", "voice": False, "longest": 60, "avoid": "x, y"}
    with pytest.raises(ValueError, match="seconds"):
        accounts.set_rules(conn, s, tags="", voice=True, longest=200, avoid="")
