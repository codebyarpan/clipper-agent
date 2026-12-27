"""Account sets: one source of clips, one account on each platform. Also everything that pauses posting."""
from __future__ import annotations

import sqlite3

from . import twitch

PLATFORMS = ("instagram", "youtube", "facebook")
STEPS = (3, 6, 10)
MAX_SECONDS = 90


class NotAllowed(Exception):
    """A rule in docs/PLAN.md says no. The message is shown to the owner."""


def _get(conn: sqlite3.Connection, key: str, default: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def _put(conn: sqlite3.Connection, key: str, value: str) -> None:
    with conn:
        conn.execute("INSERT INTO settings VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                     (key, value))


# ---------------------------------------------------------------- sets
def add_set(conn: sqlite3.Connection, name: str, sources: list[str], handles: dict[str, str],
            permission: str | None = None) -> int:
    unknown = set(handles) - set(PLATFORMS)
    if unknown:
        raise ValueError(f"unknown platform: {', '.join(sorted(unknown))}")
    if not name.strip():
        raise ValueError("the set needs a name")
    if conn.execute("SELECT count(*) FROM account_sets").fetchone()[0] >= STEPS[-1]:
        raise NotAllowed(f"There are already {STEPS[-1]} sets.")
    try:
        with conn:
            set_id = conn.execute("INSERT INTO account_sets (name, permission) VALUES (?, ?)",
                                  (name.strip(), (permission or "").strip() or None)).lastrowid
            for source in dict.fromkeys(s.strip() for s in sources if s.strip()):
                conn.execute("INSERT INTO set_sources VALUES (?, ?)", (set_id, source))
            for platform, handle in handles.items():
                handle = handle.strip().lstrip("@")
                if handle:
                    conn.execute("INSERT INTO accounts (set_id, platform, handle) VALUES (?, ?, ?)",
                                 (set_id, platform, handle))
    except sqlite3.IntegrityError as e:
        raise NotAllowed("That name or account is already in another set.") from e
    return set_id


def add_account(conn: sqlite3.Connection, set_id: int, platform: str, handle: str) -> None:
    handle = handle.strip().lstrip("@").strip()
    if platform not in PLATFORMS:
        raise ValueError(f"unknown platform: {platform}")
    if not handle:
        raise ValueError("Type the account name.")
    try:
        with conn:
            conn.execute("INSERT INTO accounts (set_id, platform, handle) VALUES (?, ?, ?)", (set_id, platform, handle))
    except sqlite3.IntegrityError as e:
        raise NotAllowed("That account is already in use, or this set already has one there.") from e


def add_source(conn: sqlite3.Connection, set_id: int, typed: str) -> None:
    channel = twitch.channel(typed)
    other = conn.execute("SELECT 1 FROM set_sources WHERE lower(source) = ? AND set_id != ?", (channel, set_id)).fetchone()
    if other:
        raise NotAllowed("That channel is already watched for another set.")
    try:
        with conn:
            conn.execute("INSERT OR IGNORE INTO set_sources VALUES (?, ?)", (set_id, channel))
    except sqlite3.IntegrityError as e:
        raise NotAllowed("No such set.") from e


def remove_source(conn: sqlite3.Connection, set_id: int, source: str) -> None:
    with conn:
        conn.execute("DELETE FROM set_sources WHERE set_id = ? AND source = ?", (set_id, source))


def rules(conn: sqlite3.Connection, set_id: int) -> dict:
    """What this set's campaign asks for."""
    r = conn.execute("SELECT * FROM set_rules WHERE set_id = ?", (set_id,)).fetchone()
    return {"tags": r["tags"], "voice": bool(r["voice"]), "longest": r["longest"], "avoid": r["avoid"]} if r else {
        "tags": "", "voice": True, "longest": MAX_SECONDS, "avoid": ""}


def set_rules(conn: sqlite3.Connection, set_id: int, tags: str, voice: bool, longest: int, avoid: str) -> None:
    if not 10 <= longest <= MAX_SECONDS:
        raise ValueError(f"The longest clip must be 10 to {MAX_SECONDS} seconds.")
    with conn:
        conn.execute("INSERT OR REPLACE INTO set_rules VALUES (?, ?, ?, ?, ?)",
                     (set_id, " ".join(tags.replace(",", " ").split()), int(voice), longest,
                      ", ".join(x.strip() for x in avoid.split(",") if x.strip())))


def set_permission(conn: sqlite3.Connection, set_id: int, permission: str) -> None:
    with conn:
        conn.execute("UPDATE account_sets SET permission = ? WHERE id = ?", (permission.strip() or None, set_id))


def switch_on(conn: sqlite3.Connection, set_id: int) -> None:
    row = conn.execute("SELECT * FROM account_sets WHERE id = ?", (set_id,)).fetchone()
    if row is None:
        raise NotAllowed("No such set.")
    if row["switched_on"]:
        return
    if not row["permission"]:
        raise NotAllowed("Record the campaign or the streamer's permission first.")
    limit = allowed_sets(conn)
    if conn.execute("SELECT count(*) FROM account_sets WHERE switched_on").fetchone()[0] >= limit:
        raise NotAllowed(f"{limit} sets are on, which is the limit for this step.")
    with conn:
        conn.execute("UPDATE account_sets SET switched_on = 1 WHERE id = ?", (set_id,))


def switch_off(conn: sqlite3.Connection, set_id: int) -> None:
    with conn:
        conn.execute("UPDATE account_sets SET switched_on = 0 WHERE id = ?", (set_id,))


def allowed_sets(conn: sqlite3.Connection) -> int:
    return int(_get(conn, "allowed_sets", str(STEPS[0])))


def allow_sets(conn: sqlite3.Connection, count: int) -> None:
    if count not in STEPS:
        raise ValueError(f"choose one of {STEPS}")
    _put(conn, "allowed_sets", str(count))


def list_sets(conn: sqlite3.Connection) -> list[dict]:
    out = []
    for s in conn.execute("SELECT * FROM account_sets ORDER BY id").fetchall():
        sources = conn.execute("SELECT source FROM set_sources WHERE set_id = ? ORDER BY rowid", (s["id"],))
        found = conn.execute("SELECT id, platform, handle, remote_id, problem, tested, live FROM accounts "
                             "WHERE set_id = ? ORDER BY id", (s["id"],))
        out.append({"id": s["id"], "name": s["name"], "permission": s["permission"], "on": bool(s["switched_on"]),
                    "sources": [r["source"] for r in sources], "accounts": [{**dict(r), "tested": bool(r["tested"]), "live": bool(r["live"])} for r in found]})
    return out


# ---------------------------------------------------------------- being signed in
def connected(conn: sqlite3.Connection, account_id: int, remote_id: str) -> None:
    """Signed in. If it is not the same account as before, it needs a new test before it may post by itself."""
    with conn:
        conn.execute("UPDATE accounts SET problem = NULL, tested = tested AND remote_id IS ?, "
                     "live = live AND remote_id IS ?, remote_id = ? WHERE id = ?",
                     (remote_id, remote_id, remote_id, account_id))


def report_problem(conn: sqlite3.Connection, account_id: int, text: str) -> None:
    with conn:
        conn.execute("UPDATE accounts SET problem = ? WHERE id = ?", (text, account_id))


def set_live(conn: sqlite3.Connection, account_id: int, on: bool) -> None:
    a = conn.execute("SELECT tested FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if on and not (a and a["tested"]):
        raise NotAllowed("Post one test clip to this account first.")
    with conn:
        conn.execute("UPDATE accounts SET live = ? WHERE id = ?", (int(on), account_id))


# ---------------------------------------------------------------- pausing
def is_paused(conn: sqlite3.Connection) -> bool:
    return _get(conn, "paused", "0") == "1"


def pause_all(conn: sqlite3.Connection) -> None:
    _put(conn, "paused", "1")


def resume_all(conn: sqlite3.Connection) -> None:
    _put(conn, "paused", "0")


def report_warning(conn: sqlite3.Connection, account_id: int, text: str) -> None:
    """A warning on one account stops every account on that platform."""
    a = conn.execute("SELECT platform, handle FROM accounts WHERE id = ?", (account_id,)).fetchone()
    with conn:
        conn.execute("INSERT INTO platform_pauses VALUES (?, ?) ON CONFLICT (platform) DO UPDATE "
                     "SET reason = excluded.reason", (a["platform"], f"{a['handle']}: {text}"))


def clear_warning(conn: sqlite3.Connection, platform: str) -> None:
    with conn:
        conn.execute("DELETE FROM platform_pauses WHERE platform = ?", (platform,))


def paused_platforms(conn: sqlite3.Connection) -> dict[str, str]:
    return {r["platform"]: r["reason"] for r in conn.execute("SELECT * FROM platform_pauses")}
