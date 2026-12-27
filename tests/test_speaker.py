import json
import wave

import pytest

from clipper_agent import speaker
from clipper_agent.tools import ToolFailed


def wav(path, seconds):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        w.writeframes(b"\0\0" * int(24000 * seconds))


def test_each_line_becomes_a_sound_file_of_known_length(tmp_path):
    seen = []

    def run(name, *args, stdin="", **kw):
        seen.append((name, args))
        for n, line in enumerate(json.loads(stdin)["lines"]):
            wav(tmp_path / f"voice{n}.wav", len(line))
    got = speaker.Speaker(run=run).speak(["ab", "abc"], tmp_path)
    assert got == [(tmp_path / "voice0.wav", 2.0), (tmp_path / "voice1.wav", 3.0)]
    assert seen[0][0] == "uv" and "--offline" in seen[0][1]  # never fetches anything by surprise


def test_nothing_to_say_starts_nothing(tmp_path):
    assert speaker.Speaker(run=None).speak([], tmp_path) == []


def test_a_voice_that_made_nothing_is_a_failure(tmp_path):
    with pytest.raises(ToolFailed, match="voice"):
        speaker.Speaker(run=lambda *a, **k: "").speak(["x"], tmp_path)
