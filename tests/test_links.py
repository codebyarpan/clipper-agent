from datetime import timedelta

import pytest

from clipper_agent import accounts, links, posting
from tests.test_stats import NOW, World


@pytest.fixture
def world(conn, tmp_path):
    return World(conn, tmp_path)


def listed(conn):
    return {g["campaign"]: [p["id"] for p in g["posts"]] for g in links.ready(conn)}


def test_public_posts_wait_under_the_campaign_they_went_out_for(conn, world):
    a = world.post()
    world.post(NOW + timedelta(minutes=1), visibility="private")
    accounts.set_permission(conn, world.set, "Campaign Y")
    b = world.post(NOW + timedelta(minutes=2))
    assert listed(conn) == {"Campaign X": [a], "Campaign Y": [b]}
    [x, _] = links.ready(conn)
    assert x["posts"][0]["url"] == "https://example.test/1"


def test_only_the_links_that_were_shown_are_marked_and_they_can_be_put_back(conn, world):
    a, b = world.post(), world.post(NOW + timedelta(minutes=1))
    links.submit(conn, [a], NOW)
    assert listed(conn) == {"Campaign X": [b]}
    assert [p["id"] for p in links.done(conn)] == [a]
    links.put_back(conn, a)
    assert listed(conn) == {"Campaign X": [a, b]} and links.done(conn) == []


def test_a_post_that_was_taken_down_is_not_offered(conn, world):
    a = world.post()
    world.checker.check(conn, NOW)  # YouTube no longer has it
    assert listed(conn) == {} and a


def test_a_campaign_can_be_told_to_want_no_links(conn, world):
    a = world.post()
    links.wants(conn, "Campaign X", False)
    assert listed(conn) == {} and links.quiet(conn) == ["Campaign X"]
    links.wants(conn, "Campaign X", True)
    assert listed(conn) == {"Campaign X": [a]}


@pytest.fixture
def unsure(conn, world):
    """A post whose link never came back, which the owner then found on the account."""
    def make(platform):
        p = world.post(platform=platform)
        conn.execute("UPDATE posts SET state = 'unsure', url = NULL, remote_id = NULL WHERE id = ?", (p,))
        conn.execute("DELETE FROM post_watch")
        conn.commit()
        posting.settle(conn, p, True, NOW)
        return p
    return make


@pytest.mark.parametrize("platform, typed, url, remote", [
    ("youtube", "https://youtu.be/_a1B2c3D4-e?si=x", "https://www.youtube.com/shorts/_a1B2c3D4-e", "_a1B2c3D4-e"),
    ("youtube", "youtube.com/shorts/_a1B2c3D4-e", "https://www.youtube.com/shorts/_a1B2c3D4-e", "_a1B2c3D4-e"),
    ("youtube", "https://www.youtube.com/watch?app=desktop&v=_a1B2c3D4-e", "https://www.youtube.com/shorts/_a1B2c3D4-e", "_a1B2c3D4-e"),
    ("instagram", "https://www.instagram.com/reel/Cx1/?igsh=1", "https://www.instagram.com/reel/Cx1/", ""),
    ("facebook", "https://www.facebook.com/reel/123", "https://www.facebook.com/reel/123", "123")])
def test_a_missing_link_can_be_pasted(conn, unsure, platform, typed, url, remote):
    p = unsure(platform)
    assert links.ready(conn)[0]["posts"][0]["url"] == ""
    links.add(conn, p, typed)
    row = conn.execute("SELECT url, remote_id FROM posts WHERE id = ?", (p,)).fetchone()
    assert (row["url"], row["remote_id"]) == (url, remote)


@pytest.mark.parametrize("typed", ["", "https://evil.example/youtube.com/shorts/_a1B2c3D4-e", "https://youtube.com.evil.example/shorts/_a1B2c3D4-e",
                                   "https://www.youtube.com/@name", "javascript:alert(1)"])
def test_a_link_that_is_not_the_post_is_refused(conn, unsure, typed):
    p = unsure("youtube")
    with pytest.raises(ValueError):
        links.add(conn, p, typed)


def test_a_known_link_is_never_replaced(conn, world):
    p = world.post()
    with pytest.raises(accounts.NotAllowed):
        links.add(conn, p, "https://youtu.be/_a1B2c3D4-e")
