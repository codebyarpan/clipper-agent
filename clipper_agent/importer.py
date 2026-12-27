"""Brings in clips that the older stream-clipper already finished."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from . import clips


def _captions(folder: Path) -> dict[int, str]:
    out: dict[int, str] = {}
    text = folder / "captions.txt"
    if text.exists():  # "<file.mp4> (source ...)" then the caption, or "Hook:" and "Caption:" lines
        for block in re.split(r"\n\s*\n", text.read_text(encoding="utf-8")):
            rows = [r.strip() for r in block.strip().splitlines() if r.strip()]
            number = re.match(r"(\d+)_\S*\.mp4", rows[0]) if rows else None
            if number:
                body = [r.removeprefix("Caption:").strip() for r in rows[1:] if not r.startswith("Hook:")]
                out[int(number[1])] = "\n".join(body)
    marked = folder / "CAPTIONS.md"
    if marked.exists():  # "## 01 — title" then the caption
        for part in re.split(r"^## ", marked.read_text(encoding="utf-8"), flags=re.M)[1:]:
            heading, _, body = part.partition("\n")
            number = re.match(r"(\d+)", heading)
            if number:
                out[int(number[1])] = body.strip()
    return out


def import_job(conn: sqlite3.Connection, job_dir: Path, set_id: int) -> tuple[int, list[str]]:
    """Returns how many clips were added, and why any were skipped."""
    found = json.loads((job_dir / "clips.json").read_text(encoding="utf-8"))
    captions = _captions(job_dir / "clips")
    added, skipped = 0, []
    for c in found:
        title, path = c.get("hook_title") or f"Clip {c['clip']}", Path(c["file"])
        if not path.is_file():
            skipped.append(f"{title}: the video file is missing")
            continue
        try:
            clips.add(conn, clips.NewClip(set_id, job_dir.name, c["start"], c["end"], path, title,
                                          captions.get(c["clip"], ""), c.get("text") or ""))
            added += 1
        except (clips.Duplicate, ValueError) as e:
            skipped.append(f"{title}: {e}")
    return added, skipped
