"""Makes the finished upright video with ffmpeg, and measures it on the way out."""
from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from . import captions, framing, tools
from .media import Word

if TYPE_CHECKING:
    from .director import Plan

QUIET = 0.15  # how loud the stream is under the narrator


@dataclass(frozen=True)
class Voice:
    path: Path
    start: float
    seconds: float
    text: str


@dataclass(frozen=True)
class Cut:
    start: float        # in the fetched video
    end: float
    quiet_until: float  # in the finished clip: the narrator speaks before and after these
    quiet_from: float
    good_from: float = 0             # in the finished clip: outside these the framing does not fit, so the picture is held
    good_until: float | None = None


@dataclass(frozen=True)
class Made:
    seconds: float
    width: int
    height: int
    loudness: float | None  # None: no sound at all
    black: float            # seconds
    frozen: float


class Render:
    def __init__(self, run: Callable = tools.run):
        self.run = run

    def render(self, raw: Path, cut: Cut, words: list[Word], plan: Plan, voices: list[Voice], to: Path) -> Made:
        length = cut.end - cut.start
        parts = [(max(0, at - cut.start), f) for (at, f), (after, _) in zip(plan.scenes, [*plan.scenes[1:], (cut.end, None)])
                 if after > cut.start + 0.1 and at < cut.end - 0.1] or [(0, plan.frame)]
        (_, title_y, words_y), *moves = [(at, *framing.places(f)) for at, f in parts]
        spoken = [(v.start, v.start + v.seconds, v.text) for v in voices]
        first, last = cut.good_from, length if cut.good_until is None else min(length, cut.good_until)
        held = (f"[0:v]fps=30,trim={first:.3f}:{last:.3f},setpts=PTS-STARTPTS,tpad=start_mode=clone:start_duration={first:.3f}:"
                f"stop_mode=clone:stop_duration={length - last:.3f}[full];[full]split={len(parts)}"
                + "".join(f"[full{n}]" for n in range(len(parts))) + ";")
        for n, (at, f) in enumerate(parts):
            end = parts[n + 1][0] if n + 1 < len(parts) else length + 1
            held += f"[full{n}]trim={at:.3f}:{end:.3f},setpts=PTS-STARTPTS[wide{n}];{framing.graph(f, str(n))};"
        held += "".join(f"[tall{n}]" for n in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=0[tall]"
        sound = [f"[0:a]aresample=48000,aformat=channel_layouts=stereo,"
                 f"volume='if(lt(t,{cut.quiet_until:.2f})+gt(t,{cut.quiet_from:.2f}),{QUIET},1)':eval=frame[s0]"]
        for n, v in enumerate(voices, 1):
            sound.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,volume=1.6,adelay={round(v.start * 1000)}:all=1[s{n}]")
        mixed = "".join(f"[s{n}]" for n in range(len(voices) + 1))
        sound.append(f"{mixed}amix=inputs={len(voices) + 1}:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11,"
                     "aresample=48000,volumedetect[sound]")
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "words.ass").write_text(captions.write(plan.title, words, spoken, length, title_y, words_y, moves), encoding="utf-8")
            said = self.run(
                "ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-y", "-ss", f"{cut.start:.3f}", "-t", f"{length:.3f}", "-i", str(raw),
                *(x for v in voices for x in ("-i", str(v.path))), "-filter_complex",
                f"{held};[tall]blackdetect=d=1:pix_th=0.08,freezedetect=n=-50dB:d=4,ass=words.ass[picture];"
                + ";".join(sound), "-map", "[picture]", "-map", "[sound]", "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(to),
                timeout=900, cwd=Path(folder), both=True)
        about = json.loads(self.run("ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                                    "-of", "json", str(to)))
        picture = next((s for s in about["streams"] if s["codec_type"] == "video"), {})
        loud = re.search(r"mean_volume: (-?[\d.]+) dB", said)
        frozen = sum(map(float, re.findall(r"freeze_duration: ([\d.]+)", said)))
        starts = re.findall(r"freeze_start: ([\d.]+)", said)
        if len(starts) > len(re.findall(r"freeze_duration:", said)):  # still frozen when the clip ended
            frozen += length - float(starts[-1])
        return Made(float(about["format"]["duration"]), picture.get("width", 0), picture.get("height", 0),
                    float(loud[1]) if loud else None, sum(map(float, re.findall(r"black_duration:([\d.]+)", said))), round(frozen, 1))
