import re
import threading

import pytest

from clipper_agent import accounts, clips, db, editor, finder, web
from tests import test_editor, test_finder
from tests.platforms import MemoryKeys
from tests.test_finder import NOW
from tests.test_web import Page


@pytest.fixture
def stand():
    return test_editor.Stand()


@pytest.fixture
def page(tmp_path, stand):
    look = test_finder.Stand()
    server = web.make_server(tmp_path / "page.db", port=0, clock=lambda: NOW, keys=MemoryKeys(),
                             find=finder.Finder(look, look, look, tmp_path / "streams"),
                             edit=editor.Editor(stand, stand, stand, stand, stand, tmp_path))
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
def moment(store):
    s = accounts.add_set(store, "A", ["twitch.tv/a"], {"youtube": "a"}, "Campaign")
    store.execute("INSERT INTO streams (id, set_id, channel, source, title, state) VALUES (1, ?, 'twitch.tv/a', 'twitchvod-v3', 'S', 'done')", (s,))
    store.execute("INSERT INTO moments (id, stream_id, start_s, end_s, title, why, score, transcript, chat, path) "
                  "VALUES (5, 1, 100, 130, 'Old', 'Funny', 80, 'x', 'lol', '/none.mp4')")
    store.commit()
    return 5


def test_approving_says_what_it_fetches_and_the_page_shows_the_editing(page, store, moment):
    assert "about 45 MB from Twitch" in page.html()
    page.press("/keep-moment", id=moment)
    html = page.html()
    assert "Being edited (1)" in html and "Waiting its turn" in html and "isn't built" not in html
    store.execute("UPDATE moments SET edit = 'working', edit_note = 'Listening'")
    store.commit()
    assert "Listening…" in page.html()


def test_the_finished_clip_shows_its_warnings_and_words(page, store, moment, stand):
    stand.made = {"frozen": 6.0}
    page.press("/keep-moment", id=moment)
    page.server.edit_once()
    html = page.html()
    assert "Finished clips to approve (1)" in html and "Being edited" not in html
    assert "still for 6 seconds" in html and "Before it." in html and "After it." in html


def test_the_words_can_be_changed_and_the_clip_made_again(page, store, moment, stand):
    page.press("/keep-moment", id=moment)
    page.server.edit_once()
    [c] = clips.waiting(store)
    r = page.press("/make-again", id=c["id"], title="Mine", opening="", closing="<b>Bye", whole="yes")
    assert r.getheader("Location") == "/#approve" and "Being edited (1)" in page.html()
    page.server.edit_once()
    html = page.html()
    assert clips.waiting(store)[0]["title"] == "Mine" and "&lt;b&gt;Bye" in html and "<b>Bye" not in html


def test_an_older_clip_has_no_make_again(page, store, moment, video):
    clips.add(store, clips.NewClip(1, "other", 0, 30, video, "Imported"))
    assert "/make-again" not in page.html()


def test_a_failed_edit_asks_the_owner(page, store, moment, stand):
    stand.made = {"black": 5.0}
    page.press("/keep-moment", id=moment)
    page.server.edit_once()
    html = page.html()
    assert "Could not be edited" in html and "black for 5 seconds" in html and html.index("black for") < html.index("Moments to approve")
    stand.made = {}
    page.press("/edit-again", id=moment)
    page.server.edit_once()
    assert len(clips.waiting(store)) == 1


def test_a_failed_edit_can_be_left_out(page, store, moment, stand, tmp_path):
    stand.made = {"black": 5.0}
    page.press("/keep-moment", id=moment)
    page.server.edit_once()
    page.press("/leave-out", id=moment)
    page.server.edit_once()
    assert "Could not be edited" not in page.html() and clips.waiting(store) == []
    assert not list(tmp_path.glob("streams/*/raw-5*"))


def test_leaving_out_a_failed_change_brings_back_the_clip_as_it_was(page, store, moment, stand):
    page.press("/keep-moment", id=moment)
    page.server.edit_once()
    [c] = clips.waiting(store)
    stand.made = {"black": 5.0}
    page.press("/make-again", id=c["id"], title="Mine", opening="", closing="")
    page.server.edit_once()
    assert "Keep the earlier version" in page.html()
    page.press("/leave-out", id=moment)
    assert [(x["title"], x["path"]) for x in clips.waiting(store)] == [("New title", c["path"])]
    assert re.search(r'name="opening"[^>]*>Before it.<', page.html())


def test_campaign_rules_are_set_on_the_page(page, store, moment):
    s = accounts.list_sets(store)[0]["id"]
    r = page.press("/rules", id=s, tags="#ad, #x", longest="45", avoid="politics")
    assert r.getheader("Location") == "/#accounts"
    assert accounts.rules(store, s) == {"tags": "#ad #x", "voice": False, "longest": 45, "avoid": "politics"}
    assert 'value="#ad #x"' in page.html()
    page.press("/rules", id=s, tags="", longest="soon", avoid="", voice="yes")
    assert "10 to 90 seconds" in page.html() and accounts.rules(store, s)["longest"] == 45


def test_the_editor_keeps_going_after_a_surprise(page, monkeypatch):
    seen = []

    def once():
        seen.append(1)
        if len(seen) == 1:
            raise RuntimeError("x")
        raise SystemExit
    monkeypatch.setattr(page.server, "edit_once", once)
    with pytest.raises(SystemExit):
        page.server.run_editor(every=0.01)
    assert "Editing hit a problem" in page.html()


def test_a_clip_is_not_approved_without_the_campaigns_tags(page, store, video):
    s = accounts.add_set(store, "A", [], {})
    accounts.set_rules(store, s, tags="#Tag", voice=True, longest=90, avoid="")
    n = clips.add(store, clips.NewClip(s, "x", 0, 30, video, "T", "Hi"))
    page.press("/approve", id=n, title="T", caption="Hi")
    assert "needs #Tag in the caption" in page.html() and clips.get(store, n)["state"] == "waiting"
    page.press("/approve", id=n, title="T", caption="Hi #tag")
    assert clips.get(store, n)["state"] == "approved"
