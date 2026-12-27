import base64
import json

import pytest

from clipper_agent import claude
from clipper_agent.tools import ToolFailed


def test_pictures_go_along_and_no_tools_are_on(tmp_path):
    pic, seen = tmp_path / "1.jpg", []
    pic.write_bytes(b"jpg")

    def run(name, *args, stdin="", **kw):
        seen.append((name, args, json.loads(stdin)))
        return '{"type":"system"}\nnoise\n' + json.dumps({"type": "result", "is_error": False, "structured_output": {"a": 1}})
    assert claude.ask(run, "Rules", "Question", {"type": "object"}, [pic]) == {"a": 1}
    [(name, args, sent)] = seen
    assert name == "claude" and args[args.index("--tools") + 1] == "" and "--safe-mode" in args and "--strict-mcp-config" in args
    picture, text = sent["message"]["content"]
    assert base64.b64decode(picture["source"]["data"]) == b"jpg" and text["text"] == "Question"


@pytest.mark.parametrize("said", ["", "nope", '{"type":"result","is_error":true,"result":"limit"}', '{"type":"result","structured_output":null}'])
def test_an_answer_that_cannot_be_used_is_a_failure(said):
    with pytest.raises(ToolFailed, match="Claude"):
        claude.ask(lambda *a, **k: said, "R", "Q", {})
