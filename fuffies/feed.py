"""What the sources reported, kept in the app's database, and what of it the ledger does not have yet.

Nothing here is ever written to the ledger. Every answer is computed from the
complete state, so a run that happens twice, or a file that repeats what a bank
already said, changes nothing. The order of trust: the ledger, then documents,
then connections. A booking that a more trusted list has is not shown again.
"""

import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal

from .ledger import BASE, UNCATEGORISED, ZERO, Booking, Split, is_shared
from .matching import NEAR, WIDE, Item, pair, without, words
from .patterns import payee_key
from .sources import OWN
from .views import Live

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, config TEXT NOT NULL,
  memory TEXT NOT NULL DEFAULT '{}',
  fixed INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'new', message TEXT NOT NULL DEFAULT '',
  question TEXT, ran REAL, due REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS streams (
  source INTEGER NOT NULL, key TEXT NOT NULL, name TEXT NOT NULL, currency TEXT NOT NULL, wallet INTEGER NOT NULL,
  account TEXT, balance TEXT, balance_day TEXT, spans TEXT NOT NULL DEFAULT '[]', seen REAL NOT NULL,
  PRIMARY KEY (source, key));
CREATE TABLE IF NOT EXISTS rows (
  id TEXT PRIMARY KEY, source INTEGER NOT NULL, key TEXT NOT NULL, day TEXT NOT NULL, amount TEXT NOT NULL,
  payee TEXT NOT NULL, note TEXT NOT NULL, ref TEXT NOT NULL, iban TEXT NOT NULL, pending INTEGER NOT NULL,
  gone INTEGER NOT NULL DEFAULT 0, shown INTEGER NOT NULL DEFAULT 0, became TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS rows_of ON rows (source, key);
CREATE TABLE IF NOT EXISTS papers (
  digest TEXT PRIMARY KEY, source INTEGER NOT NULL, key TEXT NOT NULL, name TEXT NOT NULL,
  since TEXT NOT NULL, until TEXT NOT NULL, content BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS bills (
  id TEXT PRIMARY KEY, source INTEGER NOT NULL, name TEXT NOT NULL, pages INTEGER NOT NULL, about TEXT NOT NULL,
  content BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS links (booking TEXT PRIMARY KEY, live TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prices (currency TEXT NOT NULL, day TEXT NOT NULL, price TEXT NOT NULL,
  PRIMARY KEY (currency, day));
"""
DOCUMENTS = {"files", "folder", "mail", "bichon", "browser"}
PAYPAL = re.compile(r"votre achat aupr[eè]s|ihr einkauf bei|your purchase (?:at|from)", re.I)  # its direct debits
WEEK = 7  # how long a bank takes to be debited for a payment through PayPal
IGNORE = ""  # the user does not want this account; None: not decided yet


@dataclass
class Stored:
    """One row of the database."""

    id: str
    day: date
    amount: Decimal
    payee: str
    note: str
    ref: str
    iban: str
    pending: bool
    gone: bool = False
    shown: bool = False
    became: str = ""

    @property
    def item(self):
        return Item(self.day, self.amount, words(self.payee, self.note, self.iban), self)


@dataclass
class Report:
    """How one stream compares with what is known already."""

    provisional: int = 0
    left_out: int = 0
    difference: Decimal | None = None  # bank minus Fuffies; None: nothing to compare
    account_total: Decimal | None = None


@dataclass
class Overlay:
    live: Live
    reports: dict = field(default_factory=dict)  # (source, key) -> Report


def merge(spans, since, until):
    """Adds a stretch of days to a list of stretches; ones that touch become one."""
    out = []
    for low, high in sorted([*spans, (since, until)]):
        if out and low <= out[-1][1] + timedelta(days=1):
            out[-1] = (out[-1][0], max(out[-1][1], high))
        else:
            out.append((low, high))
    return out


class Feed:
    def __init__(self, store):
        self.store, self.version = store, 0
        with store.lock:
            store.db.executescript(SCHEMA)
            if "good" not in [column[1] for column in store.db.execute("PRAGMA table_info(sources)")]:
                store.db.execute("ALTER TABLE sources ADD COLUMN good REAL")
                store.db.execute("ALTER TABLE sources ADD COLUMN missing TEXT NOT NULL DEFAULT ''")
                store.db.execute("UPDATE sources SET good = ran WHERE state = 'ok'")
            if "became" not in [column[1] for column in store.db.execute("PRAGMA table_info(rows)")]:
                store.db.execute("ALTER TABLE rows ADD COLUMN became TEXT NOT NULL DEFAULT ''")
            if "marks" not in [column[1] for column in store.db.execute("PRAGMA table_info(streams)")]:
                store.db.execute("ALTER TABLE streams ADD COLUMN marks TEXT NOT NULL DEFAULT '{}'")
                store.db.execute("ALTER TABLE streams ADD COLUMN closed TEXT")

    def _read(self, sql, *args):
        return self.store._read(sql, *args)

    def _write(self, sql, *args):
        return self.store._write(sql, *args, numbers=False)

    # --- sources -----------------------------------------------------------

    def sources(self):
        names = ("id", "kind", "name", "config", "memory", "fixed", "state", "message", "question", "ran", "due",
                 "good", "missing")
        rows = self._read(f"SELECT {', '.join(names)} FROM sources ORDER BY id")  # noqa: S608
        out = [dict(zip(names, row, strict=True)) for row in rows]
        for s in out:
            s["config"], s["memory"] = json.loads(s["config"]), json.loads(s["memory"])
            s["question"] = json.loads(s["question"]) if s["question"] else None
        return out

    def source(self, number):
        return next((s for s in self.sources() if s["id"] == number), None)

    def add_source(self, kind, name, config, fixed=False):
        return self._write("INSERT INTO sources (kind, name, config, fixed) VALUES (?, ?, ?, ?)",
                           kind, name, json.dumps(config), int(fixed))

    def change_source(self, number, **values):
        for key in ("config", "memory", "question"):
            if values.get(key) is not None:
                values[key] = json.dumps(values[key])
        keys = ", ".join(f"{key} = ?" for key in values)  # the names come from this program only
        self._write(f"UPDATE sources SET {keys} WHERE id = ?", *values.values(), number)  # noqa: S608

    def drop_source(self, number):
        for table in ("rows", "streams", "papers", "bills"):
            self._write(f"DELETE FROM {table} WHERE source = ?", number)  # noqa: S608
        self._write("DELETE FROM sources WHERE id = ?", number)
        self.version += 1

    def assign(self, source, key, account, closed=None):
        self._write("UPDATE streams SET account = ?, closed = ? WHERE source = ? AND key = ?",
                    account, closed.isoformat() if closed else None, source, key)
        self.version += 1

    def settle(self, ledger):
        """Find the ledger account of new streams: by the same IBAN elsewhere, else by their bookings."""
        streams = self.streams()
        known = {s["key"]: s["account"] for s in streams if s["account"]}
        for s in streams:
            if s["account"] is None and not s["wallet"] and s["currency"] != BASE:
                self.assign(s["source"], s["key"], IGNORE)  # nothing to decide: only euros are shown
            elif s["account"] is None and not s["wallet"]:
                sure = known.get(s["key"]) or suggest(ledger, self.rows(s["source"], s["key"]), sure=True)
                if sure:
                    self.assign(s["source"], s["key"], sure)

    def streams(self):
        names = ("source", "key", "name", "currency", "wallet", "account", "balance", "balance_day", "spans", "seen",
                 "marks", "closed")
        rows = self._read(f"SELECT {', '.join(names)} FROM streams ORDER BY source, name")  # noqa: S608
        out = [dict(zip(names, row, strict=True)) for row in rows]
        for s in out:
            s["balance"] = Decimal(s["balance"]) if s["balance"] is not None else None
            s["balance_day"] = date.fromisoformat(s["balance_day"]) if s["balance_day"] else None
            s["spans"] = [tuple(map(date.fromisoformat, span)) for span in json.loads(s["spans"])]
            s["marks"] = {date.fromisoformat(day): Decimal(n) for day, n in json.loads(s["marks"]).items()}
            s["closed"] = date.fromisoformat(s["closed"]) if s["closed"] else None
        return out

    def newest(self):
        """The day of the last booking of each stream that has any: {(source, key): day}."""
        found = self._read("SELECT source, key, max(day) FROM rows WHERE gone = 0 GROUP BY source, key")
        return {(source, key): day for source, key, day in found}

    def rows(self, source, key):
        rows = self._read("SELECT id, day, amount, payee, note, ref, iban, pending, gone, shown, became "
                          "FROM rows WHERE source = ? AND key = ? ORDER BY day, id", source, key)
        return [Stored(r[0], date.fromisoformat(r[1]), Decimal(r[2]), *r[3:7], *map(bool, r[7:10]), r[10])
                for r in rows]

    def papers(self):
        """The statements a source got from its bank, without their content."""
        names = ("digest", "source", "key", "name", "since", "until", "size")
        rows = self._read("SELECT digest, source, key, name, since, until, length(content) FROM papers")
        return [dict(zip(names, row, strict=True)) for row in rows]

    def paper(self, digest):
        rows = self._read("SELECT name, content FROM papers WHERE digest = ?", digest)
        return rows[0] if rows else None

    def bills(self):
        """All bills without their content."""
        return [{"id": i, "name": name, "pages": pages, **json.loads(about)}
                for i, name, pages, about in self._read("SELECT id, name, pages, about FROM bills")]

    def bill(self, number):
        rows = self._read("SELECT name, content FROM bills WHERE id = ?", number)
        return rows[0] if rows else None

    # --- taking in ---------------------------------------------------------

    def take(self, source, found, today=None):
        """Store what a source found. The same report twice changes nothing."""
        today = today or date.today()
        papers = (self.source(source) or {}).get("kind") in DOCUMENTS
        for s in found.statements:
            with self.store.together():
                self._stream(source, s.key, s.name, s.currency, False, s.balance, s.balance_day)
                if papers and s.balance is not None and s.balance_day:
                    self._mark(source, s.key, s.balance_day, s.balance)
                self._rows(source, s.key, s.rows, s.since, s.until, today)
        for w in found.wallets:
            with self.store.together():
                self._stream(source, w.key, w.name, w.currency, True, w.units, None)
                self._rows(source, w.key, w.rows, min((r.day for r in w.rows), default=None), None, today)
        with self.store.together():
            for p in found.prices:
                self._write("INSERT OR REPLACE INTO prices VALUES (?, ?, ?)",
                            p.currency, p.day.isoformat(), str(p.price))
            for p in found.papers:
                self._write("INSERT OR REPLACE INTO papers VALUES (?, ?, ?, ?, ?, ?, ?)",
                            hashlib.sha256(p.content).hexdigest()[:32], source, p.key, p.name, p.since.isoformat(),
                            p.until.isoformat(), p.content)
            for b in found.bills:
                self._write("INSERT OR IGNORE INTO bills VALUES (?, ?, ?, ?, ?, ?)",
                            b.id, source, b.name, b.pages, json.dumps(b.about), b.content)
        self.version += 1

    def _stream(self, source, key, name, currency, wallet, balance, balance_day):
        self._write(
            "INSERT INTO streams (source, key, name, currency, wallet, balance, balance_day, seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (source, key) DO UPDATE SET name = excluded.name, "
            "currency = excluded.currency, balance = coalesce(excluded.balance, balance), "
            "balance_day = CASE WHEN excluded.balance IS NULL THEN balance_day ELSE excluded.balance_day END, "
            "seen = excluded.seen",
            source, key, name, currency, int(wallet), None if balance is None else str(balance),
            balance_day.isoformat() if balance_day else None, time.time())

    def _mark(self, source, key, day, balance):
        """Keeps the balance of every statement: months may be missing between two of them."""
        ((marks,),) = self._read("SELECT marks FROM streams WHERE source = ? AND key = ?", source, key)
        marks = json.loads(marks)
        if marks.get(day.isoformat()) != str(balance):
            self._write("UPDATE streams SET marks = ? WHERE source = ? AND key = ?",
                        json.dumps({**marks, day.isoformat(): str(balance)}), source, key)

    def _rows(self, source, key, listed, since, until, today):
        known = self.rows(source, key)
        places, by_ref, by_text = {}, defaultdict(list), defaultdict(list)
        for k in known:
            by_text[k.day, k.amount, k.payee, k.note].append(k)
            if k.ref:
                by_ref[k.ref, k.amount].append(k)
        for find in (lambda r: by_ref[r.ref, r.amount] if r.ref else [],
                     lambda r: [k for k in by_text[r.day, r.amount, r.payee, r.note] if not (k.ref and r.ref)]):
            taken = {id(k) for k in places.values()}
            for n, row in enumerate(listed):
                if n in places:
                    continue
                hit = next((k for k in find(row) if id(k) not in taken), None)
                if hit:
                    places[n] = hit
                    taken.add(id(hit))
        # The bank changed the text or the day, or a pending booking became final.
        rest = [Item(r.day, r.amount, words(r.payee, r.note, r.iban), n)
                for n, r in enumerate(listed) if n not in places]
        lost = [k.item for k in without(known, places.values()) if not (k.ref and since is None)]
        for one, other in pair(rest, lost):
            if not (listed[one.of].ref and other.of.ref):
                places[one.of] = other.of
        names, used = Counter(), {k.id for k in known}
        for n, r in enumerate(listed):
            if n in places:
                name = places[n].id
            else:
                base = r.ref or f"{r.day}|{r.payee}|{r.note}"
                while True:
                    text = f"{source}|{key}|{r.amount}|{base}|{names[base, r.amount]}"
                    names[base, r.amount] += 1
                    name = "live-" + hashlib.sha256(text.encode()).hexdigest()[:20]
                    if name not in used:
                        break
                used.add(name)
            self._write(
                "INSERT INTO rows (id, source, key, day, amount, payee, note, ref, iban, pending, became) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET day = excluded.day, "
                "payee = excluded.payee, note = excluded.note, ref = excluded.ref, iban = excluded.iban, "
                "pending = excluded.pending, became = excluded.became, gone = 0",
                name, source, key, r.day.isoformat(), str(r.amount), r.payee, r.note, r.ref, r.iban, int(r.pending),
                r.became)
        if since is None:
            return
        # A complete list without a booking we knew: it is gone. Its first day may be cut off.
        end, still = until or today, {k.id for k in places.values()}
        for k in known:
            if k.id not in still and not k.gone and (since < k.day <= end or k.pending):
                self._write("UPDATE rows SET gone = 1 WHERE id = ?", k.id)
        spans = next(s["spans"] for s in self.streams() if (s["source"], s["key"]) == (source, key))
        spans = [(low.isoformat(), high.isoformat()) for low, high in merge(spans, since, end)]
        self._write("UPDATE streams SET spans = ? WHERE source = ? AND key = ?", json.dumps(spans), source, key)

    # --- comparing with the ledger -----------------------------------------

    def overlay(self, ledger, today=None):
        """Bookings, wallets and prices the ledger lacks, and how well each stream agrees with it."""
        today = today or date.today()
        kinds = {s["id"]: s["kind"] for s in self.sources()}
        streams = self.streams()
        links = dict(self._read("SELECT booking, live FROM links"))
        reports, fresh, wallets, openings, ibans, unlisted, closed = {}, [], [], {}, {}, {}, {}
        accounts, coins = defaultdict(list), defaultdict(lambda: defaultdict(list))
        for s in streams:
            if s["wallet"]:
                if s["account"] in ledger.positions:
                    coins[s["account"]][s["currency"]].append(self._wallet(s, today)["days"])
                elif s["account"]:
                    wallets.append(self._wallet(s, today))
            elif s["account"] and s["currency"] == BASE:
                accounts[s["account"]].append(s)
        for account, group in accounts.items():
            group.sort(key=lambda s: (kinds.get(s["source"]) not in DOCUMENTS, s["source"]))
            shown = self._account(ledger, account, group, links, reports, ibans)
            fresh += [(account, row) for row in shown]
            if account not in ledger.positions:
                openings[account] = self._openings(group, shown, today)
                if end := max((s["closed"] for s in group if s["closed"]), default=None):
                    closed[account] = end
            elif account not in ledger.closed:
                unlisted[account] = self._unlisted(ledger, account, group, shown, kinds)
        known = {s["key"]: s["account"] for s in streams if s["account"] and not s["wallet"]}
        settled = self._settled(ledger, fresh, known, ibans)
        through, was = {}, dict(links)
        bookings = self._bookings(ledger, fresh, known, settled)
        for account, group in accounts.items():
            bookings, hidden, names, ids = self._through(ledger, account, group, bookings, links)
            for s in group:
                gone = sum(r.id in hidden for r in self.rows(s["source"], s["key"])) if hidden else 0
                reports[s["source"], s["key"]].provisional -= gone
            through |= names
            for booking, live in ids.items():
                was[booking] = " ".join(filter(None, (was.get(booking), live)))
        self._remember([row.id for _, row in fresh if not row.shown])
        latest = {}
        for currency, day, price in self._read("SELECT currency, day, price FROM prices ORDER BY day"):
            latest.setdefault(currency, []).append((day, Decimal(price)))
        live = Live(bookings=bookings, was=was, names=through, wallets=wallets, prices=latest, openings=openings,
                    closed=closed, ibans=ibans, coins=coins, unlisted={a: n for a, n in unlisted.items() if n},
                    settled={b.id for b in settled.values()})
        return Overlay(live, reports)

    def _remember(self, names):
        for name in names:
            self._write("UPDATE rows SET shown = 1 WHERE id = ?", name)

    def _wallet(self, stream, today):
        """Units at the end of each day something moved, counted back from now."""
        units, days = stream["balance"] or ZERO, []
        for row in sorted((r for r in self.rows(stream["source"], stream["key"]) if not r.gone),
                          key=lambda r: r.day, reverse=True):
            if not days or days[-1][0] != row.day.isoformat():
                days.append((row.day.isoformat(), units))
            units -= row.amount
        return {"id": f"wallet:{stream['source']}:{stream['key']}", "name": stream["name"],
                "currency": stream["currency"], "days": days[::-1] or [(today.isoformat(), units)]}

    @staticmethod
    def _openings(group, shown, today):
        """[(day, what was there beyond the bookings we know)], from every balance the bank told.

        The first one also holds before its day. A closed account has nothing left.
        """
        told = {day: n for s in group for day, n in s["marks"].items()}
        s = next((s for s in reversed(group) if s["balance"] is not None), None)
        if s is not None:
            told[s["balance_day"] or today] = s["balance"]
        if end := max((s["closed"] for s in group if s["closed"]), default=None):
            told = {**{day: n for day, n in told.items() if day < end}, end: ZERO}
        return [(day.isoformat(), n - sum((r.amount for r in shown if not r.pending and (
            r.day <= day or s is not None and s["balance_day"] is None and day == today)), ZERO))
            for day, n in sorted(told.items())]

    def _unlisted(self, ledger, account, group, shown, kinds):
        """What a connected bank's balance has beyond all bookings: some banks change it before they list the booking.

        Only if the bank was asked after the ledger was last brought up to date, else its balance is the old one.
        """
        last = max((b.day for b, _ in ledger.moves.get(account, ())), default=date.min)
        told = []
        for s in group:
            if s["balance"] is None or kinds.get(s["source"]) in DOCUMENTS:
                continue
            newest = max((r.day for r in self.rows(s["source"], s["key"]) if not r.gone), default=None)
            if newest and newest + timedelta(days=NEAR) >= last:
                told.append((s["balance_day"] or date.fromtimestamp(s["seen"]), s["seen"], s))
        if not told:
            return ZERO
        s = max(told, key=lambda t: t[:2])[2]
        end = s["balance_day"] or date.max
        booked = sum((r.amount for r in shown if not r.pending and r.day <= end), ZERO)
        gap = s["balance"] - booked - sum((n for b, n in ledger.moves.get(account, ()) if b.day <= end), ZERO)
        waiting = sum((r.amount for r in shown if r.pending), ZERO)
        return ZERO if gap == waiting else gap  # that bank counts pending ones already

    def _account(self, ledger, account, group, links, reports, ibans):
        """Rows of one account that no better list has."""
        moves = ledger.moves.get(account, [])
        by_id = {b.id: (b, number) for b, number in moves}
        last = max((b.day for b, _ in moves), default=None)
        items = [Item(b.day, number, words(b.payee, b.note), b) for b, number in moves]
        shown, covered = [], []  # rows on top of the ledger; days that documents cover completely
        ledger_total = sum((n for _, n in moves), ZERO)
        for s in group:
            rows = [r for r in self.rows(s["source"], s["key"]) if not r.gone]
            same = []  # (row, ledger booking or shown row)
            back = {live: booking for booking, live in links.items()}
            for r in rows:
                booking = by_id.get(back.get(r.id))
                if booking and booking[1] == r.amount:
                    same.append((r, booking[0]))
            better = items + [x.item for x in shown]

            def match(days, same=same, rows=rows, better=better):
                free = [r.item for r in without(rows, [r for r, _ in same])]
                taken = {id(o) for _, o in same}
                return [(a.of, b.of) for a, b in pair(free, [i for i in better if id(i.of) not in taken], days)]

            same += match(NEAR)
            doubtful = match(WIDE)
            open_ = without(rows, [r for r, _ in same + doubtful])
            # A better list goes past that day and does not have it.
            left = [r for r in open_ if (last and r.day < last - timedelta(days=NEAR))
                    or any(low < r.day < high - timedelta(days=NEAR) for low, high in covered)]
            fresh = without(open_, left)

            def gap(extra, s=s, fresh=fresh, shown=tuple(shown)):
                """The bank's balance minus ours, with these rows on top."""
                if s["balance"] is None or account not in ledger.positions or account in ledger.closed:
                    return None
                end = s["balance_day"] or date.max
                ours = sum((n for b, n in moves if b.day <= end), ZERO) if s["balance_day"] else ledger_total
                ours += sum((r.amount for r in {id(r): r for r in [*shown, *fresh, *extra]}.values()
                             if r.day <= end and not r.pending), ZERO)
                return s["balance"] - ours

            # The same amount some days away: one booking with two dates, or two bookings? The balance knows.
            split = []
            if doubtful and gap([]):
                split = next((some for some in ([[r] for r, _ in doubtful] + [[r for r, _ in doubtful]])
                              if gap(some) == 0), [])
            if left and gap(split):
                split += next((some for some in ([[r] for r in left] + [left]) if gap(split + some) == 0), [])
            reports[s["source"], s["key"]] = Report(
                len(fresh) + len(split), len(without(left, split)), gap(split), ledger_total)
            for r, other in same + [(r, o) for r, o in doubtful if not any(r is x for x in split)]:
                if isinstance(other, Booking) and r.iban:
                    ibans[other.id] = r.iban
                if isinstance(other, Booking) and r.shown and links.get(other.id) != r.id:
                    links[other.id] = r.id
                    self._write("INSERT OR REPLACE INTO links VALUES (?, ?)", other.id, r.id)
            shown += fresh + split
            if s["spans"] and len(group) > 1:
                covered += s["spans"]
        return shown

    # --- making bookings ---------------------------------------------------

    @staticmethod
    def _settled(ledger, fresh, known, ibans):
        """{row id: ledger booking} of transfers whose other side the ledger still waits for.

        An IBAN has to say so, or a name: the same amount alone proves nothing.
        """
        waiting = defaultdict(list)
        for b in ledger.bookings:
            if b.kind == "unmatched" and len(b.effect) == 1:
                (account, amount), = b.effect.items()
                waiting[amount].append((b, account))
        out, used = {}, set()
        for account, row in fresh:
            near = [(abs((b.day - row.day).days), b.id, b) for b, a in waiting.get(-row.amount, ())
                    if a != account and b.id not in used and abs((b.day - row.day).days) <= NEAR
                    and (known.get(b.iban or ibans.get(b.id)) == account or known.get(row.iban) == a)]
            if near:
                out[row.id] = min(near)[2]
                used.add(out[row.id].id)
        # A service like PayPal is paid from a bank a few days later, and only the text says so.
        bought = defaultdict(list)
        for b in ledger.bookings:
            if b.kind == "expense" and len(b.effect) == 1:
                (account, amount), = b.effect.items()
                bought[account, amount].append(b)
        for account, row in sorted(fresh, key=lambda f: f[1].day):
            if row.id in out or not (told := words(row.payee, row.note)):
                continue
            if PAYPAL.search(f"{row.payee} {row.note}"):
                told |= {"paypal"}
            near = []
            for b, a in waiting.get(-row.amount, ()):
                late = (row.day - b.day).days
                if a == account or b.id in used or not -1 <= late <= WEEK:
                    continue
                shops = [x for x in bought[a, row.amount] if abs((x.day - b.day).days) <= 1]
                if words(a.partition(":")[2]) & told or any(words(x.payee) & told for x in shops):
                    near.append((abs(late), b.id, b))
            if near:
                out[row.id] = min(near)[2]
                used.add(out[row.id].id)
        return out

    def _bookings(self, ledger, fresh, known, settled):
        """Rows as bookings; two sides of one transfer become one."""
        usual, own = habits(ledger), own_names(ledger)
        out, used = [], set()

        def mine(row):
            return row.became == OWN or payee_key(row.payee) in own

        for account, row in fresh:
            if id(row) in used:
                continue
            if row.id in settled:
                used.add(id(row))
                out.append(self._arrived(account, row, settled[row.id]))
                continue
            other = known.get(row.iban)
            if other is None or other == account:
                twin = None
                other = None
            else:
                twin = next((r for a, r in fresh if a == other and id(r) not in used and r.id not in settled
                             and r.amount == -row.amount
                             and abs((r.day - row.day).days) <= NEAR and r is not row), None)
            if other is None:
                # The other bank gives no IBAN, but its row names this account.
                twin_of = next(((a, r) for a, r in fresh if a != account and id(r) not in used and r.id not in settled
                                and r.amount == -row.amount and abs((r.day - row.day).days) <= NEAR
                                and known.get(r.iban) == account), None)
                if twin_of is None and mine(row):
                    # Neither side gives an IBAN, but both name the user.
                    twin_of = next(((a, r) for a, r in fresh if a != account and id(r) not in used
                                    and r.id not in settled and r.amount == -row.amount and mine(r)
                                    and abs((r.day - row.day).days) <= NEAR), None)
                if twin_of:
                    other, twin = twin_of
            used.add(id(row))
            if twin is not None:
                used.add(id(twin))
            out.append(self._booking(account, row, other, twin, usual, own, ledger))
        return out

    def _through(self, ledger, account, group, bookings, links):
        """Purchases through an account like PayPal, which takes in what it pays on the same day.

        The bank that was debited has them already. Its booking is the purchase, and gets the shop's name if it
        has none. Returns (bookings, hidden ids, {booking: payee}, {booking: id of the row it stands for}).
        """
        every = [r for s in group for r in self.rows(s["source"], s["key"]) if not r.gone]
        ins, outs = [r for r in every if r.amount > 0], [r for r in every if r.amount < 0]
        both = pair([Item(r.day, -r.amount, words(r.payee, r.note), r) for r in ins], [r.item for r in outs], 1)
        nothing = bookings, set(), {}, {}
        if len(both) < 4 or len(both) < .8 * len(ins):
            return nothing  # an ordinary account
        here = {b.id: b for b in bookings if list(b.effect) == [account] and b.kind in ("expense", "income")}
        moves = [(plus.of, minus.of) for plus, minus in both if plus.of.id in here and minus.of.id in here]
        banks = [b for b in [*ledger.bookings, *bookings]
                 if b.kind in ("expense", "income") and len(b.effect) == 1 and account not in b.effect]
        foreign = self._foreign(group)
        service = words(account.partition(":")[2])
        wanted = []
        for plus, minus in moves:
            back = plus.payee and not minus.payee  # a refund that went on to the bank
            row = plus if back else minus
            payee = row.payee or foreign.get(row.day, "")
            wanted.append(Item(row.day, row.amount, words(payee) | service, (plus, minus, row, payee)))
        found = pair(wanted, [Item(b.day, next(iter(b.effect.values())), words(b.payee, b.note), b) for b in banks],
                     WEEK)
        # The same amount once proves little, unless that bank is known to pay for this account.
        payers = {next(iter(bank.of.effect)) for one, bank in found if one.words & bank.words}
        payers |= {a for b in ledger.bookings if len(b.effect) == 2 and account in b.effect for a in b.effect}
        payers |= {a for a, n in Counter(next(iter(bank.of.effect)) for _, bank in found).items() if n > 2}
        # Refunds are rare and may go to a card that pays nothing else. One of that amount alone will be it.
        incomes = Counter(b.amount for b in banks if b.kind == "income" and any(
            row is plus and b.amount == row.amount and abs((b.day - row.day).days) <= WEEK
            for plus, _, row, _ in (w.of for w in wanted)))
        hidden, names, ids = set(), {}, {}
        for one, bank in found:
            (plus, minus, row, payee), booking = one.of, bank.of
            alone = row is plus and incomes[booking.amount] == 1
            if next(iter(booking.effect)) not in payers and not alone:
                continue
            hidden |= {plus.id, minus.id}
            ids[booking.id] = row.id
            if payee and not words(payee) & words(booking.payee) and (
                    not booking.payee or service & words(booking.payee)):
                names[booking.id] = payee
        # Money without a sender comes from a bank and is on its way, no income.
        out, funds = [], {i for i, b in here.items() if b.amount > 0 and not b.payee}
        for b in bookings:
            if b.id in funds:
                b = replace(b, kind="unmatched", own=True, splits=[])
            elif b.id in here and not b.payee and b.amount < 0 and foreign.get(b.day):
                b = replace(b, payee=foreign[b.day])
            if b.id not in hidden:
                out.append(b)
        return out, hidden, names, ids

    def _foreign(self, group):
        """{day: payee} of payments in other currencies: in euros there is only the conversion, without a name."""
        named = defaultdict(set)
        for s in self.streams():
            if s["currency"] != BASE and not s["wallet"] and any(s["source"] == g["source"] for g in group):
                for r in self.rows(s["source"], s["key"]):
                    if r.amount < 0 and r.payee and not r.gone:
                        named[r.day].add(r.payee)
        return {day: next(iter(payees)) for day, payees in named.items() if len(payees) == 1}

    @staticmethod
    def _arrived(account, row, first):
        """The other side of a booking the ledger has. Its account already counts there, so only this one moves."""
        (other, amount), = first.effect.items()
        shared, theirs = is_shared(account), is_shared(other)
        own = amount if shared else row.amount
        return replace(first, kind="transfer" if shared == theirs else "shared", splits=[],
                       amount=abs(row.amount) if shared == theirs else own, shared=shared and theirs,
                       accounts=[account, other] if row.amount < 0 else [other, account], pending=True,
                       effect={account: row.amount}, id=row.id, order=10**9,
                       was=" ".join(filter(None, (first.id, first.was))))

    @staticmethod
    def _booking(account, row, other, twin, usual, own, ledger):
        shared, order = is_shared(account), 10**9
        common = {"id": row.id, "day": row.day, "payee": row.payee, "note": row.note, "order": order, "pending": True,
                  "iban": row.iban}
        effect = {account: row.amount, **({other: twin.amount} if twin is not None else {})}
        if other is not None:
            sides = [account, other] if row.amount < 0 else [other, account]
            if is_shared(other) != shared:
                own = row.amount if not shared else -row.amount
                return Booking(kind="shared", amount=own, shared=False, accounts=sides, effect=effect, **common)
            return Booking(kind="transfer", amount=abs(row.amount), shared=shared, accounts=sides, effect=effect,
                           **common)
        if row.became and row.became != OWN:  # a purchase of shares or coins, or a sale: no spending and no income
            # The worth of coins follows their wallet, so only shares move here.
            held = [a for a, position in ledger.positions.items()
                    if row.became in position and a not in ledger.closed]
            if len(held) == 1 and is_shared(held[0]) == shared:
                effect[held[0]] = -row.amount
            _, coin, units = [*row.became.split(" "), "", ""][:3]
            return Booking(kind="invest", amount=row.amount, shared=shared, accounts=[account, *held[:1]],
                           effect=effect, units={coin: Decimal(units)} if units else {}, **common)
        if row.became == OWN or payee_key(row.payee) in own:
            return Booking(kind="unmatched", own=True, amount=row.amount, shared=shared, accounts=[account],
                           effect=effect, **common)
        kind = "income" if row.amount > 0 else "expense"
        category = usual.get((kind, shared, payee_key(row.payee)), UNCATEGORISED)
        return Booking(kind=kind, amount=row.amount, shared=shared, accounts=[account], effect=effect,
                       splits=[Split(kind, shared, category, abs(row.amount))], **common)


def habits(ledger):
    """The category a payee always had lately: (kind, shared, payee) -> category."""
    lately = defaultdict(list)
    for b in reversed(ledger.bookings):
        key = payee_key(b.payee)
        if key and b.kind in ("expense", "income") and len(b.splits) == 1:
            seen = lately[b.kind, b.shared, key]
            if len(seen) < 5:
                seen.append(b.splits[0].category)
    return {k: names[0] for k, names in lately.items() if len(set(names)) == 1 and names[0] != UNCATEGORISED}


def own_names(ledger):
    """Payees that are the user: what they pay or get is nearly always a transfer between two known accounts."""
    lately = defaultdict(list)
    for b in reversed(ledger.bookings):
        key = payee_key(b.payee)
        if key and len(lately[key]) < 10:
            lately[key].append(b.kind in ("transfer", "shared"))
    return {key for key, moved in lately.items() if len(moved) > 2 and sum(moved) >= .8 * len(moved)}


def suggest(ledger, rows, sure=False):
    """The ledger account whose bookings these rows are, if one clearly is."""
    if len(rows) < (12 if sure else 4):
        return None
    items, best = [r.item for r in rows], []
    for account, moves in ledger.moves.items():
        hits = len(pair(items, [Item(b.day, n, words(b.payee, b.note), b) for b, n in moves]))
        best.append((hits / len(items), account))
    best.sort(reverse=True)
    if best and best[0][0] >= (.8 if sure else .5) and (len(best) == 1 or best[1][0] < best[0][0] / 2):
        return best[0][1]
    return None
