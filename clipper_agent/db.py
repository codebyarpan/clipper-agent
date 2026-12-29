"""The one database file. Times are ISO text in UTC."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS account_sets (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  permission TEXT,
  switched_on INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS set_sources (
  set_id INTEGER NOT NULL REFERENCES account_sets(id),
  source TEXT NOT NULL,
  UNIQUE (set_id, source)
);
CREATE TABLE IF NOT EXISTS accounts (
  id INTEGER PRIMARY KEY,
  set_id INTEGER NOT NULL REFERENCES account_sets(id),
  platform TEXT NOT NULL,
  handle TEXT NOT NULL COLLATE NOCASE,
  remote_id TEXT,                     -- the platform's own id, once signed in
  problem TEXT,                       -- why it can't post, such as an expired sign-in
  tested INTEGER NOT NULL DEFAULT 0,  -- a test post has worked on this exact account
  live INTEGER NOT NULL DEFAULT 0,    -- scheduled clips go out by themselves
  UNIQUE (set_id, platform),
  UNIQUE (platform, handle)
);
CREATE TABLE IF NOT EXISTS platform_pauses (platform TEXT PRIMARY KEY, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS clips (
  id INTEGER PRIMARY KEY,
  set_id INTEGER NOT NULL REFERENCES account_sets(id),
  source TEXT NOT NULL,
  start_s REAL NOT NULL,
  end_s REAL NOT NULL,
  path TEXT NOT NULL,
  fingerprint TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  caption TEXT NOT NULL,
  transcript TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'approved', 'rejected')),
  reject_reason TEXT,
  notes TEXT NOT NULL DEFAULT '[]'    -- what the checks were unsure about
);
CREATE TABLE IF NOT EXISTS channel_checks (channel TEXT PRIMARY KEY, at TEXT NOT NULL, problem TEXT);
CREATE TABLE IF NOT EXISTS streams (
  id INTEGER PRIMARY KEY,
  set_id INTEGER NOT NULL REFERENCES account_sets(id),
  channel TEXT NOT NULL,
  source TEXT NOT NULL UNIQUE,        -- the same name the clips made from it carry
  title TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('found', 'working', 'done', 'failed', 'skipped')),
  attempts INTEGER NOT NULL DEFAULT 0,
  not_before TEXT,                    -- a failed try waits until then
  note TEXT,                          -- the step it is on, or why it stopped
  took_s INTEGER
);
CREATE TABLE IF NOT EXISTS moments (
  id INTEGER PRIMARY KEY,
  stream_id INTEGER NOT NULL REFERENCES streams(id),
  start_s REAL NOT NULL,
  end_s REAL NOT NULL,
  title TEXT NOT NULL,
  why TEXT NOT NULL,
  score INTEGER NOT NULL,
  transcript TEXT NOT NULL,
  chat TEXT NOT NULL,
  path TEXT NOT NULL,                 -- a small preview, not the finished clip
  state TEXT NOT NULL DEFAULT 'suggested' CHECK (state IN ('suggested', 'approved', 'rejected')),
  reject_reason TEXT,
  edit TEXT,                          -- waiting, working, done or failed, once approved
  edit_tries INTEGER NOT NULL DEFAULT 0,
  edit_after TEXT,
  edit_note TEXT,
  plan TEXT,                          -- framing, words and narration, as JSON
  old_plan TEXT,                      -- before the owner's latest change
  clip_id INTEGER REFERENCES clips(id)
);
CREATE TABLE IF NOT EXISTS set_rules (
  set_id INTEGER PRIMARY KEY REFERENCES account_sets(id),
  tags TEXT NOT NULL,
  voice INTEGER NOT NULL,             -- whether added narration is allowed
  longest INTEGER NOT NULL,
  avoid TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS account_checks (  -- the last time this account's numbers were read
  account_id INTEGER PRIMARY KEY REFERENCES accounts(id),
  at TEXT NOT NULL,
  problem TEXT,
  again TEXT                          -- set when it is worth trying again the same day
);
CREATE TABLE IF NOT EXISTS no_links (campaign TEXT PRIMARY KEY);  -- the owner said it wants no links
"""
# UNIQUE (clip_id, platform) is the never-twice rule: one clip, one post per platform, ever.
# "posting" is claimed before anything is sent. "unsure" means it may be public: only the owner can settle it.
POSTS = """
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY,
  clip_id INTEGER NOT NULL REFERENCES clips(id),
  account_id INTEGER NOT NULL REFERENCES accounts(id),
  platform TEXT NOT NULL,
  at TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'scheduled' CHECK (state IN ('scheduled', 'posting', 'posted', 'failed', 'unsure')),
  attempts INTEGER NOT NULL DEFAULT 0,
  remote_id TEXT,
  url TEXT,
  error TEXT,
  UNIQUE (clip_id, platform),
  UNIQUE (account_id, at)
);
"""


# readings hold the platform's running total, one per post and day. post_watch is what else is known after posting.
WATCH = """
CREATE TABLE IF NOT EXISTS readings (
  post_id INTEGER NOT NULL REFERENCES posts(id),
  day TEXT NOT NULL,                  -- the owner's day, not UTC
  views INTEGER NOT NULL,
  likes INTEGER,
  comments INTEGER,
  PRIMARY KEY (post_id, day)
);
CREATE TABLE IF NOT EXISTS post_watch (
  post_id INTEGER PRIMARY KEY REFERENCES posts(id),
  campaign TEXT,                      -- as it was when the post went out
  public INTEGER,
  found INTEGER NOT NULL DEFAULT 0,   -- the platform has shown it to us at least once
  problem TEXT,
  noted INTEGER NOT NULL DEFAULT 0,   -- the owner has seen the problem
  submitted TEXT
);
"""


def _upgrade(conn: sqlite3.Connection) -> None:
    """Bring a database from the first version up to date, keeping every row."""
    def columns(table: str) -> set[str]:
        return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}

    if "live" in columns("accounts") and "attempts" in columns("posts") and "clip_id" in columns("moments") and "notes" in columns("clips"):
        return
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if "notes" not in columns("clips"):
            conn.execute("ALTER TABLE clips ADD COLUMN notes TEXT NOT NULL DEFAULT '[]'")
        if "clip_id" not in columns("moments"):
            for name in ("edit TEXT", "edit_tries INTEGER NOT NULL DEFAULT 0", "edit_after TEXT", "edit_note TEXT", "plan TEXT", "old_plan TEXT",
                         "clip_id INTEGER REFERENCES clips(id)"):
                conn.execute(f"ALTER TABLE moments ADD COLUMN {name}")
            conn.execute("UPDATE moments SET edit = 'waiting' WHERE state = 'approved'")
        have = columns("accounts")
        for name, kind in (("remote_id", "TEXT"), ("problem", "TEXT"), ("tested", "INTEGER NOT NULL DEFAULT 0"),
                           ("live", "INTEGER NOT NULL DEFAULT 0")):
            if name not in have:
                conn.execute(f"ALTER TABLE accounts ADD COLUMN {name} {kind}")
        if "attempts" not in columns("posts"):
            conn.execute("ALTER TABLE posts RENAME TO posts_before")
            conn.execute(POSTS)
            conn.execute("INSERT INTO posts (id, clip_id, account_id, platform, at, state, remote_id, error) "
                         "SELECT id, clip_id, account_id, platform, at, state, remote_id, error FROM posts_before")
            conn.execute("DROP TABLE posts_before")


def connect(path: str | Path) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA + POSTS)
    _upgrade(conn)
    conn.executescript(WATCH)  # after the upgrade, which may rebuild the posts these point to
    return conn
