import re
import threading
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from clipper_agent import accounts, clips, db, keys, meta, schedule, web, youtube
from tests.platforms import MemoryKeys
from tests.test_poster import FakeSender
from tests.test_web import Page

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
V = "/v27.0"


class World(Page):
    pass


@pytest.fixture
def world(tmp_path, platform):
    kept = MemoryKeys()
    yt = youtube.YouTube(kept, sign_in="https://accounts.google.com/x", token=f"{platform.url}/token", api=platform.url, wait=0)
    mt = meta.Meta(kept, graph=platform.url, dialog="https://www.facebook.com/x", wait=0)
    path = tmp_path / "p.db"
    server = web.make_server(path, port=0, clock=lambda: NOW, keys=kept, youtube=yt, meta=mt)
    senders = {p: FakeSender() for p in accounts.PLATFORMS}
    server.poster.senders = senders
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    w = World(server)
    w.keys, w.senders, w.conn, w.platform = kept, senders, db.connect(path), platform
    s = accounts.add_set(w.conn, "A", ["a"], {"instagram": "a_clips", "youtube": "a_shorts", "facebook": "A Clips"}, "Campaign")
    accounts.switch_on(w.conn, s)
    f = tmp_path / "v.mp4"
    f.write_bytes(b"video")
    clips.approve(w.conn, clips.add(w.conn, clips.NewClip(s, "s", 0, 30, f, "My <b>title", "My caption")))
    schedule.plan(w.conn, NOW)
    w.ids = {a["platform"]: a["id"] for a in accounts.list_sets(w.conn)[0]["accounts"]}
    yield w
    w.conn.close()
    server.shutdown()
    server.server_close()


def account(w, platform):
    return next(a for a in accounts.list_sets(w.conn)[0]["accounts"] if a["platform"] == platform)


def post(w, platform="youtube"):
    return dict(w.conn.execute("SELECT * FROM posts WHERE platform = ?", (platform,)).fetchone())


def finished(w, platform="youtube"):
    for _ in range(200):
        if post(w, platform)["state"] not in ("scheduled", "posting"):
            break
        time.sleep(0.01)
    return post(w, platform)


def begin(w, path, **fields):
    r = w.press(path, **fields)
    assert r.status == 303
    return urlsplit(r.headers["Location"]), {k: v[0] for k, v in parse_qs(urlsplit(r.headers["Location"]).query).items()}


def test_app_details_go_to_the_keychain_only(world):
    world.press("/google-app", client="id.apps", secret="GSECRET")
    world.press("/meta-app", client="77", secret="MSECRET", config="")
    assert world.keys.get("google-app") == {"id": "id.apps", "secret": "GSECRET"}
    assert world.keys.get("meta-app") == {"id": "77", "secret": "MSECRET", "config": ""}
    html = world.html()
    assert "GSECRET" not in html and "MSECRET" not in html
    assert b"SECRET" not in b"".join(p.read_bytes() for p in world.server.db_path.parent.glob("p.db*"))


def test_youtube_sign_in_connects_the_right_channel(world):
    world.keys.put("google-app", {"id": "g", "secret": "s"})
    where, q = begin(world, "/sign-in/youtube", id=world.ids["youtube"])
    assert where.hostname == "accounts.google.com"
    assert q["redirect_uri"] == f"http://127.0.0.1:{world.port}/signed-in/youtube"
    world.platform.on("POST", "/token", (200, {"access_token": "a", "refresh_token": "r"}))
    world.platform.on("GET", "/youtube/v3/channels", (200, {"items": [{"id": "UC1", "snippet": {"customUrl": "@A_Shorts"}}]}))
    r, _ = world.get(f"/signed-in/youtube?state={q['state']}&code=c")
    assert r.status == 303
    assert account(world, "youtube")["remote_id"] == "UC1"
    assert world.keys.get("youtube:UC1") == {"refresh": "r"}
    world.get(f"/signed-in/youtube?state={q['state']}&code=c")  # the same link again does nothing
    assert "Start the sign-in again" in world.html()


def test_the_wrong_channel_is_refused(world):
    world.keys.put("google-app", {"id": "g", "secret": "s"})
    _, q = begin(world, "/sign-in/youtube", id=world.ids["youtube"])
    world.platform.on("POST", "/token", (200, {"access_token": "a", "refresh_token": "r"}))
    world.platform.on("GET", "/youtube/v3/channels", (200, {"items": [{"id": "UC2", "snippet": {"customUrl": "@personal"}}]}))
    world.get(f"/signed-in/youtube?state={q['state']}&code=c")
    assert account(world, "youtube")["remote_id"] is None
    assert world.keys.get("youtube:UC2") is None
    html = world.html()
    assert "@personal" in html and "@a_shorts" in html


def test_a_sign_in_nobody_started_is_refused(world):
    world.get("/signed-in/youtube?state=made-up&code=c")
    assert world.platform.asked == []
    assert account(world, "youtube")["remote_id"] is None


def test_one_meta_sign_in_connects_instagram_and_facebook(world):
    world.keys.put("meta-app", {"id": "77", "secret": "s", "config": ""})
    _, q = begin(world, "/sign-in/meta")
    assert q["redirect_uri"] == f"http://localhost:{world.port}/signed-in/meta"
    world.platform.on("GET", f"{V}/oauth/access_token", (200, {"access_token": "t"}))
    world.platform.on("GET", f"{V}/me/accounts", (200, {"data": [
        {"id": "pg1", "name": "a clips", "access_token": "pt", "tasks": ["CREATE_CONTENT"],
         "instagram_business_account": {"id": "ig1", "username": "a_clips"}},
        {"id": "pg2", "name": "Family", "access_token": "private", "tasks": ["CREATE_CONTENT"]}]}))
    world.get(f"/signed-in/meta?state={q['state']}&code=c")
    assert (account(world, "instagram")["remote_id"], account(world, "facebook")["remote_id"]) == ("ig1", "pg1")
    assert world.keys.get("facebook:pg2") is None  # a Page that isn't in the list is left alone


def connect(w, platform="youtube"):
    accounts.connected(w.conn, w.ids[platform], f"r-{platform}")


def test_confirm_page_shows_exactly_what_will_happen_and_sends_nothing(world):
    connect(world)
    assert f'/test/{post(world)["id"]}' in world.html()
    r, body = world.get(f"/test/{post(world)['id']}")
    html = body.decode()
    assert r.status == 200
    assert "@a_shorts" in html and "My btitle" in html and "My caption" in html and "Private" in html
    assert world.senders["youtube"].sent == []


def test_yes_posts_once_and_shows_the_link(world):
    connect(world)
    p = post(world)
    world.press("/test-post", id=p["id"], visibility="private", sure="yes")
    assert finished(world)["state"] == "posted"
    world.press("/test-post", id=p["id"], visibility="private", sure="yes")
    assert world.senders["youtube"].sent == [("r-youtube", "My <b>title", "My caption", "private")]
    assert 'href="https://example.test/1"' in world.html()


def test_without_the_tick_nothing_is_posted(world):
    connect(world)
    world.press("/test-post", id=post(world)["id"], visibility="private")
    time.sleep(0.05)
    assert world.senders["youtube"].sent == [] and post(world)["state"] == "scheduled"


def test_a_test_cannot_have_a_made_up_visibility(world):
    connect(world)
    world.press("/test-post", id=post(world)["id"], visibility="oops", sure="yes")
    time.sleep(0.05)
    assert world.senders["youtube"].sent == []


def test_reels_confirm_page_says_it_is_public(world):
    connect(world, "instagram")
    html = world.get(f"/test/{post(world, 'instagram')['id']}")[1].decode()
    assert "Everyone can see it" in html and "Private" not in html
    assert "Development mode" not in html  # Meta's Business apps have none, so never promise a hidden test


def test_meta_steps_are_on_the_page(world):
    html = world.html()
    assert "Create a Facebook Page" in html
    assert "http://localhost:8420/signed-in/meta" in html
    assert all(s in html for s in meta.SCOPES)


def test_not_ready_goes_back_with_the_reason(world):
    r, _ = world.get(f"/test/{post(world)['id']}")
    assert r.status == 303
    assert "Sign in to this account first." in world.html()


def test_scheduled_posting_switch(world):
    connect(world)
    world.press("/live-on", id=world.ids["youtube"])
    assert account(world, "youtube")["live"] is False
    world.conn.execute("UPDATE accounts SET tested = 1")
    world.conn.commit()
    world.press("/live-on", id=world.ids["youtube"])
    assert account(world, "youtube")["live"] is True
    world.press("/live-off", id=world.ids["youtube"])
    assert account(world, "youtube")["live"] is False


def test_unsure_posts_ask_the_owner(world):
    p = post(world)
    world.conn.execute("UPDATE posts SET state = 'unsure', error = 'Dropped.' WHERE id = ?", (p["id"],))
    world.conn.commit()
    assert re.search("may or may not be on YouTube", world.html())
    world.press("/settle", id=p["id"], there="yes")
    assert post(world)["state"] == "posted"


def test_only_web_links_are_shown_as_links(world):
    world.conn.execute("UPDATE posts SET state = 'posted', url = 'javascript:alert(1)' WHERE platform = 'youtube'")
    world.conn.commit()
    assert "javascript:" not in world.html()


def test_a_locked_keychain_is_explained(world, monkeypatch):
    def locked(name, value):
        raise keys.NotSaved("The Mac's Keychain did not save the key. Unlock it and try again.")
    monkeypatch.setattr(world.keys, "put", locked)
    world.press("/google-app", client="id", secret="x")
    assert "Unlock it and try again" in world.html()


def test_a_strange_answer_during_sign_in_is_explained(world):
    world.keys.put("meta-app", {"id": "77", "secret": "s", "config": ""})
    _, q = begin(world, "/sign-in/meta")
    world.platform.on("GET", f"{V}/oauth/access_token", (200, {}))
    r, _ = world.get(f"/signed-in/meta?state={q['state']}&code=c")
    assert r.status == 303
    assert "unexpected answer" in world.html()


def test_the_schedule_keeps_running_after_a_surprise(world, monkeypatch):
    turns = []

    def tick(conn, now):
        turns.append(now)
        raise RuntimeError("surprise")
    monkeypatch.setattr(world.server.poster, "tick", tick)
    threading.Thread(target=world.server.run_schedule, args=(0.01,), daemon=True).start()
    for _ in range(100):
        if len(turns) > 1:
            break
        time.sleep(0.01)
    assert len(turns) > 1
    assert "The schedule hit a problem" in world.html()


def test_without_app_details_the_account_points_to_the_missing_step(world):
    html = world.html()
    assert 'href="#google"' in html and 'href="#meta"' in html
    assert "/sign-in/youtube" not in html and "/sign-in/meta" not in html
    assert '<details id="google" open>' in html and '<details id="meta" open>' in html


def test_saved_app_details_bring_back_the_sign_in_button(world):
    r = world.press("/google-app", client="id", secret="x")
    assert r.headers["Location"] == "/#accounts"
    html = world.html()
    assert "/sign-in/youtube" in html and '<details id="google">' in html


def test_pressing_sign_in_too_early_goes_to_the_missing_step(world):
    r = world.press("/sign-in/youtube", id=world.ids["youtube"])
    assert r.headers["Location"] == "/#google"
    assert "Add your Google app details first" in world.html()
    assert world.press("/sign-in/meta").headers["Location"] == "/#meta"


def test_a_signed_in_account_in_a_set_that_is_off_says_so(world):
    connect(world)
    accounts.switch_off(world.conn, 1)
    assert "Switch this set on, under Needs you" in world.html()
