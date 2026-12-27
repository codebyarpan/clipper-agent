"""Finished streams on Twitch, and what chat said during them. Only reads what any visitor can see."""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

from . import net, tools
from .tools import ToolFailed

VISITOR = "ue6666qo983tsx6so1t0vnawi233wa"  # Twitch's own id for people who aren't signed in; not a secret
CHAT = ("query($id:ID!,%s){video(id:$id){comments(%s){edges{cursor node{id contentOffsetSeconds message{fragments{text}}}}"
        "pageInfo{hasNextPage}}}}")
FROM_SECOND, FROM_MARKER = CHAT % ("$at:Int", "contentOffsetSeconds:$at"), CHAT % ("$after:Cursor", "after:$after")
READERS = 4
PAUSES = (2, 5, 10, 20, 0)  # seconds
PICTURE = 480  # tall enough to judge a moment, small enough to keep


def channel(typed: str) -> str:
    name = re.sub(r"^(https?://)?((www|m)\.)?twitch\.tv/", "", typed.strip().lower())
    name = re.split(r"[/?#]", name.removeprefix("@"))[0] if "twitch.tv/" in typed.lower() else name.removeprefix("@")
    if not re.fullmatch(r"[a-z0-9_]{1,25}", name):
        raise ValueError("Only Twitch channels can be watched for now. Type it like twitch.tv/name.")
    return f"twitch.tv/{name}"


@dataclass(frozen=True)
class Listed:
    video: str
    title: str
    seconds: int


@dataclass(frozen=True)
class Stream:
    title: str
    seconds: int
    live: bool
    sound: str
    picture: str
    best: str = ""


class Twitch:
    def __init__(self, run: Callable = tools.run, call: Callable | None = None, wait: Callable = time.sleep):
        self.run, self.call, self.wait = run, call or net.Kept().call, wait

    def _ask(self, *args: str) -> dict:
        try:
            return json.loads(self.run("yt-dlp", "--ignore-config", "--no-warnings", "-J", *args, timeout=120))
        except ValueError:
            raise ToolFailed("Twitch gave an answer that could not be read.") from None

    def recent(self, name: str, count: int = 5) -> list[Listed]:
        found = self._ask("--flat-playlist", "-I", f"1:{count}", f"https://www.{name}/videos?filter=archives&sort=time")
        return [Listed(e["id"].lstrip("v"), e.get("title") or "Untitled stream", int(e.get("duration") or 0))
                for e in found.get("entries") or [] if e and re.fullmatch(r"v?\d+", str(e.get("id")))]

    def look(self, video: str) -> Stream:
        d = self._ask(f"https://www.twitch.tv/videos/{video}")
        usable = [f for f in d.get("formats") or [] if str(f.get("url")).startswith("https://")]
        pictures = sorted((f for f in usable if f.get("height") and "storyboard" not in str(f.get("format_note"))
                           and f.get("protocol") != "mhtml"), key=lambda f: f["height"])
        if not pictures:
            raise ToolFailed("This stream can't be opened. It may be for subscribers only, or deleted.")
        picture = next((f for f in pictures if f["height"] >= PICTURE), pictures[-1])
        sound = next((f for f in usable if str(f.get("format_id")).lower() == "audio_only"), picture)
        return Stream(d.get("title") or "Untitled stream", int(d.get("duration") or 0), bool(d.get("is_live")),
                      sound["url"], picture["url"],
                      next((f for f in reversed(pictures) if f["height"] <= 1080), pictures[-1])["url"])

    # ------------------------------------------------------------ chat
    def _page(self, video: str, near_end: bool, **place: int | str) -> dict | None:
        body = json.dumps({"query": FROM_MARKER if "after" in place else FROM_SECOND,
                           "variables": {"id": video, **place}}).encode()
        empty = None
        for pause in PAUSES:
            try:
                r = self.call("POST", "https://gql.twitch.tv/gql", {"Client-ID": VISITOR, "Content-Type": "application/json"},
                              body, timeout=30)
                comments = (((r.json().get("data") or {}).get("video") or {}).get("comments") or {})
                if r.status == 200 and comments.get("edges"):
                    return comments
                empty = comments if r.status == 200 and "edges" in comments else None
            except net.Unreachable:
                empty = None
            if near_end and empty is None:
                return None  # past the last message
            if pause:  # Twitch answers with an empty page when it is asked too fast
                self.wait(pause)
        if near_end:
            return None
        raise ToolFailed("Twitch would not give the chat for this stream." if empty is None else
                         "Twitch sent no chat. Either nobody was chatting, or it was asked too often.")

    def _stretch(self, video: str, first: int, last: int, seconds: int) -> dict[str, tuple[int, str]]:
        said, at, place = {}, first, {"at": first}
        while at < last:
            page = self._page(video, at >= seconds - 60, **place)
            if not page:
                break
            for e in page["edges"]:
                n = e["node"]
                words = "".join(f.get("text") or "" for f in (n.get("message") or {}).get("fragments") or [])
                said[n["id"]] = (n["contentOffsetSeconds"], words)
            at, place = max(at, n["contentOffsetSeconds"]), {"after": e["cursor"]}
            if not page["pageInfo"]["hasNextPage"]:
                break
        return said

    def chat(self, video: str, seconds: int) -> list[tuple[int, str]]:
        """Every message as (second, text). Several stretches are read side by side."""
        edges = [seconds * n // READERS for n in range(READERS + 1)]
        with ThreadPoolExecutor(READERS) as pool:
            parts = list(pool.map(lambda e: self._stretch(video, *e, seconds), zip(edges, edges[1:])))
        whole = {k: v for p in parts for k, v in p.items()}
        return sorted(whole.values(), key=lambda m: m[0])
