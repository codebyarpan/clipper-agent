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
    """CLIPPER_TOOLS comes first, then the older stream-clipper's tools, then the usual places."""
    places = [os.environ.get("CLIPPER_TOOLS", ""), str(HOME / "stream-clipper/.venv/bin"), os.environ.get("PATH", ""),
              str(HOME / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"]
    return os.pathsep.join(p for p in places if p)


def run(name: str, *args: str, stdin: str = "", timeout: float = 600, cwd: Path | None = None) -> str:
    path = _path()
    found = shutil.which(name, path=path)
    if not found:
        raise ToolFailed(f"{name} isn't installed. The README says how to add it.")
    try:
        r = subprocess.run([found, *args], input=stdin, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=timeout, cwd=cwd, env={**os.environ, "PATH": path})
    except subprocess.TimeoutExpired:
        raise ToolFailed(f"{name} took too long, so it was stopped.") from None
    if r.returncode:
        said = [line.strip() for line in (r.stderr or r.stdout).splitlines() if line.strip()] or ["no reason given"]
        raise ToolFailed(f"{name} stopped: " + re.sub(r"\S+://\S+", "(address)", said[-1])[:200])
    return r.stdout
