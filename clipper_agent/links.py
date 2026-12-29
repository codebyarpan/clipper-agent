"""The links to hand in to each campaign. The owner submits them: campaign sites don't allow bots."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from .accounts import NotAllowed

_POSTS = ("SELECT p.id, p.platform, p.at, coalesce(p.url, '') AS url, a.handle, c.title, w.campaign, w.problem, "
          "(SELECT views FROM readings r WHERE r.post_id = p.id ORDER BY day DESC LIMIT 1) AS views FROM posts p "
          "JOIN post_watch w ON w.post_id = p.id JOIN accounts a ON a.id = p.account_id JOIN clips c ON c.id = p.clip_id "
          "WHERE p.state = 'posted' ")


def ready(conn: sqlite3.Connection) -> list[dict]:
    """Posts still up and not handed in yet, one group for each campaign."""
    groups: dict[str, list[dict]] = {}
    for p in conn.execute(_POSTS + "AND w.campaign IS NOT NULL AND w.submitted IS NULL AND w.public IS NOT 0 "
                          "AND w.campaign NOT IN (SELECT campaign FROM no_links) ORDER BY w.campaign, p.at, p.id"):
        groups.setdefault(p["campaign"], []).append(dict(p))
    return [{"campaign": c, "posts": posts} for c, posts in groups.items()]


def done(conn: sqlite3.Connection, count: int = 20) -> list[dict]:
    return [dict(p) for p in conn.execute(_POSTS + "AND w.submitted IS NOT NULL ORDER BY w.submitted DESC, p.id DESC LIMIT ?", (count,))]


def submit(conn: sqlite3.Connection, posts: list[int], now: datetime) -> None:
    with conn:
        conn.executemany("UPDATE post_watch SET submitted = ? WHERE post_id = ? AND submitted IS NULL", [(now.isoformat(), p) for p in posts])


def put_back(conn: sqlite3.Connection, post_id: int) -> None:
    with conn:
        conn.execute("UPDATE post_watch SET submitted = NULL WHERE post_id = ?", (post_id,))


def wants(conn: sqlite3.Connection, campaign: str, yes: bool) -> None:
    with conn:
        conn.execute("DELETE FROM no_links WHERE campaign = ?" if yes else "INSERT OR IGNORE INTO no_links VALUES (?)", (campaign,))


def quiet(conn: sqlite3.Connection) -> list[str]:
    return [r["campaign"] for r in conn.execute("SELECT campaign FROM no_links ORDER BY campaign")]


def _read(platform: str, typed: str) -> tuple[str, str] | None:
    """The clean link, and the post's id where the link holds it."""
    typed = typed.strip()
    u = urlsplit(typed if "://" in typed else f"https://{typed}")
    host, path = (u.hostname or "").removeprefix("www.").removeprefix("m."), u.path
    if u.scheme not in ("https", "http"):
        return None
    if platform == "youtube":
        video = path[1:] if host == "youtu.be" else (parse_qs(u.query).get("v") or [""])[0] if path == "/watch" else path.removeprefix("/shorts/")
        ok = host in ("youtu.be", "youtube.com") and re.fullmatch(r"[\w-]{11}", video)
        return (f"https://www.youtube.com/shorts/{video}", video) if ok else None
    if platform == "instagram":
        m = re.fullmatch(r"(?:/[\w.]+)?/(?:reel|reels|p)/([\w-]+)/?", path)
        return (f"https://www.instagram.com/reel/{m[1]}/", "") if host == "instagram.com" and m else None
    m = re.fullmatch(r"/reel/(\d+)/?", path)
    return (f"https://www.facebook.com/reel/{m[1]}", m[1]) if host == "facebook.com" and m else None


def add(conn: sqlite3.Connection, post_id: int, typed: str) -> None:
    """The owner pastes the link of a post that went out without telling us where it is."""
    p = conn.execute("SELECT platform, url FROM posts WHERE id = ? AND state = 'posted'", (post_id,)).fetchone()
    if p is None or p["url"]:
        raise NotAllowed("This post already has its link.")
    found = _read(p["platform"], typed)
    if not found:
        raise ValueError("That is not a link to a post on this platform. Open the post and copy its link.")
    with conn:
        conn.execute("UPDATE posts SET url = ?, remote_id = ? WHERE id = ?", (*found, post_id))
