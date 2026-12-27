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
  reject_reason TEXT
);
-- UNIQUE (clip_id, platform) is the never-twice rule: one clip, one post per platform, ever.
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY,
  clip_id INTEGER NOT NULL REFERENCES clips(id),
  account_id INTEGER NOT NULL REFERENCES accounts(id),
  platform TEXT NOT NULL,
  at TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'scheduled' CHECK (state IN ('scheduled', 'posted', 'failed')),
  remote_id TEXT,
  error TEXT,
  UNIQUE (clip_id, platform),
  UNIQUE (account_id, at)
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn
