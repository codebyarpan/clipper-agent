"""The page: approve clips, see the schedule and accounts, pause everything. Runs on this Mac only."""
from __future__ import annotations

import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from . import accounts, clips, db, editor, finder, learning, links, posting, schedule, stats
from . import youtube as youtube_words
from .director import Director
from .keys import Keychain, NotSaved
from .media import Media
from .meta import SCOPES as META_PERMISSIONS
from .meta import Meta
from .picker import Picker
from .render import Render
from .schedule import HOME
from .speaker import Speaker
from .twitch import Twitch
from .youtube import YouTube

SHOWN_AT_ONCE = 12
NAMES = {"instagram": "Instagram", "youtube": "YouTube", "facebook": "Facebook"}
FLAG_TEXT = {"slur": "Contains a slur. Listen before you approve."}
REFUSED = (accounts.NotAllowed, clips.Duplicate, clips.NotReady, posting.NotPosted, NotSaved, ValueError)
SIGN_IN_MINUTES = 15
LOOK_EVERY = timedelta(minutes=30)
GO_TO = {"/approve": "/#approve", "/reject": "/#approve", "/google-app": "/#accounts", "/meta-app": "/#accounts",
         "/live-on": "/#accounts", "/live-off": "/#accounts", "/switch-off": "/#accounts",
         "/look": "/#streams", "/add-source": "/#streams", "/remove-source": "/#streams", "/find-again": "/#streams",
         "/keep-moment": "/#moments", "/drop-moment": "/#moments", "/make-again": "/#approve", "/rules": "/#accounts",
         "/check-views": "/#views", "/submitted": "/#links", "/put-back": "/#links", "/no-links": "/#links", "/want-links": "/#links", "/add-link": "/#links"}
# The page works without this. It only saves selecting the links by hand.
SCRIPT = b"""document.addEventListener("click", async e => {
  const from = e.target.dataset && document.getElementById(e.target.dataset.copy);
  if (!from) return;
  from.select();
  try { await navigator.clipboard.writeText(from.value); e.target.textContent = "Copied"; }
  catch { e.target.textContent = "Selected. Press Command+C"; }
});
"""
GOOGLE_STEPS = (
    '<ol><li>Open <a href="https://console.cloud.google.com/auth/overview/personal" target="_blank" rel="noreferrer">'
    "Google's quick setup</a>, signed in as the Google account that owns the channel. Make a <b>Desktop app</b> client.</li>"
    '<li>Turn on the <a href="https://console.cloud.google.com/apis/library/youtube.googleapis.com" target="_blank" '
    'rel="noreferrer">YouTube Data API</a> for the same project.</li>'
    "<li>Paste the client ID and secret below and press Save. Then press Sign in next to the channel.</li></ol>")
META_STEPS = (
    '<ol><li><a href="https://www.facebook.com/pages/create" target="_blank" rel="noreferrer">Create a Facebook Page</a> '
    "if you have none. In Instagram's settings, switch to a creator or business account and connect it to that Page.</li>"
    '<li>At <a href="https://developers.facebook.com/apps" target="_blank" rel="noreferrer">Meta for Developers</a>, press '
    "<b>Create App</b>. Choose the use case <b>Other</b>, then the type <b>Business</b>.</li>"
    "<li>Add <b>Facebook Login for Business</b> to the app. In its settings, add this under Valid OAuth redirect URIs: "
    "<code>http://localhost:8420/signed-in/meta</code></li>"
    "<li>Still there, create a configuration with a <b>User access token</b> and these permissions: "
    f"<code>{', '.join(META_PERMISSIONS)}</code>. Copy its configuration ID.</li>"
    "<li>Under App settings, Basic, copy the app ID and secret. Paste all three below and press Save.</li></ol>")

STYLE = """
:root{color-scheme:light dark;--bg:#f6f6f4;--card:#fff;--ink:#1c1c1a;--soft:#66665f;--line:#deded8;--go:#1a7f4b;--stop:#b3372b;--warn:#8a5a00}
@media(prefers-color-scheme:dark){:root{--bg:#161615;--card:#20201e;--ink:#eeeeea;--soft:#a3a39a;--line:#373733;--go:#3fae74;--stop:#e0695c;--warn:#dba53f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:1120px;margin:0 auto;padding:24px 20px 60px}
header{display:flex;align-items:center;gap:16px;flex-wrap:wrap}header h1{font-size:22px;margin:0;flex:1}
h1{font-size:22px}h2{font-size:16px;margin:34px 0 10px}h3{font-size:15px;margin:0}p{margin:0;overflow-wrap:anywhere}.soft{color:var(--soft)}.warn{color:var(--warn);font-weight:600}
.note{border:1px solid var(--line);border-left:4px solid var(--warn);background:var(--card);border-radius:8px;padding:10px 14px;margin-top:16px}[role=status]{position:sticky;top:8px;z-index:1}
.grid{display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(250px,1fr))}
.card,.row{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.wide-picture video{aspect-ratio:16/9}.card{display:flex;flex-direction:column;gap:9px}.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:8px}.row>:first-child{flex:1;min-width:220px}
video{width:100%;aspect-ratio:9/16;max-height:420px;background:#000;border-radius:6px}
label{display:block;font-size:13px;color:var(--soft)}input,textarea,select{width:100%;font:inherit;color:var(--ink);background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:7px 9px}
textarea{min-height:74px;resize:vertical}textarea[name=title]{min-height:62px}textarea[name=caption]{min-height:132px}form{display:flex;flex-direction:column;gap:9px}.inline{flex-direction:row;align-items:center}
button{font:inherit;font-weight:600;padding:8px 14px;border-radius:7px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer;white-space:nowrap}
button.go{background:var(--go);border-color:var(--go);color:#fff}button.stop{color:var(--stop);border-color:var(--stop)}
button:focus-visible,input:focus-visible,textarea:focus-visible{outline:2px solid var(--go);outline-offset:2px}
.tick input{width:auto}.group{margin-bottom:12px}.buttons{display:flex;gap:10px;flex-wrap:wrap}.views>*{margin-bottom:12px}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--line)}
th,td{text-align:left;padding:8px 12px;border-bottom:1px solid var(--line);white-space:nowrap}th{font-size:13px;color:var(--soft)}td.wide{white-space:normal;min-width:220px}
code{overflow-wrap:anywhere}details{margin-top:12px}summary{cursor:pointer;font-weight:600}details form{max-width:520px;margin-top:12px}footer{margin-top:44px;font-size:13px;color:var(--soft)}a{color:inherit}
"""


def show_time(at: str) -> str:
    t = datetime.fromisoformat(at).astimezone(HOME)
    return t.strftime("%a %-d %b, %-I:%M") + t.strftime("%p").lower()


def _count(n: int | None) -> str:
    return "–" if n is None else f"{n:,}"


class View:
    def __init__(self, conn: sqlite3.Connection, key: str, now: datetime, message: str | None,
                 apps: dict[str, bool] | None = None):
        self.conn, self.key, self.now, self.message, self.apps = conn, key, now, message, apps or {}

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
        live = sum(a["live"] for s in sets for a in s["accounts"])
        body.append(f'<p class="note">Scheduled posting is on for {live} account{"s" if live != 1 else ""}. Clips go out '
                    'while Clipper is running and the Mac is awake.</p>' if live else
                    '<p class="note">Scheduled posting is off for every account, so nothing goes out by itself.</p>')
        body += [self.needs_you(sets), self.moments(), self.editing(), self.to_approve(sets), self.coming_up(), self.links(), self.posted(), self.views(), self.streams(sets),
                 self.account_table(sets), self.report_warning(sets), self.add_set(), self.app_details()]
        return self.wrap("".join(body))

    def wrap(self, body: str) -> str:
        return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Clipper</title>'
                f'<meta name="viewport" content="width=device-width,initial-scale=1"><style>{STYLE}</style><script src="/page.js" defer></script></head>'
                f'<body><main>{body}<footer>Clip making is based on SupoClip. '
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
        for s in sets:
            for a in s["accounts"]:
                if a["problem"]:
                    rows.append(f'<div class="row"><p><b class="warn">{NAMES[a["platform"]]} @{escape(a["handle"])}:</b> '
                                f'{escape(a["problem"])}</p>{self.sign_in(a)}</div>')
        for p in self.conn.execute("SELECT p.id, p.platform, p.state, p.error, c.title FROM posts p "
                                   "JOIN clips c ON c.id = p.clip_id WHERE p.state IN ('failed', 'unsure') "
                                   "OR (p.state = 'scheduled' AND p.error IS NOT NULL) ORDER BY p.id"):
            where, title = NAMES[p["platform"]], escape(p["title"])
            if p["state"] == "unsure":
                rows.append(f'<div class="row"><p><b class="warn">{title}</b> may or may not be on {where}. '
                            f'{escape(p["error"] or "")} Look at the account, then tell me.</p>'
                            + self.button("/settle", "It is there", id=p["id"], there="yes")
                            + self.button("/settle", "It is not there", id=p["id"], there="no") + "</div>")
            else:
                rows.append(f'<div class="row"><p><b class="warn">Not posted to {where}:</b> {title}. '
                            f'{escape(p["error"] or "")}</p>'
                            + (self.button("/try-again", "Try again", id=p["id"]) if p["state"] == "failed" else "") + "</div>")
        for n in stats.notes(self.conn):
            rows.append(f'<div class="row"><p><b class="warn">{NAMES[n["platform"]]}, {escape(n["title"])}:</b> {escape(n["problem"])}</p>'
                        + self.button("/noted", "OK, seen", id=n["id"]) + "</div>")
        for g in links.ready(self.conn):
            count = len(g["posts"])
            rows.append(f'<div class="row"><p><b>{count} link{"s" if count != 1 else ""} ready for {escape(g["campaign"])}</b></p>'
                        '<a href="#links">Open the list</a></div>')
        for m in editor.in_progress(self.conn):
            if m["edit"] == "failed":
                rows.append(f'<div class="row"><p><b class="warn">Could not be edited:</b> {escape(m["title"])}. '
                            f'{escape(m["edit_note"] or "")}</p>' + self.button("/edit-again", "Try again", id=m["id"])
                            + self.button("/leave-out", "Keep the earlier version" if m["clip_id"] else "Leave it out", id=m["id"]) + "</div>")
        return f'<h2>Needs you ({len(rows)})</h2>' + ("".join(rows) or '<p class="soft">Nothing right now.</p>')

    def moments(self) -> str:
        """What the agent found and Claude ranked. These are parts of a stream, not finished clips yet."""
        found, cards = finder.suggested(self.conn), []
        if not self.conn.execute("SELECT 1 FROM moments LIMIT 1").fetchone():
            return ""
        for m in found[:SHOWN_AT_ONCE]:
            flags = "".join(f'<p class="warn">{FLAG_TEXT[f]}</p>' for f in m["flags"])
            hidden = f'<input type="hidden" name="id" value="{m["id"]}">'
            video = m["source"].removeprefix("twitchvod-v")
            cards.append(
                f'<article class="card"><video src="/moment/{m["id"]}" controls playsinline preload="metadata"></video>'
                f'<h3>{escape(m["title"])}</h3><p class="soft">{escape(m["set_name"])} · {m["end_s"] - m["start_s"]:.0f} seconds · '
                f'score {m["score"]}</p>{flags}<p>{escape(m["why"])}</p>'
                f'<p class="soft">Chat typed: {escape(m["chat"])}</p>'
                f'<details><summary>What was said</summary><p>{escape(m["transcript"])}</p></details>'
                f'<p><a href="https://www.twitch.tv/videos/{video}?t={int(m["start_s"])}s" target="_blank" rel="noreferrer">'
                'See it on Twitch</a></p>'
                + self.form("/keep-moment", f'{hidden}<button class="go">Approve and edit</button><p class="soft">Fetches this part in full '
                            f'quality, about {round((m["end_s"] - m["start_s"] + editor.LEAD + editor.TAIL) / 5 + 0.4) * 5} MB from Twitch.</p>')
                + self.form("/drop-moment", f'{hidden}<input name="reason" aria-label="Why reject" placeholder="Why not?">'
                            '<button class="stop">Reject</button>', inline=True) + "</article>")
        more = len(found) - len(cards)
        return (f'<h2 id="moments">Moments to approve ({len(found)})</h2>'
                + (f'<div class="grid wide-picture">{"".join(cards)}</div>' if cards else '<p class="soft">All caught up.</p>')
                + (f'<p class="soft" style="margin-top:12px">{more} more will appear as you clear these.</p>' if more else ""))

    def editing(self) -> str:
        rows = ""
        busy = [m for m in editor.in_progress(self.conn) if m["edit"] != "failed"]
        for m in busy:
            state = f'{escape(m["edit_note"] or "")}…' if m["edit"] == "working" else "Waiting its turn"
            if m["edit"] == "waiting" and m["edit_note"]:
                state = f'<span class="warn">{escape(m["edit_note"])}</span> Tries again at {show_time(m["edit_after"])}'
            rows += f'<div class="row"><p>{escape(m["title"])}</p><p class="soft">{state}</p></div>'
        return f'<h2 id="editing">Being edited ({len(busy)})</h2>{rows}<p class="soft">Each takes a minute or two. Reload to see how far it is.</p>' \
            if busy else ""

    def streams(self, sets: list[dict]) -> str:
        checked = {r["channel"]: r for r in self.conn.execute("SELECT * FROM channel_checks")}
        rows = ""
        for s in sets:
            shown = ""
            for source in s["sources"]:
                c = checked.get(source)
                state = "Not checked yet" if not c else f'<span class="warn">{escape(c["problem"])}</span>' if c["problem"] \
                    else f"Checked {show_time(c['at'])}"
                shown += (f'<p><b>{escape(source)}</b> <span class="soft">{state}</span></p>'
                          + self.button("/remove-source", "Stop watching", id=s["id"], source=source))
            by_itself = ("No channel yet" if not s["sources"] else "Checked every half hour" if s["on"] else
                         "Checked only when you press Look now, until this set is on")
            rows += (f'<div class="row"><div><h3>{escape(s["name"])}</h3><p class="soft">{by_itself}</p>{shown}</div>'
                     + self.form("/add-source", f'<input type="hidden" name="id" value="{s["id"]}"><input name="source" required '
                                 f'aria-label="Twitch channel for {escape(s["name"])}" placeholder="twitch.tv/name">'
                                 "<button>Watch channel</button>", inline=True)
                     + (self.button("/look", "Look now", "go", id=s["id"]) if s["sources"] else "") + "</div>")
        table = ""
        for r in self.conn.execute("SELECT s.*, (SELECT count(*) FROM moments m WHERE m.stream_id = s.id) AS picked FROM streams s "
                                   "WHERE state != 'skipped' ORDER BY id DESC LIMIT 10"):
            took = f' in {max(1, round(r["took_s"] / 60))} min' if r["took_s"] is not None else ""
            state = {"found": "Waiting its turn", "working": f"{escape(r['note'] or '')}…", "failed": "Stopped",
                     "done": f'{r["picked"]} moments{took}'}[r["state"]]
            why = f'<br><span class="warn">{escape(r["note"])}</span>' if r["note"] and r["state"] != "working" else ""
            again = self.button("/find-again", "Try again", id=r["id"]) if r["state"] == "failed" else ""
            table += (f'<tr><td class="wide">{escape(r["title"])}</td><td>{escape(r["channel"])}</td><td class="wide">{state}{why}</td>'
                      f"<td>{again}</td></tr>")
        return f'<h2 id="streams">Streams</h2>{rows}' + (
            f'<div class="scroll"><table><tr><th>Stream</th><th>Channel</th><th>Status</th><th></th></tr>{table}</table></div>'
            if table else '<p class="soft">No streams yet. Add a Twitch channel and press Look now.</p>')

    def to_approve(self, sets: list[dict]) -> str:
        names, queue = {s["id"]: s["name"] for s in sets}, clips.waiting(self.conn)
        cards = []
        for c in queue[:SHOWN_AT_ONCE]:
            flags = "".join(f'<p class="warn">{escape(t)}</p>' for t in [*(FLAG_TEXT[f] for f in c["flags"]), *c["notes"]])
            plan, again = editor.words(self.conn, c["id"]), ""
            if plan:
                again = "<details><summary>Change the video</summary>" + self.form(
                    "/make-again", f'<input type="hidden" name="id" value="{c["id"]}">'
                    f'<label>Title on the video<textarea name="title" required>{escape(plan.title)}</textarea></label>'
                    f'<label>Spoken before, empty for none<textarea name="opening">{escape(plan.opening)}</textarea></label>'
                    f'<label>Spoken after, empty for none<textarea name="closing">{escape(plan.closing)}</textarea></label>'
                    f'<label class="tick"><input type="checkbox" name="whole" value="yes"> '
                    'Show the whole picture instead</label><button>Make it again</button>') + "</details>"
            hidden = f'<input type="hidden" name="id" value="{c["id"]}">'
            cards.append(
                f'<article class="card"><video src="/video/{c["id"]}" controls playsinline preload="metadata"></video>'
                f'<p class="soft">{escape(names[c["set_id"]])} · {c["end_s"] - c["start_s"]:.0f} seconds</p>{flags}'
                + self.form("/approve", f'{hidden}<label>Title<textarea name="title" required>{escape(c["title"])}</textarea></label>'
                            f'<label>Caption<textarea name="caption">{escape(c["caption"])}</textarea></label>'
                            '<button class="go">Approve</button>') + again
                + self.form("/reject", f'{hidden}<input name="reason" aria-label="Why reject" placeholder="Why not?">'
                            '<button class="stop">Reject</button>', inline=True) + "</article>")
        more = len(queue) - len(cards)
        return (f'<h2 id="approve">Finished clips to approve ({len(queue)})</h2>'
                + (f'<div class="grid">{"".join(cards)}</div>' if cards else '<p class="soft">All caught up.</p>')
                + (f'<p class="soft" style="margin-top:12px">{more} more will appear as you clear these.</p>' if more else ""))

    def coming_up(self) -> str:
        rows = "".join(f'<tr><td>{show_time(p["at"])}</td><td>{escape(p["set_name"])}</td><td>{NAMES[p["platform"]]}</td>'
                       f'<td class="wide">{escape(p["title"])}</td></tr>'
                       for p in schedule.upcoming(self.conn, self.now))
        return "<h2>Next 7 days, India time</h2>" + (
            f'<div class="scroll"><table><tr><th>When</th><th>Set</th><th>Platform</th><th>Clip</th></tr>{rows}</table></div>'
            if rows else '<p class="soft">Nothing scheduled. Approve a clip in a set that is switched on.</p>')

    def links(self) -> str:
        """What to hand in to each campaign. The owner does that by hand, because campaign sites don't allow bots."""
        groups, before, quiet = links.ready(self.conn), links.done(self.conn), links.quiet(self.conn)
        if not (groups or before or quiet):
            return ""
        body = ""
        for n, g in enumerate(groups):
            known, unknown = ([p for p in g["posts"] if bool(p["url"]) == has] for has in (True, False))
            rows = "".join(f'<tr><td class="wide">{escape(p["title"])}</td><td>{NAMES[p["platform"]]} @{escape(p["handle"])}</td><td>{show_time(p["at"])}</td>'
                           f'<td>{_count(p["views"])}</td></tr>' for p in known)
            missing = "".join(f'<p>No link came back for <b>{escape(p["title"])}</b> on {NAMES[p["platform"]]}.</p>' + self.form(
                "/add-link", f'<input type="hidden" name="id" value="{p["id"]}"><input name="link" required aria-label="Link to {escape(p["title"])}" '
                'placeholder="Paste the post\'s link"><button>Save</button>', inline=True) for p in unknown)
            body += f'<div class="card group"><h3>{escape(g["campaign"])}</h3>' + (
                f'<div class="scroll"><table><tr><th>Clip</th><th>Account</th><th>Posted</th><th>Views</th></tr>{rows}</table></div>'
                f'<textarea id="links-{n}" readonly aria-label="Links for {escape(g["campaign"])}">{escape(chr(10).join(p["url"] for p in known))}</textarea>'
                f'<div class="buttons"><button data-copy="links-{n}">Copy links</button>'
                + self.button("/submitted", "I submitted these", "go", ids=",".join(str(p["id"]) for p in known)) + "</div>" if known else "") + missing + self.button(
                "/no-links", "This one needs no links", campaign=g["campaign"]) + "</div>"
        old = "".join(f'<div class="row"><p>{escape(p["title"])}<br><span class="soft">{NAMES[p["platform"]]} @{escape(p["handle"])}, {escape(p["campaign"] or "")}</span></p>'
                      + self.button("/put-back", "Put back", id=p["id"]) + "</div>" for p in before)
        return ('<h2 id="links">Links for campaigns</h2>' + (body or '<p class="soft">Nothing to submit right now.</p>')
                + (f"<details><summary>Already submitted</summary>{old}</details>" if old else "")
                + "".join(f'<div class="row"><p class="soft">{escape(c)} needs no links</p>' + self.button("/want-links", "Ask again", campaign=c) + "</div>" for c in quiet))

    def posted(self) -> str:
        rows = ""
        for p in self.conn.execute("SELECT p.*, a.handle, c.title, w.problem, w.public, r.views, r.likes, r.comments FROM posts p "
                                   "JOIN accounts a ON a.id = p.account_id JOIN clips c ON c.id = p.clip_id "
                                   "LEFT JOIN post_watch w ON w.post_id = p.id LEFT JOIN readings r ON r.post_id = p.id "
                                   "AND r.day = (SELECT max(day) FROM readings WHERE post_id = p.id) "
                                   "WHERE p.state IN ('posted', 'posting') ORDER BY p.state, p.at DESC LIMIT 30"):
            link = "Sending now. Reload to check." if p["state"] == "posting" else "Posted"
            if (p["url"] or "").startswith("https://"):
                link = f'<a href="{escape(p["url"])}" target="_blank" rel="noreferrer">Open the post</a>'
            when = "Now" if p["state"] == "posting" else show_time(p["at"])
            extra = f'<br><span class="warn">{escape(p["problem"])}</span>' if p["problem"] else \
                '<br><span class="soft">Private</span>' if p["public"] == 0 else ""
            rows += (f'<tr><td>{when}</td><td>{NAMES[p["platform"]]} @{escape(p["handle"])}</td>'
                     f'<td class="wide">{escape(p["title"])}{extra}</td><td>{_count(p["views"])}</td><td>{_count(p["likes"])}</td>'
                     f'<td>{_count(p["comments"])}</td><td>{link}</td></tr>')
        return ('<h2 id="posted">Posted</h2><div class="scroll"><table><tr><th>When</th><th>Account</th><th>Clip</th>'
                f'<th>Views</th><th>Likes</th><th>Comments</th><th>Link</th></tr>{rows}</table></div>') if rows else ""

    def views(self) -> str:
        if not self.conn.execute("SELECT 1 FROM posts WHERE state = 'posted' LIMIT 1").fetchone():
            return ""
        last = self.conn.execute("SELECT max(day) AS day FROM readings").fetchone()["day"]
        body = "".join(f'<p class="warn">{NAMES[t["platform"]]} @{escape(t["handle"])}: {escape(t["problem"])} '
                       f'{"Tries again at " + show_time(t["again"]) if t["again"] else "Tries again tomorrow"}.</p>' for t in stats.troubles(self.conn))
        value, count = stats.middle(self.conn, self.now)
        if count:
            body += (f'<p><b>Middle clip: {value:,} views</b>, from {count} clip{"s" if count != 1 else ""} at least {stats.AGE} days old. '
                     '<span class="soft">After two weeks, 1,000 or more means grow, and under 300 means rethink.</span></p>')
        days = [(self.now.astimezone(HOME) - timedelta(days=n)).strftime("%a %-d") for n in range(6, -1, -1)]
        rows = "".join(f'<tr><td>{NAMES[a["platform"]]} @{escape(a["handle"])}</td>' + "".join(f"<td>{v:,}</td>" for v in a["days"])
                       + f'<td><b>{a["week"]:,}</b></td></tr>' for a in stats.daily(self.conn, self.now))
        if rows:
            body += ('<div class="scroll"><table><tr><th>Views gained</th>' + "".join(f"<th>{d}</th>" for d in days) + f"<th>7 days</th></tr>{rows}</table></div>"
                     '<p class="soft">If Clipper was off for a day, the next day counts both.</p>')
        for s in accounts.list_sets(self.conn):
            found = learning.ranked(self.conn, s["id"])
            if found:
                body += (f'<p><b>{escape(s["name"])}</b>, best so far: {escape(found[0]["title"])} ({found[0]["times"]:.1f} times the usual views). '
                         f'Weakest: {escape(found[-1]["title"])}. <span class="soft">Claude sees this when it picks the next moments.</span></p>')
        read = f"Last read on {datetime.fromisoformat(last).strftime('%a %-d %b')}. " if last else "Not read yet. "
        return ('<h2 id="views">Views</h2><div class="row"><p class="soft">' + read + "Read once a day. Instagram's can be two days behind.</p>"
                + self.button("/check-views", "Check now") + f'</div><div class="views">{body}</div>')

    def report_warning(self, sets: list[dict]) -> str:
        """YouTube strikes and warning emails can't be read by an app like this one."""
        choices = "".join(f'<option value="{a["id"]}">{NAMES[a["platform"]]} @{escape(a["handle"])}</option>' for s in sets for a in s["accounts"])
        return "<details><summary>I got a warning or strike</summary>" + self.form(
            "/report-warning", '<p class="soft">Clipper sees removed and blocked videos, but not strikes or warning emails. Saving one here pauses '
            f'every account on that platform.</p><label>Account<select name="id">{choices}</select></label>'
            '<label>What it said<input name="text" required></label><button class="stop">Pause that platform</button>') + "</details>" if choices else ""

    def sign_in(self, a: dict) -> str:
        app = "google" if a["platform"] == "youtube" else "meta"
        if not self.apps.get(app):
            return f'<a href="#{app}">First add your {app.title()} app details</a>'
        text = "Sign in again" if a["remote_id"] else "Sign in"
        if a["platform"] == "youtube":
            return self.button("/sign-in/youtube", text, id=a["id"])
        return self.button("/sign-in/meta", text)

    def account_row(self, a: dict, on: bool) -> tuple[str, str]:
        """What this account is doing, and the one thing to do next."""
        if not a["remote_id"]:
            return "Not signed in", self.sign_in(a)
        if a["platform"] in accounts.paused_platforms(self.conn):
            return '<span class="warn">Paused by a warning</span>', ""
        if a["problem"]:
            return f'<span class="warn">{escape(a["problem"])}</span>', self.sign_in(a)
        if not on:
            return "Signed in", "Switch this set on, under Needs you"
        low = '<br><span class="warn">Low reach: the last few posts did far worse than before</span>' if stats.low_reach(self.conn, a["id"]) else ""
        if a["live"]:
            return "Posting on schedule" + low, self.button("/live-off", "Stop scheduled posting", id=a["id"])
        following = self.conn.execute("SELECT id FROM posts WHERE account_id = ? AND state = 'scheduled' ORDER BY at LIMIT 1",
                                      (a["id"],)).fetchone()
        test = f'<a href="/test/{following["id"]}">Post a test clip…</a>' if following else "Approve a clip to test with"
        if a["tested"]:
            return "Tested, waiting for you" + low, self.button("/live-on", "Start scheduled posting", id=a["id"])
        return "Signed in, not tested", test

    def account_table(self, sets: list[dict]) -> str:
        rows, week = "", {a["id"]: a["week"] for a in stats.daily(self.conn, self.now)}
        for s in sets:
            switch = self.button("/switch-off", "Switch off set", id=s["id"]) if s["on"] else '<br><span class="soft">Switched off</span>'
            first = (f'<td class="wide" rowspan="{max(1, len(s["accounts"]))}"><b>{escape(s["name"])}</b><br>'
                     f'<span class="soft">{escape(s["permission"] or "No permission recorded")}</span>{switch}</td>')
            if not s["accounts"]:
                rows += f'<tr>{first}<td colspan="4" class="soft">No accounts yet</td></tr>'
            for a in s["accounts"]:
                state, action = self.account_row(a, s["on"])
                rows += (f'<tr>{first}<td>{NAMES[a["platform"]]}<br>@{escape(a["handle"])}</td><td>{_count(week.get(a["id"]))}</td>'
                         f'<td class="wide">{state}</td>'
                         f'<td>{action}</td></tr>')
                first = ""
        rules = "".join(self.rules(s) for s in sets)
        return '<h2 id="accounts">Accounts</h2>' + (
            f'<div class="scroll"><table><tr><th>Set</th><th>Account</th><th>7-day views</th><th>Status</th><th>Next step</th></tr>{rows}</table></div>'
            if rows else '<p class="soft">No account sets yet. Add the first one below.</p>') + rules

    def rules(self, s: dict) -> str:
        r = accounts.rules(self.conn, s["id"])
        return f'<details><summary>Campaign rules for {escape(s["name"])}</summary>' + self.form(
            "/rules", f'<input type="hidden" name="id" value="{s["id"]}">'
            f'<label>Tags every caption must have<input name="tags" value="{escape(r["tags"])}" placeholder="#tag @name"></label>'
            f'<label>Words to avoid, with commas between<input name="avoid" value="{escape(r["avoid"])}"></label>'
            f'<label>Longest clip, in seconds<input name="longest" type="number" min="10" max="{accounts.MAX_SECONDS}" value="{r["longest"]}"></label>'
            f'<label class="tick"><input type="checkbox" name="voice" value="yes"{" checked" if r["voice"] else ""}> '
            'Added narration is allowed</label><button class="go">Save</button><p class="soft">Used for clips edited from now on.</p>') + "</details>"

    def app_details(self) -> str:
        waiting = {("google" if r["platform"] == "youtube" else "meta")
                   for r in self.conn.execute("SELECT platform FROM accounts WHERE remote_id IS NULL")}

        def box(name: str, action: str, label: str, how: str, extra: str = "") -> str:
            saved = self.apps.get(name)
            shown = " open" if name in waiting and not saved else ""
            return (f'<details id="{name}"{shown}><summary>{label} app details ({"saved" if saved else "not added yet"})'
                    f"</summary>{how}") + self.form(
                action, '<p class="soft">Kept in this Mac\'s Keychain.</p>'
                '<label>App or client ID<input name="client" required autocomplete="off"></label>'
                f'<label>Secret<input name="secret" type="password" required autocomplete="off"></label>{extra}'
                '<button class="go">Save</button>') + "</details>"
        return box("google", "/google-app", "Google", GOOGLE_STEPS) + box(
            "meta", "/meta-app", "Meta", META_STEPS, '<label>Login configuration ID, if you made one<input name="config" autocomplete="off"></label>')

    def confirm(self, p: dict) -> str:
        """The last look before one test clip goes out."""
        title, caption = p["title"], p["caption"] or p["title"]
        if p["platform"] == "youtube":
            title, caption = youtube_words.text(p["title"], p["caption"])
            text = f"<p><b>Title:</b> {escape(title)}</p><p><b>Description:</b> {escape(caption) or 'None'}</p>"
            who = ('<label>Who can see it<select name="visibility"><option value="private">Private: only you</option>'
                   '<option value="public">Public: everyone</option></select></label>')
        else:
            text = f"<p><b>Caption:</b> {escape(caption)}</p>"
            who = ('<input type="hidden" name="visibility" value="public"><p class="warn">Everyone can see it. There is no private '
                   "option here. You can delete it in the app afterwards.</p>")
        return self.wrap(
            f'<h1>Post this test clip?</h1><div class="grid"><article class="card"><video src="/video/{p["clip_id"]}" controls '
            f'playsinline></video></article><article class="card"><p>To <b>{NAMES[p["platform"]]} @{escape(p["handle"])}</b></p>'
            f'{text}<p class="soft">This clip can\'t be used on {NAMES[p["platform"]]} again afterwards.</p>'
            + self.form("/test-post", f'<input type="hidden" name="id" value="{p["id"]}">{who}<button class="go" name="sure" '
                        f'value="yes">Yes, post it to @{escape(p["handle"])} now</button>')
            + '<p><a href="/">No, go back</a></p></article></div>')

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
        c = clips.get(conn, number)
        written = f.get("caption", c["caption"] if c else "").lower().split()
        missing = [t for t in accounts.rules(conn, c["set_id"])["tags"].split() if t.lower() not in written] if c else []
        if missing:
            raise clips.NotReady(f"Not approved. This campaign needs {' '.join(missing)} in the caption.")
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
    if path == "/add-source":
        return accounts.add_source(conn, number, f.get("source", ""))
    if path == "/remove-source":
        return accounts.remove_source(conn, number, f.get("source", ""))
    if path == "/keep-moment":
        return finder.approve(conn, number)
    if path == "/drop-moment":
        return finder.reject(conn, number, f.get("reason", ""))
    if path == "/edit-again":
        return editor.try_again(conn, number)
    if path == "/leave-out":
        return editor.leave_out(conn, number)
    if path == "/make-again":
        return editor.change(conn, number, f.get("title", ""), f.get("opening", ""), f.get("closing", ""), f.get("whole") == "yes")
    if path == "/noted":
        return stats.noted(conn, number)
    if path == "/put-back":
        return links.put_back(conn, number)
    if path in ("/no-links", "/want-links"):
        return links.wants(conn, f.get("campaign", ""), path == "/want-links")
    if path == "/add-link":
        return links.add(conn, number, f.get("link", ""))
    if path == "/report-warning":
        if not f.get("text", "").strip():
            raise ValueError("Say what the warning was.")
        if not conn.execute("SELECT 1 FROM accounts WHERE id = ?", (number,)).fetchone():
            raise accounts.NotAllowed("No such account.")
        return accounts.report_warning(conn, number, f["text"].strip())
    if path == "/rules":
        longest = int(f["longest"]) if f.get("longest", "").isdecimal() else 0
        return accounts.set_rules(conn, number, f.get("tags", ""), f.get("voice") == "yes", longest, f.get("avoid", ""))
    if path == "/find-again":
        return finder.try_again(conn, number)
    if path == "/live-on":
        return accounts.set_live(conn, number, True)
    if path == "/live-off":
        return accounts.set_live(conn, number, False)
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
        self.send_header("Referrer-Policy", "no-referrer")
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
        if self.path == "/page.js":
            return self._send(200, SCRIPT, "text/javascript; charset=utf-8")
        video = re.fullmatch(r"/(video|moment)/(\d+)", self.path)
        test = re.fullmatch(r"/test/(\d+)", self.path)
        back = re.fullmatch(r"/signed-in/(youtube|meta)", urlsplit(self.path).path)
        if self.path != "/" and not (video or test or back):
            return self._send(404, b"Not found")
        conn = db.connect(self.server.db_path)
        try:
            if video:
                return self._video(conn, video[1], int(video[2]))
            if back:
                asked = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                try:
                    self.server.message = self.server.signed_in(conn, back[1], asked)
                except REFUSED as e:
                    self.server.message = str(e)
                except (KeyError, IndexError, TypeError):
                    self.server.message = "The sign-in gave an unexpected answer. Try it again."
                return self._send(303, Location="/")
            if test:
                try:
                    p = self.server.poster.check(conn, int(test[1]))
                except accounts.NotAllowed as e:
                    self.server.message = str(e)
                    return self._send(303, Location="/")
                html = View(conn, self.server.key, self.server.clock(), None).confirm(p)
                return self._send(200, html.encode(), "text/html; charset=utf-8")
            now = self.server.clock()
            schedule.roll_missed(conn, now)
            schedule.plan(conn, now)
            message, self.server.message = self.server.message, None
            apps = {"google": bool(self.server.keys.get("google-app")), "meta": bool(self.server.keys.get("meta-app"))}
            html = View(conn, self.server.key, now, message, apps).page()
            self._send(200, html.encode(), "text/html; charset=utf-8")
        finally:
            conn.close()

    def _video(self, conn: sqlite3.Connection, kind: str, number: int) -> None:
        row = conn.execute(f"SELECT path FROM {'clips' if kind == 'video' else 'moments'} WHERE id = ?", (number,)).fetchone()
        try:
            path = Path(row["path"])
            size = path.stat().st_size
        except (TypeError, OSError):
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
        go = GO_TO.get(self.path, "/")
        try:
            handled, value = self.server.act(conn, self.path, fields)
            if handled and value and value.startswith(("https://", "/")):
                go = value
            else:
                self.server.message = value if handled else act(conn, self.path, fields)
            schedule.plan(conn, self.server.clock())
            self.server.edit_wake.set()
        except KeyError:
            return self._send(404, b"Not found")
        except REFUSED as e:
            self.server.message = str(e)
            go = {"/sign-in/youtube": "/#google", "/sign-in/meta": "/#meta"}.get(self.path, go)
        finally:
            conn.close()
        self._send(303, Location=go)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, db_path: Path, port: int, clock: Callable[[], datetime], keys, youtube: YouTube, meta: Meta,
                 find: finder.Finder, edit: editor.Editor):
        super().__init__(("127.0.0.1", port), Handler)
        self.db_path, self.clock, self.keys, self.youtube, self.meta = db_path, clock, keys, youtube, meta
        self.poster = posting.Poster({"youtube": youtube, "instagram": meta.instagram, "facebook": meta.facebook})
        self.checker = stats.Checker(self.poster.senders)
        self.check_asked, self.check_wake = threading.Event(), threading.Event()
        self.find, self.asked, self.looked, self.wake = find, set(), None, threading.Event()
        self.edit, self.edit_wake = edit, threading.Event()
        self.key = secrets.token_urlsafe(24)
        self.message: str | None = None
        self.sign_ins: dict[str, dict] = {}
        self.one_at_a_time = threading.Lock()
        conn = db.connect(db_path)
        posting.recover(conn)
        finder.recover(conn)
        editor.recover(conn)
        conn.close()

    # ------------------------------------------------------------ buttons that need the platforms
    def act(self, conn: sqlite3.Connection, path: str, f: dict[str, str]) -> tuple[bool, str | None]:
        """Returns whether this button was handled here, and a message or an address to go to."""
        number = int(f["id"]) if f.get("id", "").isdigit() else 0
        if path in ("/google-app", "/meta-app"):
            app = {"id": f.get("client", "").strip(), "secret": f.get("secret", "").strip()}
            if not all(app.values()):
                raise ValueError("Fill in both the ID and the secret.")
            if path == "/meta-app":
                app["config"] = f.get("config", "").strip()
            self.keys.put(path[1:], app)
            return True, "Saved in the Keychain. Now sign in to your accounts."
        if path == "/sign-in/youtube":
            state, verifier = self._start("youtube", account=number)
            return True, self.youtube.sign_in_url(self._address("youtube"), state, verifier)
        if path == "/sign-in/meta":
            state, _ = self._start("meta")
            return True, self.meta.sign_in_url(self._address("meta"), state)
        if path == "/test-post":
            if f.get("sure") != "yes" or f.get("visibility") not in ("private", "public"):
                raise accounts.NotAllowed("Nothing was posted.")
            self.poster.check(conn, number)
            threading.Thread(target=self._send_one, args=(number, f["visibility"]), daemon=True).start()
            return True, "Sending the test clip. Reload in a minute to see how it went."
        if path == "/look":
            s = next((s for s in accounts.list_sets(conn) if s["id"] == number), None)
            if not s or not s["sources"]:
                raise accounts.NotAllowed("Add a Twitch channel to this set first.")
            if accounts.is_paused(conn):
                raise accounts.NotAllowed("Everything is paused. Resume first.")
            self.asked.add(number)
            self.wake.set()
            return True, "Looking for new streams. A long one can take a while. Reload to see how far it is."
        if path == "/check-views":
            self.check_asked.set()
            self.check_wake.set()
            return True, "Reading the numbers. Reload in a few seconds."
        if path == "/submitted":
            return True, links.submit(conn, [int(n) for n in f.get("ids", "").split(",") if n.isdecimal()], self.clock())
        if path == "/settle":
            return True, posting.settle(conn, number, f.get("there") == "yes", self.clock())
        if path == "/try-again":
            return True, posting.try_again(conn, number, self.clock())
        return False, None

    def _send_one(self, post_id: int, visibility: str) -> None:
        conn = db.connect(self.db_path)
        try:
            with self.one_at_a_time:
                self.poster.send(conn, post_id, self.clock(), visibility)
        except accounts.NotAllowed as e:
            self.message = str(e)
        finally:
            conn.close()

    # ------------------------------------------------------------ signing in
    def _address(self, kind: str) -> str:
        host = "127.0.0.1" if kind == "youtube" else "localhost"
        return f"http://{host}:{self.server_address[1]}/signed-in/{kind}"

    def _start(self, kind: str, account: int = 0) -> tuple[str, str]:
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
        self.sign_ins[state] = {"kind": kind, "account": account, "verifier": verifier,
                                "until": time.monotonic() + SIGN_IN_MINUTES * 60}
        return state, verifier

    def signed_in(self, conn: sqlite3.Connection, kind: str, asked: dict[str, str]) -> str:
        """The platform sent the owner back. Only a sign-in started from this page counts, and only once."""
        started = self.sign_ins.pop(asked.get("state", ""), None)
        if not started or started["kind"] != kind or started["until"] < time.monotonic():
            raise accounts.NotAllowed("Start the sign-in again from this page.")
        if "code" not in asked:
            raise accounts.NotAllowed("The sign-in was cancelled.")
        everyone = [a for s in accounts.list_sets(conn) for a in s["accounts"]]
        if kind == "youtube":
            wanted = next((a for a in everyone if a["id"] == started["account"] and a["platform"] == "youtube"), None)
            if not wanted:
                raise accounts.NotAllowed("That account is no longer in the list.")
            channel, name, key = self.youtube.finish(asked["code"], self._address(kind), started["verifier"])
            if name.lower() != wanted["handle"].lower():
                raise accounts.NotAllowed(f"You chose the channel @{name}, but this account is @{wanted['handle']}. "
                                          "Sign in again and pick the right channel.")
            self.keys.put(f"youtube:{channel}", key)
            accounts.connected(conn, wanted["id"], channel)
            return f"Signed in to YouTube @{wanted['handle']}."
        done, missing = [], []
        found = self.meta.finish(asked["code"], self._address(kind))
        for a in everyone:
            if a["platform"] == "youtube":
                continue
            match = next((f for f in found if f.platform == a["platform"]
                          and a["handle"].lower() in (n.lower() for n in f.names)), None)
            label = f"{NAMES[a['platform']]} @{a['handle']}"
            if match:
                self.keys.put(f"{match.platform}:{match.id}", match.key)
                accounts.connected(conn, a["id"], match.id)
                done.append(label)
            else:
                missing.append(label)
        return " ".join(filter(None, (done and f"Signed in to {', '.join(done)}.", missing and
                                      f"Not found: {', '.join(missing)}. Check the name, and that you allowed that Page.")))

    # ------------------------------------------------------------ the schedule
    def run_schedule(self, every: float = 60) -> None:
        while True:
            conn = db.connect(self.db_path)
            try:
                with self.one_at_a_time:
                    self.poster.tick(conn, self.clock())
            except Exception as e:  # one bad minute must not end the schedule
                self.message = f"The schedule hit a problem ({type(e).__name__}). It tries again every minute."
            finally:
                conn.close()
            time.sleep(every)

    # ------------------------------------------------------------ views and warnings
    def check_once(self) -> None:
        asked = self.check_asked.is_set()
        self.check_asked.clear()
        conn = db.connect(self.db_path)
        try:
            self.checker.check(conn, self.clock(), everything=asked)
        finally:
            conn.close()

    def check_safely(self) -> None:
        try:
            self.check_once()
        except Exception as e:  # one bad check must not end the checking
            self.message = f"Reading the numbers hit a problem ({type(e).__name__}). It tries again in 10 minutes."

    def run_checker(self, every: float = 600) -> None:
        while True:
            self.check_wake.clear()
            self.check_safely()
            self.check_wake.wait(every)

    # ------------------------------------------------------------ finding
    def find_once(self) -> None:
        """Look where the owner asked, look everywhere if it is time, then work through one stream."""
        conn = db.connect(self.db_path)
        try:
            while self.asked:
                self.find.watch(conn, self.clock(), self.asked.pop())
            if self.looked is None or self.clock() - self.looked >= LOOK_EVERY:
                self.looked = self.clock()
                self.find.watch(conn, self.looked)
            self.find.work(conn, self.clock())
        except accounts.NotAllowed as e:
            self.message = str(e)
        finally:
            conn.close()

    def run_finder(self, every: float = 60) -> None:
        while True:
            self.wake.clear()
            try:
                self.find_once()
            except Exception as e:  # one bad look must not end the watching
                self.message = f"Looking for streams hit a problem ({type(e).__name__}). It tries again every minute."
            if not self.asked:
                self.wake.wait(every)

    # ------------------------------------------------------------ editing
    def edit_once(self) -> None:
        conn = db.connect(self.db_path)
        try:
            while self.edit.work(conn, self.clock()):
                pass
        finally:
            conn.close()

    def run_editor(self, every: float = 60) -> None:
        while True:
            self.edit_wake.clear()
            try:
                self.edit_once()
            except Exception as e:  # one bad edit must not end the editing
                self.message = f"Editing hit a problem ({type(e).__name__}). It tries again every minute."
            self.edit_wake.wait(every)


def make_server(db_path: Path, port: int = 8420, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                keys=None, youtube: YouTube | None = None, meta: Meta | None = None, find: finder.Finder | None = None,
                edit: editor.Editor | None = None) -> Server:
    keys = keys or Keychain()
    find = find or finder.Finder(Twitch(), Media(), Picker(), db_path.parent / "streams")
    edit = edit or editor.Editor(Twitch(), Media(), Director(), Speaker(), Render(), db_path.parent)
    return Server(db_path, port, clock, keys, youtube or YouTube(keys), meta or Meta(keys), find, edit)
