"""Small SQLite store for the public deployment: invites, users and a run log.

Only used when CODEVIZ_PUBLIC=1. Local use needs no database. Program source is never stored; the run log keeps who
ran what kind of program, when, how it ended and how long it took, for quotas and abuse handling.

Every call opens its own short connection, so the store is safe to use from FastAPI's worker threads. Writes that must
be atomic (redeeming an invite) run in one IMMEDIATE transaction. The schema is created on first open; moving to
Postgres later means reimplementing this module's functions, nothing else.
"""
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import time
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS invites (
    id INTEGER PRIMARY KEY,
    code_hash TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL DEFAULT '',
    uses_left INTEGER NOT NULL,
    expires_at REAL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    invite_id INTEGER REFERENCES invites(id),
    label TEXT NOT NULL DEFAULT '',
    disabled INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    at REAL NOT NULL,
    language TEXT NOT NULL,
    status TEXT,
    ms REAL
);
CREATE INDEX IF NOT EXISTS runs_by_user_time ON runs(user_id, at);
CREATE INDEX IF NOT EXISTS runs_by_time ON runs(at);
CREATE TABLE IF NOT EXISTS admin_actions (
    id INTEGER PRIMARY KEY,
    at REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT ''
);
"""


def hash_code(code):
    # Invite codes are long random strings, so a plain SHA-256 is enough: there is nothing to brute-force offline.
    return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA foreign_keys=ON")
            yield con
        finally:
            con.close()

    # ---- invites ----
    def create_invite(self, uses=1, label="", days=None):
        """A new invite code (shown once; only its hash is kept). Returns (id, code)."""
        if uses < 1:
            raise ValueError("uses must be at least 1")
        code = secrets.token_urlsafe(12)
        now = time.time()
        with self.connect() as con:
            cur = con.execute("INSERT INTO invites (code_hash, label, uses_left, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
                              (hash_code(code), label, uses, now + days * 86400 if days else None, now))
            return cur.lastrowid, code

    def redeem(self, code, label=""):
        """Use one seat of a valid invite and create a user. Returns the user id, or None if the code is not usable."""
        if not code or len(code) > 200:
            return None
        now = time.time()
        with self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            try:
                row = con.execute("SELECT id, uses_left, expires_at, revoked FROM invites WHERE code_hash = ?",
                                  (hash_code(code),)).fetchone()
                if row is None or row["revoked"] or row["uses_left"] < 1 or (row["expires_at"] and row["expires_at"] < now):
                    con.execute("ROLLBACK")
                    return None
                con.execute("UPDATE invites SET uses_left = uses_left - 1 WHERE id = ?", (row["id"],))
                cur = con.execute("INSERT INTO users (invite_id, label, created_at) VALUES (?, ?, ?)", (row["id"], label, now))
                con.execute("COMMIT")
                return cur.lastrowid
            except BaseException:
                con.execute("ROLLBACK")
                raise

    def list_invites(self):
        with self.connect() as con:
            return [dict(r) for r in con.execute(
                "SELECT i.id, i.label, i.uses_left, i.expires_at, i.revoked, i.created_at, "
                "(SELECT COUNT(*) FROM users u WHERE u.invite_id = i.id) AS used FROM invites i ORDER BY i.id")]

    def revoke_invite(self, invite_id):
        with self.connect() as con:
            return con.execute("UPDATE invites SET revoked = 1 WHERE id = ?", (invite_id,)).rowcount == 1

    # ---- users ----
    def get_user(self, user_id):
        with self.connect() as con:
            row = con.execute("SELECT id, invite_id, label, disabled, created_at FROM users WHERE id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def list_users(self):
        with self.connect() as con:
            return [dict(r) for r in con.execute(
                "SELECT u.id, u.invite_id, u.label, u.disabled, u.created_at, "
                "(SELECT COUNT(*) FROM runs r WHERE r.user_id = u.id) AS runs FROM users u ORDER BY u.id")]

    def delete_user(self, user_id):
        """Remove a user and their run log for good (a deletion request). Returns False if there was no such user."""
        with self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("DELETE FROM runs WHERE user_id = ?", (user_id,))
            gone = con.execute("DELETE FROM users WHERE id = ?", (user_id,)).rowcount == 1
            con.execute("COMMIT")
            return gone

    def set_disabled(self, user_id, disabled=True):
        with self.connect() as con:
            return con.execute("UPDATE users SET disabled = ? WHERE id = ?", (1 if disabled else 0, user_id)).rowcount == 1

    # ---- run log ----
    def record_run(self, user_id, language, status, ms):
        with self.connect() as con:
            con.execute("INSERT INTO runs (user_id, at, language, status, ms) VALUES (?, ?, ?, ?, ?)",
                        (user_id, time.time(), language, status, ms))

    def runs_since(self, user_id, since):
        with self.connect() as con:
            return con.execute("SELECT COUNT(*) FROM runs WHERE user_id = ? AND at >= ?", (user_id, since)).fetchone()[0]

    def prune_runs(self, before):
        """Delete run log entries older than `before` (unix time). Returns how many were removed."""
        with self.connect() as con:
            return con.execute("DELETE FROM runs WHERE at < ?", (before,)).rowcount

    def activity(self, since):
        """Per-user run counts since `since`, busiest first: for spotting abuse (many timeouts, many runs)."""
        with self.connect() as con:
            return [dict(r) for r in con.execute(
                "SELECT r.user_id, u.label, u.disabled, COUNT(*) AS runs, "
                "SUM(r.status = 'timeout') AS timeouts, SUM(r.status IN ('error', 'worker_error')) AS errors, "
                "ROUND(SUM(COALESCE(r.ms, 0)) / 1000.0, 1) AS seconds, MAX(r.at) AS last_run "
                "FROM runs r JOIN users u ON u.id = r.user_id WHERE r.at >= ? "
                "GROUP BY r.user_id ORDER BY runs DESC", (since,))]

    # ---- admin audit log ----
    def log_action(self, actor, action, target="", detail=""):
        with self.connect() as con:
            con.execute("INSERT INTO admin_actions (at, actor, action, target, detail) VALUES (?, ?, ?, ?, ?)",
                        (time.time(), actor, action, str(target), detail))

    def actions(self, limit=50):
        with self.connect() as con:
            return [dict(r) for r in con.execute("SELECT * FROM admin_actions ORDER BY id DESC LIMIT ?", (limit,))]

    # ---- backups ----
    def backup(self, folder, keep=14):
        """Copy the database into `folder` with SQLite's online backup (safe while the server writes), check the copy,
        and keep only the newest `keep` backups. Returns the new file's path."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / time.strftime("codeviz-%Y%m%d-%H%M%S.db")
        partial = target.with_suffix(".partial")
        with self.connect() as con:
            dest = sqlite3.connect(partial)
            try:
                con.backup(dest)
                if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("backup failed its integrity check")
            finally:
                dest.close()
        os.replace(partial, target)   # a backup file only appears once it is complete and checked
        for old in sorted(folder.glob("codeviz-*.db"))[:-keep] if keep > 0 else []:
            old.unlink()
        return target

    def restore(self, backup_file):
        """Replace this database's contents with a backup, through SQLite's backup API (so its journal files stay
        consistent: no files are copied or deleted by hand). The backup is checked first. Stop the server before."""
        src = sqlite3.connect(f"file:{Path(backup_file).resolve()}?mode=ro", uri=True)
        try:
            if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("the backup failed its integrity check; nothing was changed")
            with self.connect() as con:
                src.backup(con)
        finally:
            src.close()
