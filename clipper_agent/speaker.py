"""The narrator: a computer voice that runs on this Mac."""
from __future__ import annotations

import json
import wave
from pathlib import Path
from typing import Callable

from . import tools
from .tools import ToolFailed

VOICE = "af_heart"
NEEDS = ("kokoro==0.9.4", "en_core_web_sm @ https://github.com/explosion/spacy-models/releases/download/"
         "en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl")


class Speaker:
    def __init__(self, run: Callable = tools.run):
        self.run = run

    def speak(self, lines: list[str], folder: Path) -> list[tuple[Path, float]]:
        """One sound file for each line, and how many seconds it lasts."""
        if not lines:
            return []
        files = [folder / f"voice{n}.wav" for n in range(len(lines))]
        for f in files:
            f.unlink(missing_ok=True)
        self.run("uv", "run", "--offline", "--no-project", "--python", "3.12", *(x for n in NEEDS for x in ("--with", n)), "python",
                 str(Path(__file__).with_name("say.py")), stdin=json.dumps({"voice": VOICE, "folder": str(folder), "lines": lines}),
                 timeout=300, extra={"HF_HUB_OFFLINE": "1"})
        out = []
        for f in files:
            try:
                with wave.open(str(f)) as w:
                    out.append((f, w.getnframes() / w.getframerate()))
            except (OSError, EOFError, wave.Error):
                raise ToolFailed("The voice made no sound.") from None
        return out
