"""Runs the sources when they are due, and reads files people add."""

import asyncio
import importlib
import logging
import os
import threading
import time
import tomllib
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs

from starlette.concurrency import run_in_threadpool

from .ledger import BASE
from .sources import Failed, NeedsYou
from .vault import Entry, Vault, entry_of

log = logging.getLogger("fuffies")
# Addresses of sources can hold account numbers: they stay out of the log.
logging.getLogger("httpx").setLevel(logging.WARNING)
KINDS = {"fints": "FinTS", "enablebanking": "EnableBanking", "homeassistant": "HomeAssistant", "folder": "Folder",
         "mail": "Mail", "bichon": "Bichon", "bills": "Bills", "browser": "Browser", "woob": "Woob",
         "bitcoin": "Bitcoin", "monero": "Monero", "coinbase": "Coinbase", "prices": "Prices"}
BACK = timedelta(days=400)  # how far a source should look back
FILES = "files"
PATIENCE = 6 * 3600  # banks are often away for some hours at night: seconds without a good run before it is a trouble


def kinds():
    """The sources this installation has the modules for."""
    out = {}
    for name, title in KINDS.items():
        try:
            out[name] = getattr(importlib.import_module(f"fuffies.sources.{name}"), title)
        except ImportError as error:
            log.info("no source %s: %s", name, error)
    return out


def value_of(value):
    """A value of the configuration file: itself, or the content of a file."""
    if isinstance(value, dict) and set(value) == {"file"}:
        path = os.path.expandvars(value["file"])
        return Path(path).read_text(encoding="utf-8").strip()
    if entry := entry_of(value):
        return entry  # read when the source runs
    return "\n".join(map(str, value)) if isinstance(value, list) else value


class Runner:
    def __init__(self, feed, state, inbox, settings=None, address=None):
        self.feed, self.state, self.inbox, self.address = feed, state, inbox, address
        self.kinds, self.busy, self.wake = kinds(), set(), asyncio.Event()
        self.declared, self.reader, self.vault = {}, None, None
        self.watched, self.stop = (), None
        if settings:
            self.declare(tomllib.loads(Path(settings).read_text(encoding="utf-8")))
        self.files = next((s["id"] for s in feed.sources() if s["kind"] == FILES), None)
        if self.files is None:
            self.files = feed.add_source(FILES, "Uploaded files", {}, fixed=True)
        feed.change_source(self.files, state="ok", name="Uploaded files")

    def declare(self, settings):
        """Sources of the configuration file. Their secrets stay out of the database."""
        if settings.get("ai"):
            from .ai import Reader
            self.reader = Reader(**{k: value_of(v) for k, v in settings["ai"].items()})
        if settings.get("vault"):
            self.vault = Vault(**settings["vault"])
        known = {(s["kind"], s["name"]): s for s in self.feed.sources() if s["fixed"] and s["kind"] != FILES}
        for entry in settings.get("source", ()):
            kind, name = entry.pop("kind"), entry.pop("name")
            accounts = entry.pop("accounts", {})
            old = known.pop((kind, name), None)
            number = old["id"] if old else self.feed.add_source(kind, name, {}, fixed=True)
            self.declared[number] = ({k: value_of(v) for k, v in entry.items()}, accounts)
            if old is None or not getattr(self.kinds.get(kind), "rare", False):
                self.feed.change_source(number, due=0)
        for gone in known.values():
            self.feed.drop_source(gone["id"])

    def config_of(self, source):
        config = dict(self.declared[source["id"]][0] if source["id"] in self.declared else source["config"])
        if self.address:
            config["redirect_url"] = f"{self.address}/connect"
        if source["kind"] in ("folder", "mail", "bichon"):
            config["reader"] = self.reader
        if source["kind"] == "bills":
            config["payments"] = self.state.views.payments if self.state.views else []
        if source["kind"] == "prices":
            coins = {s["currency"] for s in self.feed.streams() if s["wallet"]}
            held = {c for positions in self.state.ledger.positions.values() for c in positions}
            config["currencies"] = sorted((coins | held) - {BASE})
            config["first"] = self.state.ledger.since
        return config

    async def loop(self):
        while True:
            try:
                await self.read_files()
                self.watch()
                for source in self.feed.sources():
                    if source["kind"] in self.kinds and source["state"] != "asks" and source["due"] <= time.time():
                        self.start(source["id"])
            except Exception:
                log.exception("the sources")
            try:
                await asyncio.wait_for(self.wake.wait(), 15)
            except TimeoutError:
                pass
            self.wake.clear()

    def watch(self):
        """Follow the inbox and every watched folder, so a new file is read at once."""
        paths = {str(self.config_of(s)["path"]): s["id"] for s in self.feed.sources() if s["kind"] == "folder"}
        if self.inbox.folder and self.inbox.folder.is_dir():
            paths[str(self.inbox.folder)] = self.files
        if self.watched == paths:
            return
        self.close()
        self.watched, self.stop, loop = paths, threading.Event(), asyncio.get_running_loop()

        def changed(path):
            if paths[path] != self.files:
                self.feed.change_source(paths[path], due=0)
            loop.call_soon_threadsafe(self.wake.set)

        if paths:
            from .sources.folder import watch
            threading.Thread(target=watch, args=(list(paths), changed, self.stop), daemon=True, name="folders").start()

    def close(self):
        if self.stop:
            self.stop.set()

    def start(self, number, answer=None):
        if number not in self.busy:
            self.busy.add(number)
            task = asyncio.create_task(self.run(number, answer))
            task.add_done_callback(lambda _: self.busy.discard(number))

    async def run(self, number, answer=None):
        source = self.feed.source(number)
        kind = self.kinds[source["kind"]]
        # Until it ends well this run counts as tried, so a crash does not repeat at once.
        self.feed.change_source(number, ran=time.time(), due=time.time() + kind.every * 60)
        memory = source["memory"]
        try:
            alone = any(isinstance(v, Entry) and v.field == "totp" for v in self.config_of(source).values())
            if (answer is None and source["fixed"] and source["good"] is None and getattr(kind, "rare", False)
                    and not alone):
                # Nobody may be there right after an installation, and banks want one at the first sign-in.
                raise NeedsYou(f"{source['name']} is ready for its first sign-in. The bank may ask for a code or an "
                               "approval, so have your phone at hand.", kind="first")
            config = self.config_of(source)
            if any(isinstance(value, Entry) for value in config.values()):
                if not self.vault:
                    raise Failed("This source takes its login from rbw, but no vault is set up.")
                config = await run_in_threadpool(self.vault.fill, config)
            worker = kind(config, memory)
            found = await run_in_threadpool(worker.fetch, date.today() - BACK, answer)
            await run_in_threadpool(self.take, number, found)
            good = {} if found.missing else {"good": time.time()}
            if found.soon:
                good["due"] = time.time() + found.soon * 60
            self.feed.change_source(number, state="ok", message=found.note, missing=found.missing, question=None,
                                    memory=memory, **good)
        except NeedsYou as need:
            question = {"text": need.question, "kind": need.kind, "link": need.link}
            self.feed.change_source(number, state="asks", message="", question=question, memory=memory)
        except Failed as error:
            when = {"due": time.time() + error.soon * 60} if error.soon else {}
            self.feed.change_source(number, state="failed", message=str(error), question=None, memory=memory, **when)
        except Exception as error:
            # Only the kind of error: its text may hold an address or an answer of the bank.
            log.error("source %s failed: %s", source["kind"], type(error).__name__, exc_info=log.isEnabledFor(10))
            self.feed.change_source(number, state="failed", question=None, memory=memory,
                                    message=f"Update failed ({type(error).__name__}).")

    def take(self, number, found):
        self.feed.take(number, found)
        for key, account in self.declared.get(number, ({}, {}))[1].items():
            self.feed.assign(number, key, account)
        named = {s.key: s.account for s in [*found.statements, *found.wallets] if s.account}
        for s in self.feed.streams():
            if s["wallet"] and s["account"] == s["key"]:
                s["account"] = None if s["key"] in named else s["key"]  # named later than first seen
            if s["source"] == number and s["account"] is None and s["key"] in named:
                self.feed.assign(number, s["key"], named[s["key"]])
            # A wallet the user added is one they want to see.
            elif s["wallet"] and s["account"] is None:
                self.feed.assign(s["source"], s["key"], s["key"])
                for prices in (p for p in self.feed.sources() if p["kind"] == "prices"):
                    self.feed.change_source(prices["id"], due=0)  # its coin may be a new one
        self.feed.settle(self.state.ledger)

    def answer_link(self, query):
        """A bank sent the user back: which source asked for it? The `state` tells."""
        given = parse_qs(query).get("state", [None])[0]
        for s in self.feed.sources():
            if given and given in s["memory"].get("states", ()):
                self.start(s["id"], query)
                return s["id"]
        return None

    async def read_files(self):
        from .documents import read
        for file in await run_in_threadpool(self.inbox.waiting):
            try:
                found = await run_in_threadpool(lambda f=file: read(f.name, f.read_bytes(), self.reader))
                await run_in_threadpool(self.take, self.files, found)
                count = sum(len(s.rows) for s in found.statements)
                state, message = "done", f"{count} transaction{'' if count == 1 else 's'} imported"
            except Failed as error:
                if getattr(error, "again", False):  # the AI was away: later
                    continue
                state, message = "failed", str(error)
            except Exception as error:
                log.error("reading a file failed: %s", type(error).__name__)
                state, message = "failed", "This file could not be read."
            await run_in_threadpool(self.inbox.finish, file, state, message)

    # --- for the interface -------------------------------------------------

    def troubles(self, now=None):
        """The sources that need the user, or that brought nothing for longer than a bank is usually away."""
        now, out = now or time.time(), []
        for s in self.feed.sources():
            kind = self.kinds.get(s["kind"])
            if kind is None or s["kind"] == FILES:
                continue
            text, every = None, kind.every * 60
            if s["state"] == "asks":
                text = s["question"]["text"]
            elif s["state"] == "failed" or s["missing"]:
                if s["good"] is None or now - s["good"] >= max(PATIENCE, every):
                    text = s["message"] if s["state"] == "failed" else s["missing"]
            elif s["ran"] and now - s["ran"] >= PATIENCE + 2 * every:
                text = "Updates have stopped."
            if text:
                out.append({"id": s["id"], "name": s["name"], "text": text, "asks": s["state"] == "asks",
                            "first": s["state"] == "asks" and s["question"]["kind"] == "first", "since": s["good"]})
        return out

    def describe(self, reports):
        """Everything the screen shows. Secrets are never part of it."""
        newest = self.feed.newest()
        # An account that never held anything is not worth a question.
        streams = [s for s in self.feed.streams() if s["account"] is not None or s["wallet"] or s["balance"]
                   or (s["source"], s["key"]) in newest]
        money = lambda v: None if v is None else float(v)  # noqa: E731
        out = []
        for s in self.feed.sources():
            kind = self.kinds.get(s["kind"])
            fields = kind.fields if kind else ()
            open_values = {f.name: s["config"].get(f.name, "") for f in fields if f.kind != "secret"}
            out.append({
                **{k: s[k] for k in ("id", "kind", "name", "state", "message", "question", "ran")},
                "fixed": bool(s["fixed"]), "busy": s["id"] in self.busy,
                # The bank behind a source that can reach several.
                "bank": next((dict(f.choices).get(s["config"].get(f.name)) for f in fields if f.name == "bank"), None),
                "renews": bool(s["memory"].get("session")), "config": {} if s["fixed"] else open_values,
                "streams": [{
                    "key": t["key"], "last": newest.get((s["id"], t["key"])),
                    # Files read by an older version have no better name.
                    "name": t["key"].removeprefix("file:")[:60] if t["name"] == "Account" else t["name"],
                    "account": t["account"], "wallet": bool(t["wallet"]),
                    "currency": t["currency"], "balance": money(t["balance"]),
                    "balanceDay": t["balance_day"].isoformat() if t["balance_day"] else None,
                    "closed": t["closed"].isoformat() if t["closed"] else None,
                    "provisional": r.provisional if r else 0, "leftOut": r.left_out if r else 0,
                    "difference": money(r.difference) if r else None}
                    for t in streams if t["source"] == s["id"] for r in [reports.get((s["id"], t["key"]))]]})
        return {"sources": out, "kinds": [{
            "kind": name, "title": k.title, "about": k.about, "site": k.site,
            "fields": [{"name": f.name, "label": f.label, "kind": f.kind, "hint": f.hint, "needed": f.needed,
                        "choices": f.choices, "default": f.default} for f in k.fields]}
            for name, k in self.kinds.items()]}
