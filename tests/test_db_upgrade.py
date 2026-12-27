import sqlite3

from clipper_agent import accounts, db

OLD = """
CREATE TABLE account_sets (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, permission TEXT, switched_on INTEGER NOT NULL DEFAULT 0);
CREATE TABLE accounts (id INTEGER PRIMARY KEY, set_id INTEGER NOT NULL REFERENCES account_sets(id), platform TEXT NOT NULL, handle TEXT NOT NULL COLLATE NOCASE, UNIQUE (set_id, platform), UNIQUE (platform, handle));
CREATE TABLE clips (id INTEGER PRIMARY KEY, set_id INTEGER NOT NULL REFERENCES account_sets(id), source TEXT NOT NULL, start_s REAL NOT NULL, end_s REAL NOT NULL, path TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE, title TEXT NOT NULL, caption TEXT NOT NULL, transcript TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'waiting', reject_reason TEXT);
CREATE TABLE posts (id INTEGER PRIMARY KEY, clip_id INTEGER NOT NULL REFERENCES clips(id), account_id INTEGER NOT NULL REFERENCES accounts(id), platform TEXT NOT NULL, at TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'scheduled' CHECK (state IN ('scheduled', 'posted', 'failed')), remote_id TEXT, error TEXT, UNIQUE (clip_id, platform), UNIQUE (account_id, at));
INSERT INTO account_sets VALUES (1, 'A', 'Campaign', 1);
INSERT INTO accounts VALUES (7, 1, 'youtube', 'a');
INSERT INTO clips VALUES (3, 1, 's', 0, 30, '/x.mp4', 'f', 'T', 'C', '', 'approved', NULL);
INSERT INTO posts VALUES (9, 3, 7, 'youtube', '2026-12-29T00:30:00+00:00', 'scheduled', NULL, NULL);
"""


def test_a_database_from_the_first_version_keeps_everything(tmp_path):
    raw = sqlite3.connect(tmp_path / "old.db")
    raw.executescript(OLD)
    raw.close()
    for _ in range(2):  # opening it again must change nothing more
        c = db.connect(tmp_path / "old.db")
        post = dict(c.execute("SELECT * FROM posts").fetchone())
        assert (post["id"], post["clip_id"], post["account_id"], post["state"], post["attempts"]) == (9, 3, 7, "scheduled", 0)
        c.execute("UPDATE posts SET state = 'unsure'")
        c.rollback()
        [a] = accounts.list_sets(c)[0]["accounts"]
        assert (a["handle"], a["remote_id"], a["live"]) == ("a", None, False)
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        c.close()


def test_a_database_from_before_editing_keeps_its_moments(tmp_path):
    c = db.connect(tmp_path / "old.db")
    c.executescript("DROP TABLE moments; ALTER TABLE clips DROP COLUMN notes; CREATE TABLE moments (id INTEGER PRIMARY KEY, stream_id INTEGER, start_s REAL, end_s REAL, title TEXT, "
                    "why TEXT, score INTEGER, transcript TEXT, chat TEXT, path TEXT, state TEXT NOT NULL DEFAULT 'suggested', reject_reason TEXT);"
                    "INSERT INTO moments (id, title, state) VALUES (1, 'A', 'approved'), (2, 'B', 'suggested')")
    c.close()
    for _ in range(2):
        c = db.connect(tmp_path / "old.db")
        assert [(m["title"], m["edit"], m["edit_tries"]) for m in c.execute("SELECT * FROM moments")] == [("A", "waiting", 0), ("B", None, 0)]
        c.execute("SELECT notes FROM clips")
        c.close()
