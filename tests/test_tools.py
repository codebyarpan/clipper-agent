import os

import pytest

from clipper_agent import tools


@pytest.fixture
def bin(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIPPER_TOOLS", str(tmp_path))

    def make(name, script):
        f = tmp_path / name
        f.write_text("#!/bin/sh\n" + script)
        os.chmod(f, 0o755)
    return make


def test_a_tool_gets_its_words_and_gives_its_answer(bin):
    bin("echoer", 'cat; echo " $1"')
    assert tools.run("echoer", "b; rm x", stdin="a") == "a b; rm x\n"


def test_a_missing_tool_says_which_and_where_to_look(bin):
    with pytest.raises(tools.ToolFailed, match="no-such-tool isn't installed.*README"):
        tools.run("no-such-tool")


def test_a_failing_tool_gives_its_last_line_without_web_addresses(bin):
    bin("bad", "echo first >&2; echo 'could not open https://x.example/secret?token=1 today' >&2; exit 3")
    with pytest.raises(tools.ToolFailed) as e:
        tools.run("bad")
    assert str(e.value) == "bad stopped: could not open (address) today"


def test_a_stuck_tool_is_ended(bin):
    bin("stuck", "exec sleep 20")
    with pytest.raises(tools.ToolFailed, match="took too long"):
        tools.run("stuck", timeout=0.2)
