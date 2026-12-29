"""What earlier clips teach: which did well, which did badly, and what the owner turned down. Claude reads it when choosing."""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from statistics import mean, median

from . import stats

ENOUGH = 6    # fewer measured clips than this is mostly luck
SHOWN = 3
REASONS = 10


def ranked(conn: sqlite3.Connection, set_id: int) -> list[dict]:
    """This set's measured clips, best first. Each is compared with what is usual on the account it was posted to."""
    of_set = {r["id"]: r for r in conn.execute("SELECT id, title, start_s, end_s FROM clips WHERE set_id = ?", (set_id,))}
    by_account, times = defaultdict(list), defaultdict(list)
    for p in stats.early(conn):
        if p["clip"] in of_set:
            by_account[p["account"]].append(p)
    for posts in by_account.values():
        if len(posts) >= ENOUGH:
            usual = max(1, median(p["views"] for p in posts))
            for p in posts:
                times[p["clip"]].append(p["views"] / usual)
    return sorted(({"id": c, "title": of_set[c]["title"], "seconds": round(of_set[c]["end_s"] - of_set[c]["start_s"]), "times": mean(t)}
                   for c, t in times.items()), key=lambda c: -c["times"])


def _plain(text: str) -> str:
    return " ".join(text.replace("<", "(").replace(">", ")").split())


def history(conn: sqlite3.Connection, set_id: int) -> str:
    """Empty until there is something to learn from."""
    found, lines = ranked(conn, set_id), []
    for name, some in (("Did well", found[:SHOWN]), ("Did badly", found[SHOWN:][-SHOWN:])):
        if some:
            lines.append(f"{name}, against what is usual for the account:")
            lines += [f'- "{_plain(c["title"])}", {c["seconds"]} seconds: {c["times"]:.1f} times the usual views' for c in some]
    turned_down = conn.execute(
        "SELECT title, reject_reason FROM (SELECT c.title, c.reject_reason, 1 AS made, c.id FROM clips c WHERE c.set_id = ? AND c.state = 'rejected' "
        "UNION ALL SELECT m.title, m.reject_reason, 0, m.id FROM moments m JOIN streams s ON s.id = m.stream_id "
        "WHERE s.set_id = ? AND m.state = 'rejected') WHERE trim(coalesce(reject_reason, '')) != '' ORDER BY made, id DESC LIMIT ?",
        (set_id, set_id, REASONS)).fetchall()
    if turned_down:
        lines.append("The owner turned these down, and said why:")
        lines += [f'- "{_plain(r["title"])}": {_plain(r["reject_reason"])}' for r in turned_down]
    return "\n".join(lines)
