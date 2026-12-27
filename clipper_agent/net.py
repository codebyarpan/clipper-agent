"""One plain web request. It never follows redirects and never puts an address or a key in an error."""
from __future__ import annotations

import http.client
import json
from dataclasses import dataclass
from pathlib import Path
from threading import local
from urllib.parse import urlencode, urlsplit


class Unreachable(Exception):
    """No answer came back, so whether the request arrived is not known."""


@dataclass
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict:
        try:
            data = json.loads(self.body)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}


def call(method: str, url: str, headers: dict[str, str] | None = None, body: bytes | Path | None = None,
         start: int = 0, timeout: float = 120) -> Reply:
    """`body` may be a file, sent from byte `start`."""
    u = urlsplit(url)
    kind = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    link = kind(u.netloc, timeout=timeout)
    headers = dict(headers or {})
    opened = None
    try:
        if isinstance(body, Path):
            opened = open(body, "rb")
            opened.seek(start)
            headers["Content-Length"] = str(body.stat().st_size - start)
        link.request(method, u.path + (f"?{u.query}" if u.query else ""), opened or body, headers)
        r = link.getresponse()
        return Reply(r.status, {k.lower(): v for k, v in r.getheaders()}, r.read())
    except (OSError, http.client.HTTPException) as e:
        raise Unreachable(type(e).__name__) from None
    finally:
        link.close()
        if opened:
            opened.close()


def post_form(url: str, fields: dict[str, str], headers: dict[str, str] | None = None) -> Reply:
    return call("POST", url, {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})},
                urlencode(fields).encode())


class Kept:
    """Many small requests to one place: each thread keeps its line open, and opens a new one if it drops."""
    def __init__(self) -> None:
        self._mine = local()

    def close(self) -> None:
        if getattr(self._mine, "link", None):
            self._mine.link.close()
        self._mine.link = None

    def call(self, method: str, url: str, headers: dict[str, str], body: bytes, timeout: float = 30) -> Reply:
        u = urlsplit(url)
        for fresh in (False, True):
            if fresh or getattr(self._mine, "at", None) != u.netloc:
                self.close()
            if not self._mine.link:
                kind = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
                self._mine.link, self._mine.at, fresh = kind(u.netloc, timeout=timeout), u.netloc, True
            try:
                self._mine.link.request(method, u.path, body, headers)
                r = self._mine.link.getresponse()
                return Reply(r.status, {k.lower(): v for k, v in r.getheaders()}, r.read())
            except (OSError, http.client.HTTPException) as e:
                self.close()
                if fresh:
                    raise Unreachable(type(e).__name__) from None
        raise AssertionError("not reached")
