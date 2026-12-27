import re
import threading

import pytest

from clipper_agent import accounts, db, finder, web
from tests.platforms import MemoryKeys
from tests.test_finder import NOW, Stand
from tests.test_web import Page


@pytest.fixture
def stand():
    return Stand()


@pytest.fixture
def page(tmp_path, stand):
    find = finder.Finder(stand, stand, stand, tmp_path / "streams")
    server = web.make_server(tmp_path / "page.db", port=0, clock=lambda: NOW, keys=MemoryKeys(), find=find)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield Page(server)
    server.shutdown()
    server.server_close()


@pytest.fixture
def store(page, tmp_path):
    c = db.connect(tmp_path / "page.db")
    yield c
    c.close()


@pytest.fixture
def a(store):
    return accounts.add_set(store, "A", ["twitch.tv/a"], {"youtube": "a"}, "Campaign")


def test_the_owner_asks_for_a_look_and_gets_moments_to_judge(page, store, a):
    assert page.press("/look", id=a).getheader("Location") == "/#streams"
    assert "Looking" in page.html()
    page.server.find_once()
    html = page.html()
    assert "Moments to approve (2)" in html and html.index("Best") < html.index("Next")
    assert "Funny" in html and "What a slip" in html and 'src="/moment/1"' in html
    assert 'href="https://www.twitch.tv/videos/3?t=1760s"' in html


def test_a_moment_can_be_watched_approved_and_rejected(page, store, a):
    page.press("/look", id=a)
    page.server.find_once()
    r, body = page.get("/moment/1", Range="bytes=0-1")
    assert (r.status, body) == (206, b"vi")
    assert page.press("/keep-moment", id=1).getheader("Location") == "/#moments"
    page.press("/drop-moment", id=2, reason="Not funny")
    html = page.html()
    assert "Moments to approve (0)" in html and "1 approved moment" in html
    assert page.get("/moment/2")[0].status == 404


def test_what_was_said_on_stream_cannot_change_the_page(page, store, a, stand):
    from clipper_agent.picker import Pick
    stand.picks = [Pick(1760, 1800, "<script>x</script>", "<b>w", 90, "<img src=x>", "<i>")]
    page.press("/look", id=a)
    page.server.find_once()
    assert not re.search(r"<script|<img|<b>w|<i>", page.html())


def test_channels_are_added_and_removed_on_the_page(page, store):
    s = accounts.add_set(store, "B", [], {})
    page.press("/add-source", id=s, source="https://twitch.tv/Some_One")
    assert "twitch.tv/some_one" in page.html()
    page.press("/add-source", id=s, source="youtube.com/@x")
    assert "Only Twitch channels" in page.html()
    page.press("/remove-source", id=s, source="twitch.tv/some_one")
    assert accounts.list_sets(store)[0]["sources"] == []


def test_a_failed_stream_shows_why_and_can_be_tried_again(page, store, a, stand):
    page.press("/look", id=a)
    page.server.find_once()
    store.execute("UPDATE streams SET state = 'failed', note = 'claude broke' WHERE id = 1")
    store.commit()
    assert "claude broke" in page.html()
    page.press("/find-again", id=1)
    assert store.execute("SELECT state FROM streams WHERE id = 1").fetchone()[0] == "found"


def test_a_channel_that_cannot_be_read_says_so(page, store, a, stand):
    stand.broken = {"list": 1}
    page.press("/look", id=a)
    page.server.find_once()
    assert "list broke" in page.html()


def test_switched_on_sets_are_checked_every_half_hour_not_every_minute(page, store, a, stand):
    accounts.switch_on(store, a)
    page.server.find_once()
    stand.listed["twitch.tv/a"] = [type(stand.listed["twitch.tv/a"][0])("4", "Later", 3600)]
    page.server.find_once()
    assert store.execute("SELECT count(*) FROM streams WHERE source = 'twitchvod-v4'").fetchone()[0] == 0
    page.server.clock = lambda: NOW + web.LOOK_EVERY
    page.server.find_once()
    assert store.execute("SELECT count(*) FROM streams WHERE source = 'twitchvod-v4'").fetchone()[0] == 1


def test_looking_with_no_channel_or_while_paused_is_explained(page, store, a):
    empty = accounts.add_set(store, "Empty", [], {})
    assert page.html().count(">Look now<") == 1  # only for the set that has a channel
    page.press("/look", id=empty)
    assert "Add a Twitch channel" in page.html()
    accounts.pause_all(store)
    page.press("/look", id=a)
    assert "Resume first" in page.html()
