"""Access keys live in the Mac's Keychain, never in the database, the repo or a log."""
from __future__ import annotations

import base64
import json
import subprocess


class NotSaved(RuntimeError):
    """The Keychain refused, for example because it is locked."""


class Keychain:
    def __init__(self, service: str = "clipper-agent"):
        self.service = service

    def _run(self, args: list[str], typed: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["/usr/bin/security", *args], input=typed.encode() if typed else None,
                              capture_output=True, timeout=60)

    def get(self, name: str) -> dict | None:
        r = self._run(["find-generic-password", "-s", self.service, "-a", name, "-w"])
        return json.loads(base64.b64decode(r.stdout)) if r.returncode == 0 else None

    def put(self, name: str, value: dict) -> None:
        secret = base64.b64encode(json.dumps(value).encode()).decode()
        # Typed into the tool rather than passed to it, because other programs can read a command line.
        self._run(["-i"], f'add-generic-password -U -s "{self.service}" -a "{name}" -w "{secret}"\n')
        if self.get(name) != value:
            raise NotSaved("The Mac's Keychain did not save the key. Unlock it and try again.")

    def remove(self, name: str) -> None:
        self._run(["delete-generic-password", "-s", self.service, "-a", name])
