"""The page: approve clips, see the schedule and accounts, pause everything. Runs on this Mac only."""
from __future__ import annotations

import re
import secrets
import sqlite3
from datetime import datetime, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

from . import accounts, clips, db, schedule

HOME = ZoneInfo("Asia/Kolkata")
SHOWN_AT_ONCE = 12
NAMES = {"instagram": "Instagram", "youtube": "YouTube", "facebook": "Facebook"}
FLAG_TEXT = {"slur": "Contains a slur. Listen before you approve."}
REFUSED = (accounts.NotAllowed, clips.Duplicate, clips.NotReady, ValueError)

STYLE = """
:root{color-scheme:light dark;--bg:#f6f6f4;--card:#fff;--ink:#1c1c1a;--soft:#66665f;--line:#deded8;--go:#1a7f4b;--stop:#b3372b;--warn:#8a5a00}
@media(prefers-color-scheme:dark){:root{--bg:#161615;--card:#20201e;--ink:#eeeeea;--soft:#a3a39a;--line:#373733;--go:#3fae74;--stop:#e0695c;--warn:#dba53f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:1120px;margin:0 auto;padding:24px 20px 60px}
header{display:flex;align-items:center;gap:16px;flex-wrap:wrap}header h1{font-size:22px;margin:0;flex:1}
h2{font-size:16px;margin:34px 0 10px}h3{font-size:15px;margin:0}p{margin:0}.soft{color:var(--soft)}.warn{color:var(--warn);font-weight:600}
.note{border:1px solid var(--line);border-left:4px solid var(--warn);background:var(--card);border-radius:8px;padding:10px 14px;margin-top:16px}[role=status]{position:sticky;top:8px;z-index:1}
.grid{display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(250px,1fr))}
.card,.row{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.card{display:flex;flex-direction:column;gap:9px}.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:8px}.row>:first-child{flex:1;min-width:220px}
video{width:100%;aspect-ratio:9/16;max-height:420px;background:#000;border-radius:6px}
label{display:block;font-size:13px;color:var(--soft)}input,textarea{width:100%;font:inherit;color:var(--ink);background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:7px 9px}
textarea{min-height:74px;resize:vertical}textarea[name=title]{min-height:62px}textarea[name=caption]{min-height:132px}form{display:flex;flex-direction:column;gap:9px}.inline{flex-direction:row;align-items:center}
button{font:inherit;font-weight:600;padding:8px 14px;border-radius:7px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer;white-space:nowrap}
button.go{background:var(--go);border-color:var(--go);color:#fff}button.stop{color:var(--stop);border-color:var(--stop)}
button:focus-visible,input:focus-visible,textarea:focus-visible{outline:2px solid var(--go);outline-offset:2px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--line)}
th,td{text-align:left;padding:8px 12px;border-bottom:1px solid var(--line);white-space:nowrap}th{font-size:13px;color:var(--soft)}td.wide{white-space:normal;min-width:220px}
details{margin-top:12px}summary{cursor:pointer;font-weight:600}details form{max-width:520px;margin-top:12px}footer{margin-top:44px;font-size:13px;color:var(--soft)}a{color:inherit}
"""


def show_time(at: str) -> str:
    t = datetime.fromisoformat(at).astimezone(HOME)
    return t.strftime("%a %-d %b, %-I:%M") + t.strftime("%p").lower()


class View:
    def __init__(self, conn: sqlite3.Connection, key: str, now: datetime, message: str | None):
        self.conn, self.key, self.now, self.message = conn, key, now, message

    def form(self, action: str, inside: str, inline: bool = False) -> str:
        return (f'<form method="post" action="{action}"{" class=inline" if inline else ""}>'
                f'<input type="hidden" name="key" value="{self.key}">{inside}</form>')

    def button(self, action: str, text: str, style: str = "", **fields: object) -> str:
        hidden = "".join(f'<input type="hidden" name="{k}" value="{escape(str(v))}">' for k, v in fields.items())
        return self.form(action, f'{hidden}<button class="{style}">{text}</button>', inline=True)

    def page(self) -> str:
        c = self.conn
        sets = accounts.list_sets(c)
        on, paused = sum(s["on"] for s in sets), accounts.is_paused(c)
        body = [f'<header><h1>Clipper</h1><span class="soft">{on} of {accounts.allowed_sets(c)} account sets on</span>',
                self.button("/resume", "Resume posting", "go") if paused else self.button("/pause", "Pause everything", "stop"),
                "</header>"]
        if self.message:
            body.append(f'<p class="note" role="status">{escape(self.message)}</p>')
        if paused:
            body.append('<p class="note warn">Everything is paused. Nothing will be posted until you resume.</p>')
        body.append('<p class="note">Posting is not connected yet. The times below are the plan, and nothing goes out.</p>')
        body += [self.needs_you(sets), self.to_approve(sets), self.coming_up(), self.account_table(sets), self.add_set()]
        return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Clipper</title>'
                f'<meta name="viewport" content="width=device-width,initial-scale=1"><style>{STYLE}</style></head>'
                f'<body><main>{"".join(body)}<footer>Clip making is based on SupoClip. '
                '<a href="https://github.com/FujiwaraChoki/supoclip">Original repository</a> · '
                '<a href="https://www.supoclip.com/">Official website</a></footer></main></body></html>')

    def needs_you(self, sets: list[dict]) -> str:
        rows = []
        for platform, reason in accounts.paused_platforms(self.conn).items():
            rows.append(f'<div class="row"><p><b class="warn">{NAMES[platform]} is paused.</b> {escape(reason)}</p>'
                        + self.button("/clear-warning", "I fixed it", platform=platform) + "</div>")
        for s in sets:
            name = escape(s["name"])
            missing = [p for p in accounts.PLATFORMS if p not in {a["platform"] for a in s["accounts"]}]
            if not s["permission"]:
                rows.append(f'<div class="row"><p><b>{name}</b> needs its campaign, or proof the streamer allows clips.</p>'
                            + self.form("/permission", f'<input type="hidden" name="id" value="{s["id"]}">'
                                        f'<input name="permission" required aria-label="Campaign or permission for {name}" '
                                        'placeholder="Campaign name or link"><button>Save</button>', inline=True) + "</div>")
            elif not s["on"] and s["accounts"]:
                rows.append(f'<div class="row"><p><b>{name}</b> is ready to switch on.</p>'
                            + self.button("/switch-on", "Switch on", "go", id=s["id"]) + "</div>")
            if missing:
                boxes = "".join(self.form(
                    "/add-account", f'<input type="hidden" name="id" value="{s["id"]}">'
                    f'<input type="hidden" name="platform" value="{p}"><input name="handle" required '
                    f'aria-label="{NAMES[p]} account for {name}" placeholder="{NAMES[p]} @name"><button>Add</button>',
                    inline=True) for p in missing)
                rows.append(f'<div class="row"><p><b>{name}</b> has no account here yet:</p>{boxes}</div>')
        failed = self.conn.execute("SELECT p.platform, p.error, c.title FROM posts p JOIN clips c ON c.id = p.clip_id "
                                   "WHERE p.state = 'failed' ORDER BY p.id")
        for p in failed:
            rows.append(f'<div class="row"><p><b class="warn">Not posted to {NAMES[p["platform"]]}:</b> '
                        f'{escape(p["title"])}. {escape(p["error"])}</p></div>')
        return f'<h2>Needs you ({len(rows)})</h2>' + ("".join(rows) or '<p class="soft">Nothing right now.</p>')

    def to_approve(self, sets: list[dict]) -> str:
        names, queue = {s["id"]: s["name"] for s in sets}, clips.waiting(self.conn)
        cards = []
        for c in queue[:SHOWN_AT_ONCE]:
            flags = "".join(f'<p class="warn">{FLAG_TEXT[f]}</p>' for f in c["flags"])
            hidden = f'<input type="hidden" name="id" value="{c["id"]}">'
            cards.append(
                f'<article class="card"><video src="/video/{c["id"]}" controls playsinline preload="metadata"></video>'
                f'<p class="soft">{escape(names[c["set_id"]])} · {c["end_s"] - c["start_s"]:.0f} seconds</p>{flags}'
                + self.form("/approve", f'{hidden}<label>Title<textarea name="title" required>{escape(c["title"])}</textarea></label>'
                            f'<label>Caption<textarea name="caption">{escape(c["caption"])}</textarea></label>'
                            '<button class="go">Approve</button>')
                + self.form("/reject", f'{hidden}<input name="reason" aria-label="Why reject" placeholder="Why not?">'
                            '<button class="stop">Reject</button>', inline=True) + "</article>")
        more = len(queue) - len(cards)
        return (f'<h2 id="approve">To approve ({len(queue)})</h2>'
                + (f'<div class="grid">{"".join(cards)}</div>' if cards else '<p class="soft">All caught up.</p>')
                + (f'<p class="soft" style="margin-top:12px">{more} more will appear as you clear these.</p>' if more else ""))

    def coming_up(self) -> str:
        rows = "".join(f'<tr><td>{show_time(p["at"])}</td><td>{escape(p["set_name"])}</td><td>{NAMES[p["platform"]]}</td>'
                       f'<td class="wide">{escape(p["title"])}</td></tr>'
                       for p in schedule.upcoming(self.conn, self.now))
        return "<h2>Next 7 days, India time</h2>" + (
            f'<div class="scroll"><table><tr><th>When</th><th>Set</th><th>Platform</th><th>Clip</th></tr>{rows}</table></div>'
            if rows else '<p class="soft">Nothing scheduled. Approve a clip in a set that is switched on.</p>')

    def account_table(self, sets: list[dict]) -> str:
        rows = ""
        stopped = accounts.paused_platforms(self.conn)
        for s in sets:
            handles = "<br>".join(f'{NAMES[a["platform"]]}: @{escape(a["handle"])}'
                                  + (' <span class="warn">paused</span>' if a["platform"] in stopped else "")
                                  for a in s["accounts"]) or '<span class="soft">None yet</span>'
            state = self.button("/switch-off", "Switch off", id=s["id"]) if s["on"] else '<span class="soft">Off</span>'
            rows += (f'<tr><td>{escape(s["name"])}</td><td>{handles}</td>'
                     f'<td class="wide">{escape(s["permission"] or "Not recorded")}</td><td>{state}</td></tr>')
        return "<h2>Accounts</h2>" + (
            f'<div class="scroll"><table><tr><th>Set</th><th>Accounts</th><th>Permission</th><th>Status</th></tr>{rows}</table></div>'
            if rows else '<p class="soft">No account sets yet. Add the first one below.</p>')

    def add_set(self) -> str:
        handles = "".join(f'<label>{NAMES[p]} account name<input name="{p}" placeholder="@name"></label>'
                          for p in accounts.PLATFORMS)
        return "<details><summary>Add an account set</summary>" + self.form(
            "/add-set", '<label>Name<input name="name" required placeholder="Streamer or theme"></label>'
            '<label>Channels to watch, one per line<textarea name="sources"></textarea></label>' + handles
            + '<label>Campaign or permission<input name="permission"></label><button class="go">Add</button>') + "</details>"


def act(conn: sqlite3.Connection, path: str, f: dict[str, str]) -> str | None:
    """Carry out one button. Returns a message for the owner, if there is something to say."""
    number = int(f["id"]) if f.get("id", "").isdigit() else 0
    if path == "/approve":
        clips.approve(conn, number, f.get("title"), f.get("caption"))
        c = clips.get(conn, number)
        s = next(s for s in accounts.list_sets(conn) if s["id"] == c["set_id"])
        return None if s["on"] else f"Approved. It gets a time once {s['name']} is switched on."
    if path == "/reject":
        return clips.reject(conn, number, f.get("reason", ""))
    if path == "/pause":
        return accounts.pause_all(conn)
    if path == "/resume":
        return accounts.resume_all(conn)
    if path == "/switch-on":
        return accounts.switch_on(conn, number)
    if path == "/switch-off":
        return accounts.switch_off(conn, number)
    if path == "/add-account":
        return accounts.add_account(conn, number, f.get("platform", ""), f.get("handle", ""))
    if path == "/permission":
        return accounts.set_permission(conn, number, f.get("permission", ""))
    if path == "/clear-warning":
        return accounts.clear_warning(conn, f.get("platform", ""))
    if path == "/add-set":
        accounts.add_set(conn, f.get("name", ""), f.get("sources", "").splitlines(),
                         {p: f[p] for p in accounts.PLATFORMS if f.get(p, "").strip()}, f.get("permission"))
        return None
    raise KeyError(path)


class Handler(BaseHTTPRequestHandler):
    server: "Server"

    def log_message(self, *args: object) -> None:
        pass  # nothing about accounts or clips is written to a log

    def _send(self, status: int, body: bytes = b"", kind: str = "text/plain; charset=utf-8", **headers: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def _from_this_mac(self) -> bool:
        """Other websites can't reach this page by pointing their own name at 127.0.0.1."""
        port = self.server.server_address[1]
        if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self._send(403, b"Open this page as localhost.")
        return False

    def do_GET(self) -> None:
        if not self._from_this_mac():
            return
        video = re.fullmatch(r"/video/(\d+)", self.path)
        if self.path != "/" and not video:
            return self._send(404, b"Not found")
        conn = db.connect(self.server.db_path)
        try:
            if video:
                return self._video(conn, int(video[1]))
            now = self.server.clock()
            schedule.roll_missed(conn, now)
            schedule.plan(conn, now)
            message, self.server.message = self.server.message, None
            html = View(conn, self.server.key, now, message).page()
            self._send(200, html.encode(), "text/html; charset=utf-8")
        finally:
            conn.close()

    def _video(self, conn: sqlite3.Connection, clip_id: int) -> None:
        try:
            path = Path(clips.get(conn, clip_id)["path"])
            size = path.stat().st_size
        except (clips.NotReady, OSError):
            return self._send(404, b"Not found")
        first, last, status = 0, size - 1, 200
        asked = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if asked and (asked[1] or asked[2]):
            status = 206
            if asked[1]:
                first, last = int(asked[1]), min(int(asked[2] or last), last)
            else:
                first = max(0, size - int(asked[2]))
            if first > last:
                return self._send(416, Content_Range=f"bytes */{size}")
        self.send_response(status)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(last - first + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(first)
                left = last - first + 1
                while left > 0 and (chunk := f.read(min(left, 256 * 1024))):
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser stopped playing or skipped ahead

    def do_POST(self) -> None:
        if not self._from_this_mac():
            return
        length = min(int(self.headers.get("Content-Length") or 0), 100_000)
        fields = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8", "replace"),
                                               keep_blank_values=True).items()}
        if not secrets.compare_digest(fields.pop("key", "").encode(), self.server.key.encode()):
            return self._send(403, b"This page is out of date. Go back and reload it.")
        conn = db.connect(self.server.db_path)
        try:
            self.server.message = act(conn, self.path, fields)
            schedule.plan(conn, self.server.clock())
        except KeyError:
            return self._send(404, b"Not found")
        except REFUSED as e:
            self.server.message = str(e)
        finally:
            conn.close()
        self._send(303, Location="/#approve" if self.path in ("/approve", "/reject") else "/")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, db_path: Path, port: int, clock: Callable[[], datetime]):
        super().__init__(("127.0.0.1", port), Handler)
        self.db_path, self.clock = db_path, clock
        self.key = secrets.token_urlsafe(24)
        self.message: str | None = None


def make_server(db_path: Path, port: int = 8420,
                clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> Server:
    return Server(db_path, port, clock)
