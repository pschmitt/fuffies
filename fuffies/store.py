"""What the user decided in the app: categories, rules, limits, goals, access.

Kept in a database of its own. Neither an import nor a rebuilt ledger touches it.
"""

import contextlib
import hashlib
import secrets
import sqlite3
import threading
import time

from .views import Decisions

SCHEMA = """
CREATE TABLE IF NOT EXISTS choices (booking TEXT PRIMARY KEY, category TEXT NOT NULL, changed REAL NOT NULL);
CREATE TABLE IF NOT EXISTS rules (
  kind TEXT NOT NULL, payee TEXT NOT NULL, category TEXT NOT NULL, changed REAL NOT NULL,
  PRIMARY KEY (kind, payee));
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, name TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS limits (category TEXT PRIMARY KEY, amount REAL NOT NULL);
CREATE TABLE IF NOT EXISTS goals (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, target REAL NOT NULL, account TEXT, due TEXT);
CREATE TABLE IF NOT EXISTS recipients (iban TEXT PRIMARY KEY, name TEXT NOT NULL, used REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, token TEXT NOT NULL UNIQUE, writes INTEGER NOT NULL,
  created REAL NOT NULL, used REAL);
"""
SESSION_DAYS = 7


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.version = 0

    @contextlib.contextmanager
    def together(self):
        """Many writes at once: all of them are stored, or none."""
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")

    def _write(self, sql, *args, numbers=True):
        """`numbers`: the change can show in the computed answers, so they are made again."""
        with self.lock:
            row = self.db.execute(sql, args).lastrowid
            self.version += numbers
            return row

    def _read(self, sql, *args):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def choices(self):
        return dict(self._read("SELECT booking, category FROM choices"))

    def rules(self):
        return {(k, p): c for k, p, c in self._read("SELECT kind, payee, category FROM rules")}

    def choose(self, booking, category):
        if category is None:
            self._write("DELETE FROM choices WHERE booking = ?", booking)
        else:
            self._write("INSERT OR REPLACE INTO choices VALUES (?, ?, ?)", booking, category, time.time())

    def set_rule(self, kind, payee, category):
        if category is None:
            self._write("DELETE FROM rules WHERE kind = ? AND payee = ?", kind, payee)
        else:
            self._write("INSERT OR REPLACE INTO rules VALUES (?, ?, ?, ?)", kind, payee, category, time.time())

    def setting(self, key):
        rows = self._read("SELECT value FROM settings WHERE key = ?", key)
        return rows[0][0] if rows else None

    def set_setting(self, key, value):
        if value is None:
            self._write("DELETE FROM settings WHERE key = ?", key)
        else:
            self._write("INSERT OR REPLACE INTO settings VALUES (?, ?)", key, str(value))

    def decided(self):
        allowance = self.setting("allowance")
        return Decisions(choices=self.choices(), rules=self.rules(), limits=self.limits(), goals=self.goals(),
                         allowance=float(allowance) if allowance else None)

    def limits(self):
        return dict(self._read("SELECT category, amount FROM limits"))

    def set_limit(self, category, amount):
        if amount is None:
            self._write("DELETE FROM limits WHERE category = ?", category)
        else:
            self._write("INSERT OR REPLACE INTO limits VALUES (?, ?)", category, amount)

    def goals(self):
        rows = self._read("SELECT id, name, target, account, due FROM goals ORDER BY id")
        return [dict(zip(("id", "name", "target", "account", "due"), row, strict=True)) for row in rows]

    def save_goal(self, number, name, target, account, due):
        return self._write("INSERT OR REPLACE INTO goals VALUES (?, ?, ?, ?, ?)", number, name, target, account, due)

    def drop_goal(self, number):
        self._write("DELETE FROM goals WHERE id = ?", number)

    def recipients(self):
        return [{"iban": i, "name": n} for i, n in self._read("SELECT iban, name FROM recipients ORDER BY used DESC")]

    def remember_recipient(self, iban, name):
        self._write("INSERT OR REPLACE INTO recipients VALUES (?, ?, ?)", iban, name, time.time(), numbers=False)

    def forget_recipient(self, iban):
        self._write("DELETE FROM recipients WHERE iban = ?", iban, numbers=False)

    # --- access ------------------------------------------------------------

    def tokens(self):
        rows = self._read("SELECT id, name, writes, created, used FROM tokens ORDER BY id")
        return [{"id": i, "name": n, "writes": bool(w), "created": c, "used": u} for i, n, w, c, u in rows]

    def add_token(self, name, writes):
        """The token is shown once; only its hash stays here."""
        token = f"fuffies_{secrets.token_urlsafe(32)}"
        self._write("INSERT INTO tokens (name, token, writes, created) VALUES (?, ?, ?, ?)",
                    name, digest(token), int(writes), time.time(), numbers=False)
        return token

    def drop_token(self, number):
        self._write("DELETE FROM tokens WHERE id = ?", number, numbers=False)

    def token(self, given):
        """'write', 'read' or None."""
        rows = self._read("SELECT id, writes, used FROM tokens WHERE token = ?", digest(given))
        if not rows:
            return None
        number, writes, used = rows[0]
        if not used or time.time() - used > 600:
            self._write("UPDATE tokens SET used = ? WHERE id = ?", time.time(), number, numbers=False)
        return "write" if writes else "read"

    # Only a hash is stored, so a copy of the database opens no session.
    def open_session(self, name):
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.db.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
            self.db.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                            (digest(token), name, time.time() + SESSION_DAYS * 86400))
        return token

    def session(self, token):
        rows = self._read("SELECT name FROM sessions WHERE token = ? AND expires > ?", digest(token), time.time())
        return rows[0][0] if rows else None

    def close_session(self, token):
        with self.lock:
            self.db.execute("DELETE FROM sessions WHERE token = ?", (digest(token),))
