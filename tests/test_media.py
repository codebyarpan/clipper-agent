import json
from pathlib import Path

import pytest

from clipper_agent import media
from clipper_agent.media import Line
from clipper_agent.tools import ToolFailed


def test_only_the_asked_part_is_fetched(tmp_path):
    calls = []
    media.Media(run=lambda *a, **k: calls.append(a)).sound("https://v/a.m3u8", 100, 160, tmp_path / "1.wav")
    [(name, *args)] = calls
    assert name == "ffmpeg" and args.index("-ss") < args.index("-i")
    assert (args[args.index("-ss") + 1], args[args.index("-t") + 1], args[-1]) == ("100", "60", str(tmp_path / "1.wav"))


def whisper(answers):
    """Like the real one, which saves every file it is given under the first file's name."""
    def run(name, *args, **kw):
        out = Path(args[args.index("--output-dir") + 1])
        files = args[:args.index("--model")]
        for f in files:
            if Path(f).stem in answers:
                (out / f"{Path(files[0]).stem}.json").write_text(json.dumps({"segments": answers[Path(f).stem]}))
        return ""
    return run


def test_speech_comes_back_with_times_in_the_whole_stream(tmp_path):
    heard = {"1": [{"start": 1.0, "end": 2.5, "text": " Hello there."}, {"start": 3, "end": 4, "text": "  "}], "2": []}
    got = media.Media(run=whisper(heard)).speech([(tmp_path / "1.wav", 100), (tmp_path / "2.wav", 500)], [5, 5])
    assert got == [[Line(101.0, 102.5, "Hello there.")], []]


def test_a_part_that_was_not_heard_is_a_failure(tmp_path):
    with pytest.raises(ToolFailed, match="speech"):
        media.Media(run=whisper({})).speech([(tmp_path / "1.wav", 0)], [5])


def test_a_preview_that_came_out_empty_is_a_failure(tmp_path):
    with pytest.raises(ToolFailed, match="preview"):
        media.Media(run=lambda *a, **k: "").preview("https://v/480.m3u8", 0, 30, tmp_path / "p.mp4")


def test_a_long_gap_is_listened_to_once_more(tmp_path):
    asked = []

    def run(name, *args, **kw):
        again = args[args.index("--clip-timestamps") + 1] if "--clip-timestamps" in args else None
        asked.append(again)
        found = [{"start": 12, "end": 20, "text": "Skipped before."}] if again else [
            {"start": 0, "end": 4, "text": "First."}, {"start": 30, "end": 38, "text": "Last."}]
        (Path(args[args.index("--output-dir") + 1]) / "1.json").write_text(json.dumps({"segments": found}))
        return ""
    [lines] = media.Media(run=run).speech([(tmp_path / "1.wav", 100)], [40])
    assert [(x.start, x.text) for x in lines] == [(100, "First."), (112, "Skipped before."), (130, "Last.")]
    assert asked == [None, "4,30"]  # the 2 seconds at the end are too short to bother with
