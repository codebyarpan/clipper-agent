"""Runs the programs already on this Mac: yt-dlp, ffmpeg, mlx_whisper and claude. Never through a shell."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

HOME = Path.home()


class ToolFailed(Exception):
    """One step of finding clips did not work. The message is shown to the owner."""


def _path() -> str:
    """CLIPPER_TOOLS comes first, then the older stream-clipper's tools, then the ffmpeg that can draw text, then the usual places."""
    places = [os.environ.get("CLIPPER_TOOLS", ""), str(HOME / "stream-clipper/.venv/bin"),
              "/opt/homebrew/opt/ffmpeg-full/bin", os.environ.get("PATH", ""),
              str(HOME / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"]
    return os.pathsep.join(p for p in places if p)


def find(name: str) -> str:
    found = shutil.which(name, path=_path())
    if not found:
        raise ToolFailed(f"{name} isn't installed. The README says how to add it.")
    return found


def run(name: str, *args: str, stdin: str = "", timeout: float = 600, cwd: Path | None = None,
        extra: dict[str, str] | None = None, both: bool = False) -> str:
    """The tool's answer. `both` adds what it reported along the way."""
    found = find(name)
    try:
        r = subprocess.run([found, *args], input=stdin, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=timeout, cwd=cwd, env={**os.environ, **(extra or {}), "PATH": _path()})
    except subprocess.TimeoutExpired:
        raise ToolFailed(f"{name} took too long, so it was stopped.") from None
    if r.returncode:
        said = [line.strip() for line in (r.stderr or r.stdout).splitlines() if line.strip()] or ["no reason given"]
        raise ToolFailed(f"{name} stopped: " + re.sub(r"\S+://\S+", "(address)", said[-1])[:200])
    return r.stdout + r.stderr if both else r.stdout
