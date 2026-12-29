import json
from urllib.parse import parse_qs, urlsplit

import pytest

from clipper_agent import youtube
from clipper_agent.posting import NotPosted, Unsure
from tests.platforms import DROP, MemoryKeys

UPLOAD = "/upload/youtube/v3/videos"


@pytest.fixture
def yt(platform):
    keys = MemoryKeys(**{"google-app": {"id": "app.example", "secret": "s3"}, "youtube:UC1": {"refresh": "r1"}})
    platform.on("POST", "/token", (200, {"access_token": "fresh"}))
    platform.on("POST", UPLOAD, (200, {}, {"Location": f"{platform.url}/session/1"}))
    platform.on("PUT", "/session/1", (200, {"id": "vid1", "status": {"privacyStatus": "private"}}))
    return youtube.YouTube(keys, sign_in=f"{platform.url}/auth", token=f"{platform.url}/token", api=platform.url, wait=0)


def test_upload_sends_the_file_and_the_text(yt, platform, video):
    assert yt.send("UC1", video, "My title 😭", "Caption #tag", "private") == ("vid1", "https://www.youtube.com/shorts/vid1")
    [start] = platform.calls("POST", UPLOAD)
    sent = json.loads(start["body"])
    assert (sent["snippet"]["title"], sent["snippet"]["description"]) == ("My title 😭", "Caption #tag")
    assert sent["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False}
    assert start["headers"]["x-upload-content-length"] == str(video.stat().st_size)
    assert start["headers"]["authorization"] == "Bearer fresh"
    assert platform.calls("PUT", "/session/1")[0]["body"] == video.read_bytes()


def test_characters_youtube_refuses_are_removed(yt, platform, video):
    yt.send("UC1", video, "I <3 this", "a > b", "private")
    sent = json.loads(platform.calls("POST", UPLOAD)[0]["body"])["snippet"]
    assert (sent["title"], sent["description"]) == ("I 3 this", "a  b")


def test_a_title_over_100_characters_is_refused_before_sending(yt, platform, video):
    with pytest.raises(NotPosted, match="100"):
        yt.send("UC1", video, "x" * 101, "", "public")
    assert platform.asked == []


def test_a_dropped_upload_carries_on_where_it_stopped(yt, platform, video):
    platform.on("PUT", "/session/1", (308, None, {"Range": "bytes=0-99"}), (308, None, {"Range": "bytes=0-99"}),
                (201, {"id": "vid1", "status": {"privacyStatus": "public"}}))
    assert yt.send("UC1", video, "T", "", "public")[0] == "vid1"
    first, ask, rest = platform.calls("PUT", "/session/1")
    size = video.stat().st_size
    assert ask["headers"]["content-range"] == f"bytes */{size}"
    assert rest["headers"]["content-range"] == f"bytes 100-{size - 1}/{size}"
    assert rest["body"] == video.read_bytes()[100:]


def test_a_lost_answer_is_looked_up_not_sent_again(yt, platform, video):
    platform.on("PUT", "/session/1", DROP, (200, {"id": "vid1", "status": {"privacyStatus": "public"}}))
    assert yt.send("UC1", video, "T", "", "public")[0] == "vid1"
    assert len(platform.calls("POST", UPLOAD)) == 1


def test_if_it_never_answers_we_are_unsure(yt, platform, video):
    platform.on("PUT", "/session/1", DROP)
    with pytest.raises(Unsure):
        yt.send("UC1", video, "T", "", "public")


def test_public_when_private_was_asked_is_reported(yt, platform, video):
    platform.on("PUT", "/session/1", (200, {"id": "vid1", "status": {"privacyStatus": "public"}}))
    with pytest.raises(Unsure, match="public"):
        yt.send("UC1", video, "T", "", "private")


@pytest.mark.parametrize("status,reason,kind", [
    (401, "authError", "sign_in"), (403, "uploadLimitExceeded", None), (503, "backendError", "retry"),
    (403, "authenticatedUserAccountSuspended", "warning"), (400, "invalidTitle", None)])
def test_refusals_are_told_apart(yt, platform, video, status, reason, kind):
    platform.on("POST", UPLOAD, (status, {"error": {"message": "Why", "errors": [{"reason": reason}]}}))
    with pytest.raises(NotPosted) as e:
        yt.send("UC1", video, "T", "", "public")
    assert [k for k in ("sign_in", "retry", "warning") if getattr(e.value, k)] == ([kind] if kind else [])


def test_expired_sign_in(yt, platform, video):
    platform.on("POST", "/token", (400, {"error": "invalid_grant"}))
    with pytest.raises(NotPosted) as e:
        yt.send("UC1", video, "T", "", "public")
    assert e.value.sign_in


def test_no_internet_is_a_retry(yt, platform, video):
    platform.on("POST", "/token", DROP)
    with pytest.raises(NotPosted) as e:
        yt.send("UC1", video, "T", "", "public")
    assert e.value.retry


def test_sign_in_page_asks_for_lasting_access_and_the_right_channel(yt):
    q = {k: v[0] for k, v in parse_qs(urlsplit(yt.sign_in_url("http://127.0.0.1:1/x", "st", "ver" * 20)).query).items()}
    assert (q["client_id"], q["state"], q["access_type"], q["code_challenge_method"]) == ("app.example", "st", "offline", "S256")
    assert q["prompt"] == "consent select_account"
    assert set(q["scope"].split()) == {"https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"}
    assert "ver" * 20 not in q["code_challenge"] and "s3" not in str(q)


def test_finishing_sign_in_says_which_channel_it_is(yt, platform):
    platform.on("POST", "/token", (200, {"access_token": "a", "refresh_token": "r9"}))
    platform.on("GET", "/youtube/v3/channels", (200, {"items": [{"id": "UC9", "snippet": {"title": "A", "customUrl": "@a_clips"}}]}))
    assert yt.finish("code", "http://127.0.0.1:1/x", "ver") == ("UC9", "a_clips", {"refresh": "r9"})


VIDEOS = "/youtube/v3/videos"


def video_row(vid="v1", views="1200", privacy="public", upload="processed", **more):
    status = {"privacyStatus": privacy, "uploadStatus": upload, **more.pop("status", {})}
    return {"id": vid, "statistics": {"viewCount": views, "likeCount": "30", "commentCount": "4"}, "status": status, "contentDetails": more}


def test_views_come_with_how_the_video_stands(yt, platform):
    platform.on("GET", VIDEOS, (200, {"items": [video_row(), video_row("v2", "7", "private")]}))
    seen = yt.stats("UC1", ["v1", "v2", "v3"])
    assert (seen["v1"].views, seen["v1"].likes, seen["v1"].comments, seen["v1"].public, seen["v1"].trouble) == (1200, 30, 4, True, None)
    assert (seen["v2"].views, seen["v2"].public) == (7, False)
    assert seen["v3"].gone and not seen["v3"].public  # YouTube leaves out what is no longer there
    [asked] = platform.calls("GET", VIDEOS)
    assert asked["query"]["id"] == "v1,v2,v3" and asked["headers"]["authorization"] == "Bearer fresh"


def test_youtube_is_asked_for_50_videos_at_a_time(yt, platform):
    platform.on("GET", VIDEOS, (200, {"items": []}))
    yt.stats("UC1", [f"v{n}" for n in range(51)])
    assert [len(c["query"]["id"].split(",")) for c in platform.calls("GET", VIDEOS)] == [50, 1]


@pytest.mark.parametrize("row, words, warning, public", [
    (video_row(upload="rejected", status={"rejectionReason": "copyright"}), "copyright", True, False),
    (video_row(upload="rejected", status={"rejectionReason": "length"}), "too long", False, False),
    (video_row(upload="failed", status={"failureReason": "codec"}), "could not process", False, False),
    (video_row(contentRating={"ytRating": "ytAgeRestricted"}), "adults", False, True),
    (video_row(regionRestriction={"blocked": ["US", "CA"]}), "blocked in 2 countries", False, True),
    (video_row(regionRestriction={"allowed": []}), "blocked everywhere", False, True),
    (video_row(regionRestriction={"allowed": ["IN"]}), "only be watched in 1 country", False, True),
    (video_row(regionRestriction={"blocked": []}), None, False, True)])
def test_what_youtube_did_to_a_video_is_said_plainly(yt, platform, row, words, warning, public):
    platform.on("GET", VIDEOS, (200, {"items": [row]}))
    v = yt.stats("UC1", ["v1"])["v1"]
    assert (words in v.trouble) if words else v.trouble is None
    assert (v.warning, v.public) == (warning, public)


def test_hidden_or_missing_counts_are_unknown_not_zero(yt, platform):
    row = video_row()
    row["statistics"] = {}
    platform.on("GET", VIDEOS, (200, {"items": [row]}))
    v = yt.stats("UC1", ["v1"])["v1"]
    assert (v.views, v.likes, v.comments) == (None, None, None)


def test_an_answer_without_a_list_is_never_read_as_every_video_gone(yt, platform):
    platform.on("GET", VIDEOS, (200, {}))
    with pytest.raises(NotPosted) as e:
        yt.stats("UC1", ["v1"])
    assert e.value.retry
    platform.on("GET", VIDEOS, (403, {"error": {"message": "Closed", "errors": [{"reason": "channelSuspended"}]}}))
    with pytest.raises(NotPosted) as e:
        yt.stats("UC1", ["v1"])
    assert e.value.warning
