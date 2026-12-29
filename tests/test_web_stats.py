import threading
from datetime import timedelta

import pytest

from clipper_agent import accounts, db, stats, web
from clipper_agent.posting import NotPosted
from tests.platforms import MemoryKeys
from tests.test_stats import DAY, NOW, World
from tests.test_web import Page


@pytest.fixture
def page(tmp_path):
    clock = {"now": NOW}
    server = web.make_server(tmp_path / "s.db", port=0, clock=lambda: clock["now"], keys=MemoryKeys())
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    p = Page(server)
    p.clock, p.conn = clock, db.connect(tmp_path / "s.db")
    p.world = World(p.conn, tmp_path)
    server.checker = p.world.checker
    yield p
    p.conn.close()
    server.shutdown()
    server.server_close()


def test_nothing_about_views_before_the_first_post(page):
    html = page.html()
    assert 'id="views"' not in html and 'id="links"' not in html


def test_views_appear_next_to_the_post_the_account_and_each_day(page):
    p = page.world.post(title="Sharks")
    for n, views in enumerate((1200, 3400)):
        page.world.shows(p, views, likes=55)
        page.clock["now"] = NOW + n * DAY
        page.server.check_once()
    html = page.html()
    posted = html[html.index('id="posted"'):html.index('id="views"')]
    assert "3,400" in posted and "55" in posted
    views = html[html.index('id="views"'):html.index('id="streams"')]
    assert "1,200" in views and "2,200" in views and "3,400" in views
    assert "3,400" in html[html.index('id="accounts"'):]


def test_check_now_wakes_the_checker(page):
    page.world.post()
    assert page.press("/check-views").getheader("Location") == "/#views"
    assert page.server.check_asked.is_set()
    page.server.check_once()
    page.server.check_once()  # asked once, read once
    assert len(page.world.on["youtube"].asked) == 1


def test_numbers_that_could_not_be_read_say_why(page):
    page.world.post()
    page.world.on["youtube"].broken = NotPosted("Meta said: <needs> read_insights")
    page.server.check_once()
    html = page.html()
    assert "Meta said: &lt;needs&gt; read_insights" in html and "Not read yet" in html


def test_a_problem_with_a_post_waits_under_needs_you_until_seen(page):
    p = page.world.post(title="Sharks")
    page.world.shows(p, 5, trouble="It is blocked in 2 countries.")
    page.server.check_once()
    needs = lambda: page.html().split('id="posted"')[0]
    assert "It is blocked in 2 countries." in needs()
    page.press("/noted", id=p)
    assert "It is blocked in 2 countries." not in needs()
    assert "It is blocked in 2 countries." in page.html()  # still beside the post


def test_links_can_be_copied_marked_and_put_back(page):
    a, b = page.world.post(title="One"), page.world.post(NOW + timedelta(minutes=1), title="Two")
    html = page.html()
    assert "2 links ready for Campaign X" in html
    assert "https://example.test/1\nhttps://example.test/2</textarea>" in html
    c = page.world.post(NOW + timedelta(minutes=2), title="Three")  # went out while the page was open
    assert page.press("/submitted", ids=f"{a},{b}").getheader("Location") == "/#links"
    html = page.html()
    assert "1 link ready for Campaign X" in html and "https://example.test/3</textarea>" in html
    page.press("/put-back", id=a)
    assert "2 links ready for Campaign X" in page.html()
    page.press("/no-links", campaign="Campaign X")
    assert "ready for Campaign X" not in page.html()
    page.press("/want-links", campaign="Campaign X")
    assert "2 links ready for Campaign X" in page.html() and c


def test_a_post_without_a_link_asks_for_it_and_is_not_copied(page):
    p = page.world.post()
    page.conn.execute("UPDATE posts SET url = NULL, remote_id = NULL")
    page.conn.commit()
    html = page.html()
    assert 'action="/add-link"' in html and 'action="/submitted"' not in html
    page.press("/add-link", id=p, link="https://youtu.be/_a1B2c3D4-e")
    assert "https://www.youtube.com/shorts/_a1B2c3D4-e</textarea>" in page.html()


def test_the_owner_can_report_a_warning_the_agent_cannot_see(page):
    a = next(a for a in accounts.list_sets(page.conn)[0]["accounts"] if a["platform"] == "youtube")
    page.press("/report-warning", id=a["id"], text="Copyright strike by email")
    assert "Copyright strike by email" in accounts.paused_platforms(page.conn)["youtube"]
    assert "YouTube is paused" in page.html()
    page.press("/report-warning", id=999, text="x")
    page.press("/report-warning", id=a["id"], text="  ")
    assert "Say what the warning was." in page.html()


def test_low_reach_shows_on_the_account(page, monkeypatch):
    page.world.post()
    monkeypatch.setattr(stats, "low_reach", lambda conn, account: True)
    assert "Low reach" in page.html()


def test_the_middle_clip_is_shown_with_how_many_it_comes_from(page):
    p = page.world.post(title="Only one")
    page.world.shows(p, 640)
    page.clock["now"] = NOW + 3 * DAY
    page.server.check_once()
    assert "640 views" in page.html() and "from 1 clip" in page.html()


def test_the_copy_button_has_its_script(page):
    r, body = page.get("/page.js")
    assert r.status == 200 and r.getheader("Content-Type").startswith("text/javascript") and b"clipboard" in body


def test_a_bad_check_is_said_and_does_not_end_the_checking(page):
    class Bad:
        def check(self, *a, **k):
            raise RuntimeError("no")
    page.server.checker = Bad()
    page.server.check_safely()
    assert "RuntimeError" in page.html()
