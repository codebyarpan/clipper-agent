"""One plain web request. It never follows redirects and never puts an address or a key in an error."""
from __future__ import annotations

import http.client
import json
from dataclasses import dataclass
from pathlib import Path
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
