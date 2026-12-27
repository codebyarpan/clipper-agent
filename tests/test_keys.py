import base64
import secrets
import subprocess
import sys

import pytest

from clipper_agent import keys


@pytest.mark.skipif(sys.platform != "darwin", reason="needs the Mac Keychain")
def test_keychain_saves_replaces_and_forgets():
    k = keys.Keychain(service=f"clipper-agent-test-{secrets.token_hex(4)}")
    tricky = {"token": 'a"b\\c $HOME `x` \n é' + "z" * 900}
    try:
        assert k.get("one") is None
        k.put("one", {"token": "first"})
        k.put("one", tricky)
        assert k.get("one") == tricky
    finally:
        k.remove("one")
    assert k.get("one") is None
    k.remove("one")  # already gone: fine


def test_says_so_when_the_keychain_did_not_save(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, b"", b"locked"))
    with pytest.raises(RuntimeError, match="did not save"):
        keys.Keychain(service="x").put("one", {"a": 1})


def test_the_secret_is_never_on_the_command_line(monkeypatch):
    seen = []
    real = subprocess.run

    def spy(cmd, **kw):
        seen.append(" ".join(cmd))
        return subprocess.CompletedProcess(cmd, 0, base64.b64encode(b'{"token": "TOPSECRET"}'), b"")
    monkeypatch.setattr(subprocess, "run", spy)
    keys.Keychain(service="x").put("one", {"token": "TOPSECRET"})
    monkeypatch.setattr(subprocess, "run", real)
    assert seen and all("TOPSECRET" not in s and "VE9QU0VDUkVU" not in s for s in seen)
