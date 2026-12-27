import json

import pytest

from clipper_agent import twitch
from clipper_agent.net import Reply, Unreachable
from clipper_agent.tools import ToolFailed


@pytest.mark.parametrize("typed", ["twitch.tv/Some_One", "https://www.twitch.tv/some_one/videos?x=1", " @some_one ", "some_one"])
def test_a_channel_can_be_typed_in_any_usual_way(typed):
    assert twitch.channel(typed) == "twitch.tv/some_one"


@pytest.mark.parametrize("typed", ["youtube.com/@a", "https://kick.com/a", "", "two words", "twitch.tv/", "--flag"])
def test_other_sites_are_refused_in_plain_words(typed):
    with pytest.raises(ValueError, match="Twitch"):
        twitch.channel(typed)


def tool(answer):
    calls = []

    def run(name, *args, **kw):
        calls.append((name, args))
        return json.dumps(answer)
    run.calls = calls
    return run


def test_recent_streams_are_listed_newest_first():
    run = tool({"entries": [{"id": "v22", "title": "New", "duration": 7200.0}, {"id": "v11", "title": None, "duration": None}, None]})
    assert twitch.Twitch(run=run).recent("twitch.tv/a") == [twitch.Listed("22", "New", 7200), twitch.Listed("11", "Untitled stream", 0)]
    [(name, args)] = run.calls
    assert name == "yt-dlp" and args[-1] == "https://www.twitch.tv/a/videos?filter=archives&sort=time"


FORMATS = [{"format_id": "Audio_Only", "url": "https://v/audio.m3u8"}, {"format_id": "160p", "height": 160, "url": "https://v/160.m3u8"},
           {"format_id": "480p", "height": 480, "url": "https://v/480.m3u8"}, {"format_id": "1080p60", "height": 1080, "url": "https://v/1080.m3u8"}]


def test_a_stream_gives_its_sound_and_a_small_picture():
    s = twitch.Twitch(run=tool({"title": "T", "duration": 7200, "is_live": False, "formats": FORMATS})).look("22")
    assert (s.title, s.seconds, s.live, s.sound, s.picture) == ("T", 7200, False, "https://v/audio.m3u8", "https://v/480.m3u8")


def test_a_stream_still_running_says_so():
    assert twitch.Twitch(run=tool({"title": "T", "duration": 60, "is_live": True, "formats": FORMATS})).look("22").live


def test_a_stream_nobody_can_open_is_a_failure():
    with pytest.raises(ToolFailed, match="can't be opened"):
        twitch.Twitch(run=tool({"title": "T", "duration": 60, "formats": []})).look("22")


class Chat:
    """Answers like Twitch: a first page starts a little before the second asked for, then each page follows a marker."""
    def __init__(self, messages, page=5, broken=(), empty=()):
        self.messages, self.page, self.broken, self.empty = messages, page, set(broken), empty

    def __call__(self, method, url, headers, body, timeout=0):
        v = json.loads(body)["variables"]
        if v.get("at") in self.broken:
            self.broken.discard(v["at"])
            raise Unreachable("TimeoutError")
        if v.get("at") in self.empty:
            return self.answer([])
        first = int(v["after"]) + 1 if "after" in v else next((i for i, m in enumerate(self.messages) if m[1] >= v["at"]), None)
        if first is None:
            return Reply(200, {}, b'{"errors":[{"message":"service error"}],"data":{"video":{"comments":null}}}')
        first = first if "after" in v else max(0, first - 1)
        return self.answer(list(enumerate(self.messages))[first:first + self.page])

    def answer(self, rows):
        edges = [{"cursor": str(n), "node": {"id": i, "contentOffsetSeconds": t, "message": {"fragments": [{"text": x[:2]}, {"text": x[2:]}]}}}
                 for n, (i, t, x) in rows]
        more = bool(rows) and rows[-1][0] + 1 < len(self.messages)
        return Reply(200, {}, json.dumps({"data": {"video": {"comments": {"edges": edges, "pageInfo": {"hasNextPage": more}}}}}).encode())


def read(chat, seconds):
    return twitch.Twitch(call=chat, wait=lambda s: None).chat("22", seconds)


def test_all_of_the_chat_is_read_once_and_in_order():
    said = [(f"m{n}", n // 2, f"text {n}") for n in range(400)]
    assert read(Chat(said, broken=[0]), 200) == [(t, x) for _, t, x in said]


def test_every_message_in_a_very_busy_second_is_read():
    said = [(f"m{n}", 10, "LOL") for n in range(50)] + [("z", 12, "after")]
    assert len(read(Chat(said), 20)) == 51


def test_an_empty_page_means_slow_down_and_ask_again():
    said = [(f"m{n}", n, f"text {n}") for n in range(600)]
    chat, waits, turn = Chat(said), [], iter(range(10_000))

    def busy(*a, **k):
        return chat.answer([]) if next(turn) % 7 in (2, 3) else chat(*a, **k)
    got = twitch.Twitch(call=busy, wait=waits.append).chat("22", 600)
    assert [t for t, _ in got] == list(range(600))
    assert waits and max(waits) >= 5


def test_no_chat_at_all_is_reported_rather_than_called_quiet():
    with pytest.raises(ToolFailed, match="no chat"):
        read(Chat([(f"m{n}", n, "x") for n in range(600)], empty=range(600)), 600)


def test_chat_that_cannot_be_read_is_a_failure_not_an_empty_chat():
    def refuse(*a, **k):
        return Reply(200, {}, b'{"data":{"video":null}}')
    with pytest.raises(ToolFailed, match="chat"):
        twitch.Twitch(call=refuse, wait=lambda s: None).chat("22", 1000)
