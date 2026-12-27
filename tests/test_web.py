import http.client
import re
import threading
from datetime import datetime, timezone
from urllib.parse import urlencode

import pytest

from clipper_agent import accounts, clips, db, web
from tests.platforms import MemoryKeys

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


class Page:
    def __init__(self, server):
        self.server, self.port = server, server.server_address[1]

    def request(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request(method, path, body, headers or {})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def get(self, path="/", **headers):
        return self.request("GET", path, headers=headers)

    def html(self):
        return self.get()[1].decode()

    def press(self, action, key=None, **fields):
        fields["key"] = self.server.key if key is None else key
        return self.request("POST", action, urlencode(fields),
                            {"Content-Type": "application/x-www-form-urlencoded"})[0]


@pytest.fixture
def page(tmp_path):
    server = web.make_server(tmp_path / "page.db", port=0, clock=lambda: NOW, keys=MemoryKeys())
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
def clip(store, tmp_path):
    s = accounts.add_set(store, "Streamer A", ["a"], {p: f"a_{p}" for p in accounts.PLATFORMS}, "Campaign X")
    accounts.switch_on(store, s)
    f = tmp_path / "v.mp4"
    f.write_bytes(bytes(range(256)) * 4)
    return clips.add(store, clips.NewClip(s, "s", 0, 30, f, "He said \"no\" <script>alert(1)</script> 😭", "cap & tag"))


def test_title_with_html_is_shown_as_text(page, clip):
    html = page.html()
    assert "<script>alert(1)" not in html
    assert "He said &quot;no&quot; &lt;script&gt;alert(1)&lt;/script&gt; 😭" in html


def test_approve_button_schedules_the_clip(page, clip, store):
    r = page.press("/approve", id=clip, title="New title 😭", caption="new caption")
    assert r.status == 303
    c = clips.get(store, clip)
    assert (c["state"], c["title"], c["caption"]) == ("approved", "New title 😭", "new caption")
    assert store.execute("SELECT count(*) FROM posts").fetchone()[0] == 3
    html = page.html()
    assert "New title 😭" in html and "Tue 29 Dec, 6:00am" in html  # 7:30pm in New York is 6am in India


def test_reject_keeps_the_reason(page, clip, store):
    page.press("/reject", id=clip, reason="boring")
    assert clips.get(store, clip)["reject_reason"] == "boring"


def test_pause_button_stops_everything_and_resume_undoes_it(page, clip, store):
    page.press("/pause")
    assert accounts.is_paused(store)
    assert "Everything is paused" in page.html()
    page.press("/resume")
    assert not accounts.is_paused(store)


def test_action_without_the_page_key_is_refused(page, clip, store):
    assert page.press("/approve", key="wrong", id=clip, title="x", caption="").status == 403
    assert clips.get(store, clip)["state"] == "waiting"


def test_other_host_names_are_refused(page, clip):
    assert page.get("/", Host="evil.example")[0].status == 403
    assert page.get("/", Host=f"localhost:{page.port}")[0].status == 200


def test_listens_on_this_mac_only(page):
    assert page.server.server_address[0] == "127.0.0.1"


def test_video_supports_seeking(page, clip):
    r, data = page.get(f"/video/{clip}")
    assert (r.status, len(data), r.headers["Content-Type"]) == (200, 1024, "video/mp4")
    r, data = page.get(f"/video/{clip}", Range="bytes=10-19")
    assert (r.status, data, r.headers["Content-Range"]) == (206, bytes(range(10, 20)), "bytes 10-19/1024")
    r, data = page.get(f"/video/{clip}", Range="bytes=-4")
    assert (r.status, data) == (206, bytes([252, 253, 254, 255]))
    assert page.get(f"/video/{clip}", Range="bytes=5000-")[0].status == 416


def test_unknown_pages_and_clips_are_404(page):
    assert page.get("/video/99")[0].status == 404
    assert page.get("/../pyproject.toml")[0].status == 404


def test_a_refused_action_says_why_once(page, store):
    s = accounts.add_set(store, "B", ["b"], {"youtube": "b"})
    page.press("/switch-on", id=s)
    assert "Record the campaign" in page.html()
    assert "Record the campaign or the streamer&#x27;s permission first." not in page.html()


def test_add_a_set_from_the_page(page, store):
    page.press("/add-set", name="Streamer C", sources="twitch.tv/c\nyoutube.com/@c", instagram="@c_clips",
               youtube="", facebook="", permission="Campaign Y")
    [s] = accounts.list_sets(store)
    assert s["sources"] == ["twitch.tv/c", "youtube.com/@c"]
    assert [(a["platform"], a["handle"]) for a in s["accounts"]] == [("instagram", "c_clips")]
    assert "Streamer C" in page.html()


def test_flagged_clip_shows_a_warning(page, store, clip, tmp_path):
    f = tmp_path / "w.mp4"
    f.write_bytes(b"w")
    clips.add(store, clips.NewClip(1, "s2", 0, 30, f, "Fine title", transcript="my nigga"))
    assert len(re.findall("Contains a slur", page.html())) == 1


def test_page_credits_supoclip(page):
    assert "https://github.com/FujiwaraChoki/supoclip" in page.html()


def test_clearing_clips_keeps_your_place_on_the_page(page, clip):
    assert 'id="approve"' in page.html()
    assert page.press("/approve", id=clip, title="T", caption="").headers["Location"] == "/#approve"
    assert page.press("/reject", id=clip, reason="").headers["Location"] == "/#approve"
    assert page.press("/pause").headers["Location"] == "/"


def test_missing_accounts_can_be_added_from_the_page(page, store):
    s = accounts.add_set(store, "Streamer D", [], {"instagram": "d"}, "Campaign")
    html = page.html()
    assert 'aria-label="YouTube account for Streamer D"' in html
    assert 'aria-label="Instagram account for Streamer D"' not in html
    page.press("/add-account", id=s, platform="youtube", handle="@d_shorts")
    assert ("youtube", "d_shorts") in [(a["platform"], a["handle"]) for a in accounts.list_sets(store)[0]["accounts"]]
    assert 'aria-label="YouTube account for Streamer D"' not in page.html()
