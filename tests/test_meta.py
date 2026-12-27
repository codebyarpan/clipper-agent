import json
from urllib.parse import parse_qs, urlsplit

import pytest

from clipper_agent import meta
from clipper_agent.posting import NotPosted, Unsure
from tests.platforms import DROP, MemoryKeys

V = "/v27.0"


@pytest.fixture
def mt(platform):
    keys = MemoryKeys(**{"meta-app": {"id": "77", "secret": "s3"}, "instagram:ig1": {"token": "pagetoken"},
                         "facebook:pg1": {"token": "pagetoken"}})
    platform.on("POST", f"{V}/ig1/media", (200, {"id": "box1", "uri": f"{platform.url}/up/box1"}))
    platform.on("POST", "/up/box1", (200, {"success": True}))
    platform.on("GET", f"{V}/box1", (200, {"status_code": "FINISHED"}))
    platform.on("POST", f"{V}/ig1/media_publish", (200, {"id": "media1"}))
    platform.on("GET", f"{V}/media1", (200, {"permalink": "https://www.instagram.com/reel/x/"}))
    platform.on("POST", f"{V}/pg1/video_reels", (200, {"video_id": "v1", "upload_url": f"{platform.url}/up/v1"}), (200, {"success": True}))
    platform.on("POST", "/up/v1", (200, {"success": True}))
    platform.on("GET", f"{V}/v1", (200, {"status": {"video_status": "ready", "publishing_phase": {"status": "complete", "publish_status": "published"}},
                                        "permalink_url": "/reel/v1/"}))
    return meta.Meta(keys, graph=platform.url, dialog=f"{platform.url}/dialog", wait=0)


def fields(call):
    return {k: v[0] for k, v in parse_qs(call["body"].decode()).items()}


def test_instagram_uploads_waits_then_publishes(mt, platform, video):
    platform.on("GET", f"{V}/box1", (200, {"status_code": "IN_PROGRESS"}), (200, {"status_code": "FINISHED"}))
    assert mt.instagram.send("ig1", video, "Title", "Caption & #tag", "public") == ("media1", "https://www.instagram.com/reel/x/")
    assert fields(platform.calls("POST", f"{V}/ig1/media")[0]) == {"media_type": "REELS", "upload_type": "resumable", "caption": "Caption & #tag"}
    up = platform.calls("POST", "/up/box1")[0]
    assert (up["headers"]["offset"], up["headers"]["file_size"], up["body"]) == ("0", str(video.stat().st_size), video.read_bytes())
    assert fields(platform.calls("POST", f"{V}/ig1/media_publish")[0]) == {"creation_id": "box1"}


def test_facebook_uploads_then_publishes(mt, platform, video):
    assert mt.facebook.send("pg1", video, "Title", "Caption", "public") == ("v1", "https://www.facebook.com/reel/v1/")
    start, finish = platform.calls("POST", f"{V}/pg1/video_reels")
    assert fields(start) == {"upload_phase": "start"}
    assert fields(finish) == {"upload_phase": "finish", "video_id": "v1", "video_state": "PUBLISHED", "description": "Caption"}


def test_the_title_is_used_when_there_is_no_caption(mt, platform, video):
    mt.instagram.send("ig1", video, "Title 😭", "", "public")
    assert fields(platform.calls("POST", f"{V}/ig1/media")[0])["caption"] == "Title 😭"


def test_keys_are_never_put_in_an_address(mt, platform, video):
    mt.instagram.send("ig1", video, "T", "C", "public")
    mt.facebook.send("pg1", video, "T", "C", "public")
    assert all("pagetoken" not in str(c["query"]) + c["path"] for c in platform.asked)
    assert all("pagetoken" in c["headers"]["authorization"] for c in platform.asked)


@pytest.mark.parametrize("name,account", [("instagram", "ig1"), ("facebook", "pg1")])
def test_private_posts_are_refused_because_meta_has_none(mt, platform, video, name, account):
    with pytest.raises(NotPosted):
        getattr(mt, name).send(account, video, "T", "C", "private")
    assert platform.asked == []


def test_instagram_lost_answer_is_looked_up(mt, platform, video):
    platform.on("POST", f"{V}/ig1/media_publish", DROP)
    platform.on("GET", f"{V}/box1", (200, {"status_code": "FINISHED"}), (200, {"status_code": "PUBLISHED"}))
    assert mt.instagram.send("ig1", video, "T", "C", "public")[0] == "box1"
    assert len(platform.calls("POST", f"{V}/ig1/media_publish")) == 1


def test_instagram_lost_answer_that_stays_unclear(mt, platform, video):
    platform.on("POST", f"{V}/ig1/media_publish", DROP)
    with pytest.raises(Unsure):
        mt.instagram.send("ig1", video, "T", "C", "public")


def test_facebook_lost_answer(mt, platform, video):
    start = (200, {"video_id": "v1", "upload_url": f"{platform.url}/up/v1"})
    platform.on("POST", f"{V}/pg1/video_reels", start, DROP)
    assert mt.facebook.send("pg1", video, "T", "C", "public")[0] == "v1"
    platform.on("POST", f"{V}/pg1/video_reels", start, DROP)
    platform.on("GET", f"{V}/v1", (200, {"status": {"publishing_phase": {"status": "not_started"}}}))
    with pytest.raises(Unsure):
        mt.facebook.send("pg1", video, "T", "C", "public")


def test_a_failed_upload_was_never_public(mt, platform, video):
    platform.on("POST", "/up/box1", DROP)
    with pytest.raises(NotPosted) as e:
        mt.instagram.send("ig1", video, "T", "C", "public")
    assert e.value.retry
    assert platform.calls("POST", f"{V}/ig1/media_publish") == []


def test_video_meta_cannot_use(mt, platform, video):
    platform.on("GET", f"{V}/box1", (200, {"status_code": "ERROR", "status": "Error: bad codec"}))
    with pytest.raises(NotPosted, match="bad codec"):
        mt.instagram.send("ig1", video, "T", "C", "public")
    platform.on("GET", f"{V}/v1", (200, {"status": {"processing_phase": {"status": "error", "error": {"message": "Resolution too low."}}}}))
    with pytest.raises(NotPosted, match="Resolution too low"):
        mt.facebook.send("pg1", video, "T", "C", "public")


@pytest.mark.parametrize("code,kind", [(190, "sign_in"), (368, "warning"), (4, "retry"), (100, None)])
def test_refusals_are_told_apart(mt, platform, video, code, kind):
    platform.on("POST", f"{V}/ig1/media", (400, {"error": {"message": "Why", "code": code}}))
    with pytest.raises(NotPosted) as e:
        mt.instagram.send("ig1", video, "T", "C", "public")
    assert [k for k in ("sign_in", "retry", "warning") if getattr(e.value, k)] == ([kind] if kind else [])


def test_sign_in_page_asks_for_posting_only(mt):
    q = {k: v[0] for k, v in parse_qs(urlsplit(mt.sign_in_url("http://localhost:1/x", "st")).query).items()}
    assert q["client_id"] == "77" and q["state"] == "st"
    assert set(q["scope"].split(",")) == {"pages_show_list", "pages_read_engagement", "pages_manage_posts", "instagram_basic", "instagram_content_publish"}
    mt.keys.put("meta-app", {"id": "77", "secret": "s3", "config": "555"})
    q = {k: v[0] for k, v in parse_qs(urlsplit(mt.sign_in_url("http://localhost:1/x", "st")).query).items()}
    assert q["config_id"] == "555" and "scope" not in q


def test_one_sign_in_finds_every_page_and_instagram_account(mt, platform):
    platform.on("GET", f"{V}/oauth/access_token", (200, {"access_token": "short"}), (200, {"access_token": "long"}))
    platform.on("GET", f"{V}/me/accounts", (200, {"data": [
        {"id": "pg1", "name": "A Clips", "username": "aclips", "access_token": "t1", "tasks": ["CREATE_CONTENT"],
         "instagram_business_account": {"id": "ig1", "username": "a_clips"}},
        {"id": "pg2", "name": "Read only", "access_token": "t2", "tasks": ["ANALYZE"]}]}))
    found = mt.finish("code", "http://localhost:1/x")
    assert found == [
        meta.Found("facebook", "pg1", ("aclips", "A Clips"), {"token": "t1"}),
        meta.Found("instagram", "ig1", ("a_clips",), {"token": "t1"})]
    assert platform.calls("GET", f"{V}/me/accounts")[0]["headers"]["authorization"] == "Bearer long"
