"""Fetches only the parts of a stream that matter, and turns speech into text on this Mac."""
from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import framing, tools
from .tools import ToolFailed

MODEL = "mlx-community/whisper-large-v3-turbo"
GAP = 8  # seconds without a word before that stretch is listened to again
JUMP = 0.14  # talking and waving stay well under this
QUIET = ("-hide_banner", "-loglevel", "error", "-nostdin", "-y")


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Line:
    start: float
    end: float
    text: str
    words: tuple[Word, ...] = ()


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

    def section(self, address: str, start: float, end: float, to: Path) -> None:
        """One part of the stream in full quality."""
        self.run("ffmpeg", *QUIET, "-ss", f"{start:g}", "-i", address, "-t", f"{end - start:g}", "-r", "30", "-c:v", "libx264", "-preset",
                 "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(to), timeout=900)

    def shape(self, path: Path) -> tuple[int, int]:
        said = self.run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path))
        try:
            width, height = said.strip().strip(",").split(",")
            return int(width), int(height)
        except ValueError:
            raise ToolFailed("The video could not be read.") from None

    def length(self, path: Path) -> float:
        said = self.run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path))
        try:
            return float(said)
        except ValueError:
            raise ToolFailed("The video could not be read.") from None

    def jumps(self, path: Path, start: float, end: float) -> list[float]:
        """When the whole picture changes at once, such as when panels move."""
        said = self.run("ffmpeg", *QUIET, "-ss", f"{start:.2f}", "-t", f"{end - start:.2f}", "-i", str(path), "-an", "-vf",
                        f"fps=10,scale=320:180,select='gt(scene,{JUMP})',metadata=print:file=-", "-f", "null", "-", timeout=120)
        return [round(start + float(t), 1) for t in re.findall(r"pts_time:([\d.]+)", said)]

    def stills(self, path: Path, times: list[float], folder: Path) -> list[Path]:
        out = []
        for n, t in enumerate(times):
            out.append(folder / f"still{n}.jpg")
            self.run("ffmpeg", *QUIET, "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1", "-vf",
                     f"scale={framing.SEEN[0]}:{framing.SEEN[1]}", "-q:v", "3", str(out[-1]), timeout=60)
        return out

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
                heard.append([Line(round(offset + x.start, 1), round(offset + x.end, 1), x.text,
                                   tuple(Word(round(offset + w.start, 2), round(offset + w.end, 2), w.text) for w in x.words))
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
        return [Line(s["start"], s["end"], s["text"].strip(), tuple(Word(w["start"], w["end"], w["word"].strip())
                                                                    for w in s.get("words") or [] if w["word"].strip()))
                for s in found if s["text"].strip()]
