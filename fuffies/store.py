"""What the user decided in the app: categories, rules, limits, goals, access.

Kept in a database of its own. Neither an import nor a rebuilt ledger touches it.
"""

import contextlib
import hashlib
import json
import secrets
import sqlite3
import threading
import time

from .contacts import match_key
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
CREATE TABLE IF NOT EXISTS refused (bill TEXT NOT NULL, booking TEXT NOT NULL, PRIMARY KEY (bill, booking));
CREATE TABLE IF NOT EXISTS related (one TEXT NOT NULL, other TEXT NOT NULL, joined INTEGER NOT NULL,
  PRIMARY KEY (one, other));
CREATE TABLE IF NOT EXISTS comments (
  id INTEGER PRIMARY KEY, booking TEXT NOT NULL, text TEXT NOT NULL, name TEXT NOT NULL, author TEXT NOT NULL,
  made REAL NOT NULL, edited REAL);
CREATE TABLE IF NOT EXISTS loans (id INTEGER PRIMARY KEY, terms TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recipients (iban TEXT PRIMARY KEY, name TEXT NOT NULL, used REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, token TEXT NOT NULL UNIQUE, writes INTEGER NOT NULL,
  created REAL NOT NULL, used REAL);
CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, logo TEXT NOT NULL DEFAULT '', picture TEXT);
CREATE TABLE IF NOT EXISTS matches (
  kind TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, contact INTEGER NOT NULL, PRIMARY KEY (kind, key));
CREATE TABLE IF NOT EXISTS looks (
  account TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', logo TEXT NOT NULL DEFAULT '', picture TEXT);
CREATE TABLE IF NOT EXISTS people (subject TEXT PRIMARY KEY, picture TEXT, own INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pictures (hash TEXT PRIMARY KEY, content BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS logos (key TEXT PRIMARY KEY, domain TEXT, checked REAL NOT NULL);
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
        if "subject" not in [column[1] for column in self.db.execute("PRAGMA table_info(sessions)")]:
            self.db.execute("ALTER TABLE sessions ADD COLUMN subject TEXT")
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

    def server(self):
        """An id for this installation. It stays when the address changes."""
        known = self.setting("server")
        if known is None:
            known = secrets.token_hex(8)
            self.set_setting("server", known)
        return known

    def decided(self):
        allowance = self.setting("allowance")
        return Decisions(choices=self.choices(), rules=self.rules(), limits=self.limits(), goals=self.goals(),
                         allowance=float(allowance) if allowance else None, contacts=self.contacts(),
                         accounts=self.looks(), loans=self.loans(),
                         refused=self._read("SELECT bill, booking FROM refused"),
                         comments=self.comments(), links=self._read("SELECT one, other, joined FROM related"),
                         count_property=self.setting("countProperty") == "1")

    def refuse_bill(self, bill, booking, refused):
        """The user says whether a bill belongs to a payment."""
        self._write("INSERT OR REPLACE INTO refused VALUES (?, ?)" if refused
                    else "DELETE FROM refused WHERE bill = ? AND booking = ?", bill, booking)

    def comments(self):
        columns = ("id", "booking", "text", "by", "author", "at", "edited")
        rows = self._read("SELECT id, booking, text, name, author, made, edited FROM comments ORDER BY made, id")
        return [dict(zip(columns, row, strict=True)) for row in rows]

    def add_comment(self, booking, text, name, author, made=None):
        return self._write("INSERT INTO comments (booking, text, name, author, made) VALUES (?, ?, ?, ?, ?)",
                           booking, text, name, author, made or time.time())

    def change_comment(self, number, text):
        """None deletes it."""
        if text is None:
            self._write("DELETE FROM comments WHERE id = ?", number)
        else:
            self._write("UPDATE comments SET text = ?, edited = ? WHERE id = ?", text, time.time(), number)

    def set_link(self, ones, others, joined):
        """`ones` and `others`: every id the two bookings have had, the present one first. None: nothing is said."""
        with self.together():
            for one in ones:
                for other in others:
                    self._write("DELETE FROM related WHERE one = ? AND other = ?", *sorted((one, other)))
            if joined is not None:
                self._write("INSERT INTO related VALUES (?, ?, ?)", *sorted((ones[0], others[0])), int(joined))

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

    def loans(self):
        return [{"id": i, "terms": json.loads(t)} for i, t in self._read("SELECT id, terms FROM loans ORDER BY id")]

    def save_loan(self, number, terms):
        return self._write("INSERT OR REPLACE INTO loans VALUES (?, ?)", number, json.dumps(terms))

    def drop_loan(self, number):
        self._write("DELETE FROM loans WHERE id = ?", number)

    def recipients(self):
        return [{"iban": i, "name": n} for i, n in self._read("SELECT iban, name FROM recipients ORDER BY used DESC")]

    def remember_recipient(self, iban, name):
        self._write("INSERT OR REPLACE INTO recipients VALUES (?, ?, ?)", iban, name, time.time(), numbers=False)

    def forget_recipient(self, iban):
        self._write("DELETE FROM recipients WHERE iban = ?", iban, numbers=False)

    # --- contacts, accounts, pictures --------------------------------------

    def contacts(self):
        out = {i: {"id": i, "name": n, "kind": k, "logo": logo, "picture": p, "matches": []} for i, n, k, logo, p in
               self._read("SELECT id, name, kind, logo, picture FROM contacts ORDER BY name COLLATE NOCASE")}
        for contact, kind, value in self._read("SELECT contact, kind, value FROM matches ORDER BY kind, value"):
            out[contact]["matches"].append({"kind": kind, "value": value})
        return list(out.values())

    def save_contact(self, number, name, kind, logo, matches):
        """A match belongs to one contact: this one takes it from another."""
        with self.together():
            if number is None:
                number = self._write("INSERT INTO contacts (name, kind, logo) VALUES (?, ?, ?)", name, kind, logo)
            else:
                self._write("UPDATE contacts SET name = ?, kind = ?, logo = ? WHERE id = ?", name, kind, logo, number)
            self._write("DELETE FROM matches WHERE contact = ?", number)
            for m in matches:
                self._write("INSERT OR REPLACE INTO matches VALUES (?, ?, ?, ?)",
                            m["kind"], match_key(m["kind"], m["value"]), m["value"], number)
        return number

    def drop_contact(self, number):
        with self.together():
            self._write("DELETE FROM matches WHERE contact = ?", number)
            self._write("DELETE FROM rules WHERE payee = ?", f"contact:{number}")
            self._write("DELETE FROM contacts WHERE id = ?", number)
            self._sweep()

    def looks(self):
        return {a: {"name": n, "logo": logo, "picture": p}
                for a, n, logo, p in self._read("SELECT account, name, logo, picture FROM looks")}

    def set_look(self, account, name, logo):
        self._write("INSERT INTO looks (account, name, logo) VALUES (?, ?, ?) ON CONFLICT (account) "
                    "DO UPDATE SET name = excluded.name, logo = excluded.logo", account, name, logo)

    def picture(self, name):
        rows = self._read("SELECT content FROM pictures WHERE hash = ?", name)
        return rows[0][0] if rows else None

    def _keep(self, content):
        if content is None:
            return None
        name = hashlib.sha256(content).hexdigest()[:32]
        self._write("INSERT OR IGNORE INTO pictures VALUES (?, ?)", name, content)
        return name

    def _sweep(self):
        """Pictures nobody uses any more."""
        used = " UNION ".join(f"SELECT picture FROM {t} WHERE picture IS NOT NULL"  # noqa: S608
                              for t in ("contacts", "looks", "people"))
        self._write(f"DELETE FROM pictures WHERE hash NOT IN ({used})")  # noqa: S608

    def set_contact_picture(self, number, content):
        with self.together():
            self._write("UPDATE contacts SET picture = ? WHERE id = ?", self._keep(content), number)
            self._sweep()

    def set_account_picture(self, account, content):
        with self.together():
            self._write("INSERT INTO looks (account, picture) VALUES (?, ?) ON CONFLICT (account) "
                        "DO UPDATE SET picture = excluded.picture", account, self._keep(content))
            self._sweep()

    def set_portrait(self, subject, content, own=True):
        """`own`: they chose it, so the one from the sign-in does not replace it."""
        with self.together():
            if own or not self._read("SELECT 1 FROM people WHERE subject = ? AND own = 1", subject):
                self._write("INSERT OR REPLACE INTO people VALUES (?, ?, ?)", subject, self._keep(content), int(own))
            self._sweep()

    def portrait(self, subject):
        rows = self._read("SELECT picture FROM people WHERE subject = ?", subject)
        return rows[0][0] if rows else None

    def logos(self):
        return {k: (d, c) for k, d, c in self._read("SELECT key, domain, checked FROM logos")}

    def keep_logo(self, key, domain):
        self._write("INSERT OR REPLACE INTO logos VALUES (?, ?, ?)", key, domain, time.time(), numbers=False)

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
    def open_session(self, name, subject=None):
        token = secrets.token_urlsafe(32)
        with self.lock:
            if subject:  # a picture chosen in a session from before there were subjects
                self.db.execute("UPDATE OR IGNORE people SET subject = ? WHERE subject = ?", (subject, f"name:{name}"))
            self.db.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
            self.db.execute("INSERT INTO sessions (token, name, expires, subject) VALUES (?, ?, ?, ?)",
                            (digest(token), name, time.time() + SESSION_DAYS * 86400, subject))
        return token

    def session(self, token):
        """(name, subject) of who is signed in, or None."""
        rows = self._read("SELECT name, subject FROM sessions WHERE token = ? AND expires > ?",
                          digest(token), time.time())
        return (rows[0][0], rows[0][1] or f"name:{rows[0][0]}") if rows else None

    def close_session(self, token):
        with self.lock:
            self.db.execute("DELETE FROM sessions WHERE token = ?", (digest(token),))
