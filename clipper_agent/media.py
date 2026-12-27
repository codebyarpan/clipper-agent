"""Fetches only the parts of a stream that matter, and turns speech into text on this Mac."""
from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import tools
from .tools import ToolFailed

MODEL = "mlx-community/whisper-large-v3-turbo"
GAP = 8  # seconds without a word before that stretch is listened to again
QUIET = ("-hide_banner", "-loglevel", "error", "-nostdin", "-y")


@dataclass(frozen=True)
class Line:
    start: float
    end: float
    text: str


class Media:
    def __init__(self, run: Callable = tools.run):
        self.run = run

    def sound(self, address: str, start: float, end: float, to: Path) -> None:
        self.run("ffmpeg", *QUIET, "-ss", f"{start:g}", "-i", address, "-t", f"{end - start:g}", "-vn", "-ac", "1", "-ar", "16000",
                 str(to), timeout=300)

    def preview(self, address: str, start: float, end: float, to: Path) -> None:
        self.run("ffmpeg", *QUIET, "-ss", f"{start:g}", "-i", address, "-t", f"{end - start:g}", "-c:v", "libx264", "-preset", "veryfast",
                 "-crf", "26", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(to), timeout=300)
        if not to.is_file() or to.stat().st_size < 1000:
            raise ToolFailed("A preview came out empty.")

    def speech(self, parts: list[tuple[Path, float]], lengths: list[float]) -> list[list[Line]]:
        """`parts` are sound files and the second of the stream each one starts at; `lengths` are how long they are."""
        heard = []
        with tempfile.TemporaryDirectory() as out:
            for (path, offset), length in zip(parts, lengths, strict=True):
                lines = self._heard(path, Path(out))
                edges = [0.0, *(t for x in lines for t in (x.start, x.end)), length]
                gaps = [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a >= GAP]
                if gaps:  # the model sometimes skips a stretch where people are talking
                    again = ",".join(f"{t:g}" for g in gaps for t in g)
                    lines += [x for x in self._heard(path, Path(out), "--clip-timestamps", again)
                              if any(a - 1 <= x.start and x.end <= b + 1 for a, b in gaps)]
                heard.append([Line(round(offset + x.start, 1), round(offset + x.end, 1), x.text)
                              for x in sorted(lines, key=lambda x: x.start)])
        return heard

    def _heard(self, path: Path, out: Path, *more: str) -> list[Line]:
        """One file each time: given several, mlx_whisper saves them all under the first one's name."""
        self.run("mlx_whisper", str(path), "--model", MODEL, "--output-format", "json", "--output-dir", str(out),
                 "--verbose", "False", "--condition-on-previous-text", "False", "--word-timestamps", "True",
                 "--hallucination-silence-threshold", "2", *more, timeout=900)
        answer = out / f"{path.stem}.json"
        try:
            found = json.loads(answer.read_text(encoding="utf-8"))["segments"]
            answer.unlink()
        except (OSError, ValueError, KeyError):
            raise ToolFailed("The speech in one part could not be read.") from None
        return [Line(s["start"], s["end"], s["text"].strip()) for s in found if s["text"].strip()]
