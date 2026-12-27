"""One question to Claude Code. It has no tools, so nothing in a recording can make it do anything but answer."""
from __future__ import annotations

import base64
import json
import tempfile
from pathlib import Path
from typing import Callable, Sequence

from .tools import ToolFailed

MODEL = "sonnet"


def ask(run: Callable, rules: str, question: str, shape: dict, pictures: Sequence[Path] = ()) -> dict:
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.b64encode(p.read_bytes()).decode()}} for p in pictures]
    message = {"type": "user", "message": {"role": "user", "content": [*content, {"type": "text", "text": question}]}}
    with tempfile.TemporaryDirectory() as empty:
        said = run("claude", "-p", "--model", MODEL, "--safe-mode", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
                   "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--system-prompt", rules,
                   "--json-schema", json.dumps(shape), stdin=json.dumps(message) + "\n", timeout=600, cwd=Path(empty))
    for line in reversed(said.splitlines()):
        try:
            answer = json.loads(line)
        except ValueError:
            continue
        if isinstance(answer, dict) and answer.get("type") == "result":
            if answer.get("is_error"):
                raise ToolFailed("Claude could not answer this time. Its usage limit may be reached.")
            if isinstance(answer.get("structured_output"), dict):
                return answer["structured_output"]
    raise ToolFailed("Claude's answer could not be read.")
