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
    assert set(q["scope"].split(",")) == {"pages_show_list", "pages_read_engagement", "pages_manage_posts", "instagram_basic", "instagram_content_publish",
                                           "instagram_manage_insights", "read_insights"}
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


def insights(**values):
    return (200, {"data": [{"name": k, "period": "lifetime", "values": [{"value": v}]} for k, v in values.items()]})


GONE = (400, {"error": {"code": 100, "error_subcode": 33, "message": "Object with ID 'x' does not exist"}})


def test_instagram_views(mt, platform):
    platform.on("GET", f"{V}/m1/insights", insights(views=900, likes=20, comments=3))
    platform.on("GET", f"{V}/m1", (200, {"id": "m1"}))
    v = mt.instagram.stats("ig1", ["m1"])["m1"]
    assert (v.views, v.likes, v.comments, v.public, v.trouble) == (900, 20, 3, True, None)
    assert platform.calls("GET", f"{V}/m1/insights")[0]["query"]["metric"] == "views,likes,comments"


def test_instagram_totals_in_the_other_shape_are_read_and_no_data_is_unknown(mt, platform):
    platform.on("GET", f"{V}/m1/insights", (200, {"data": [{"name": "views", "total_value": {"value": 5}}]}))
    platform.on("GET", f"{V}/m2/insights", (200, {"data": []}))
    for m in ("m1", "m2"):
        platform.on("GET", f"{V}/{m}", (200, {"id": m}))
    seen = mt.instagram.stats("ig1", ["m1", "m2"])
    assert (seen["m1"].views, seen["m1"].likes, seen["m2"].views) == (5, None, None)


def test_facebook_views_and_likes(mt, platform):
    platform.on("GET", f"{V}/v1/video_insights", insights(fb_reels_total_plays=70, post_video_likes_by_reaction_type={"REACTION_LIKE": 4, "REACTION_LOVE": 2}))
    v = mt.facebook.stats("pg1", ["v1"])["v1"]
    assert (v.views, v.likes, v.comments, v.public, v.trouble) == (70, 6, None, True, None)


def test_a_copyright_match_is_reported(mt, platform):
    platform.on("GET", f"{V}/v1/video_insights", insights(fb_reels_total_plays=1))
    platform.on("GET", f"{V}/v1", (200, {"copyright_check_information": {"status": {"status": "complete", "matches_found": True}}}))
    v = mt.facebook.stats("pg1", ["v1"])["v1"]
    assert "copyright" in v.trouble and not v.warning


def test_one_missing_or_refused_reel_does_not_hide_the_others(mt, platform):
    platform.on("GET", f"{V}/m1", GONE)
    platform.on("GET", f"{V}/m2", (200, {"id": "m2"}))
    platform.on("GET", f"{V}/m2/insights", (400, {"error": {"code": 10, "message": "Not enough viewers"}}))
    platform.on("GET", f"{V}/m3", (200, {"id": "m3"}))
    platform.on("GET", f"{V}/m3/insights", insights(views=8))
    seen = mt.instagram.stats("ig1", ["m1", "m2", "m3"])
    assert seen["m1"].gone and "Not enough viewers" in seen["m2"].unread and seen["m2"].public and seen["m3"].views == 8


@pytest.mark.parametrize("code, kind", [(190, "sign_in"), (368, "warning"), (4, "retry")])
def test_what_concerns_the_whole_account_stops_the_look(mt, platform, code, kind):
    platform.on("GET", f"{V}/m1", (400, {"error": {"code": code, "message": "x"}}))
    with pytest.raises(NotPosted) as e:
        mt.instagram.stats("ig1", ["m1"])
    assert getattr(e.value, kind)
