"""Watches a folder for bank documents. It only ever reads there.

The app puts the AI for PDF files, if one is set up, into the config as `reader`.
"""

import fnmatch
import logging
import os
import stat
import threading
import time
from datetime import date
from pathlib import Path

from ..documents import LARGEST, NO_READER, Shelf
from ..inbox import KINDS
from . import Failed, Field, Found, Source

log = logging.getLogger("fuffies")
SETTLED = 5  # seconds a file must be left alone before it counts as complete
SCAN = 300  # seconds between two scans; folders on a network send no events
PDFS = 15  # read by the AI in one run, the rest follows in the next
LONG = 300  # seconds after which a run starts no other PDF: what was read is only kept at its end


class Folder(Source):
    kind = "folder"
    title = "Watched folder"
    about = "Imports statements from a folder: CSV, CAMT, MT940, OFX, QIF, PDF and ZIP."
    every = 15
    fields = (
        Field("path", "Folder", hint="Path on the server. The files are never changed."),
        Field("pattern", "File name pattern", needed=False, hint="For example *.csv, *.pdf. Leave empty for all."),
        Field("deep", "Subfolders", kind="choice", choices=(("yes", "Include"), ("no", "Ignore")),
              needed=False, default="yes"),
    )

    def fetch(self, since: date, answer: str | None = None) -> Found:
        """Every statement the folder ever had. A file is read once, and again only when it changes."""
        root = Path(self.config["path"])
        try:
            # The newest first: a statement of today does not wait until the AI has been through old files.
            names = sorted(self._files(root), key=lambda found: -found[1].st_mtime_ns)
        except OSError:
            raise Failed("Cannot read the folder. Check that it exists and that Fuffies has access.") from None
        shelf, ai = Shelf(self.memory), self.config.get("reader")
        files, seen, problems, new, pdfs, later = self.memory.setdefault("files", {}), {}, [], 0, 0, 0
        away, began = "", time.monotonic()
        for name, info in names:
            mark = [info.st_size, info.st_mtime_ns]
            known = files.get(name)
            if known and known[:2] == mark and known[2] and shelf.has(known[2], ai):
                seen[name] = known
                continue
            seen[name] = [*mark, ""]  # seen, not read
            age = time.time() - info.st_mtime
            # A clock that is ahead: the file is complete when it looks the same twice.
            if 0 <= age < SETTLED or (age < 0 and (known or [])[:2] != mark):
                later += 1
                continue
            if info.st_size > LARGEST:
                if not known or known[:2] != mark:
                    problems.append((name, "it is larger than 25 MB"))
                continue
            try:
                content = self._content(root / name)
            except OSError:
                if not known or known[:2] != mark:
                    problems.append((name, "it cannot be opened"))
                continue
            if len(content) != info.st_size:
                later += 1  # it grows while we read
                continue
            digest = shelf.digest(content)
            if not shelf.has(digest, ai):
                if content.startswith(b"%PDF") and ai:
                    if pdfs == PDFS or away or (pdfs and time.monotonic() - began > LONG):
                        later += 1
                        continue
                    pdfs += 1
                waited = digest in shelf.kept
                try:
                    problem = shelf.add(digest, name, content, ai)
                except Failed as error:
                    away, later = str(error), later + 1
                    continue
                new += 1
                if problem and not waited:
                    problems.append((name, problem))
            seen[name] = [*mark, digest]
        self.memory["files"] = seen
        # What the AI has not read yet goes on at once, but nobody hurries an AI that is away.
        return Found(statements=shelf.statements(), note=self._note(problems, later, away),
                     soon=.5 if pdfs and later and not away else None)

    @staticmethod
    def _note(problems, later, away):
        out = []
        unread = [p for p in problems if p[1] == NO_READER]  # expected, not worth a name
        problems = [p for p in problems if p[1] != NO_READER]
        if problems:
            name, why = problems[0]
            others = len(problems) - 1
            out.append(f"{Path(name).name} could not be read: {why}."
                       + (f" {others} more file{'s' if others > 1 else ''} could not be read." if others else ""))
        if unread:
            out.append(f"{len(unread)} PDF file{'s' if len(unread) > 1 else ''} skipped: {NO_READER}.")
        if away:
            out.append(f"{later} file{'s are' if later > 1 else ' is'} waiting: {away}.")
        elif later:
            out.append(f"{later} more file{'s' if later > 1 else ''} will be read at the next update.")
        return " ".join(out)

    def _files(self, root):
        """(path below the folder, its state) of every file that could be a document. Links are left out."""
        patterns = [p.strip().lower() for p in (self.config.get("pattern") or "").replace(";", ",").split(",")]
        patterns = [p for p in patterns if p]
        os.listdir(root)  # raises if the folder is not there; os.walk would say nothing
        for folder, inside, names in os.walk(root):
            inside[:] = sorted(d for d in inside if not d.startswith(".")) if self.config.get("deep") != "no" else []
            for name in sorted(names):
                path = Path(folder, name)
                if (name.startswith((".", "~$")) or path.suffix.lower() not in KINDS
                        or (patterns and not any(fnmatch.fnmatch(name.lower(), p) for p in patterns))):
                    continue
                try:
                    info = path.lstat()
                except OSError:
                    continue  # it went away
                if stat.S_ISREG(info.st_mode) and info.st_size:
                    yield path.relative_to(root).as_posix(), info

    @staticmethod
    def _content(path):
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
            return handle.read(LARGEST + 1)


def watch(paths, callback, stop=None, *, scan=SCAN, settle=SETTLED + 1):
    """Calls `callback(path)` when something changed below a path, and for every path once per `scan` seconds.

    Runs until `stop` (a threading.Event) is set, so it needs a thread of its own.
    Files that are written slowly cause one call, `settle` seconds after the last change.
    """
    paths, stop = [str(p) for p in paths], stop or threading.Event()
    changed, scanned = {}, time.monotonic()  # path -> time of its last event

    def due():
        nonlocal scanned
        now = time.monotonic()
        ready = [p for p, last in changed.items() if now - last >= settle]
        if now - scanned >= scan:
            ready, scanned = list(paths), now
        for path in ready:
            changed.pop(path, None)
            try:
                callback(path)
            except Exception:
                log.exception("could not look into a watched folder")

    def note(names):
        for name in names:
            for path in paths:
                if name == path or name.startswith(path.rstrip("/") + "/"):
                    changed[path] = time.monotonic()

    while not stop.is_set():
        there = [p for p in paths if os.path.isdir(p)]
        try:
            from watchfiles import watch as events
            if not there:
                raise OSError("nothing to watch yet")
            for change in events(*there, watch_filter=None, stop_event=stop, rust_timeout=min(1000, int(scan * 1000)),
                                 yield_on_timeout=True, raise_interrupt=False):
                note(name for _, name in change)
                due()
                if [p for p in paths if os.path.isdir(p)] != there:
                    changed.update({p: time.monotonic() - settle for p in paths if p not in there and os.path.isdir(p)})
                    break  # a folder came or went
        except (ImportError, OSError, RuntimeError):
            # No events here (no package, too many watches, a folder that is away): the scan has to do.
            stop.wait(min(scan, 30))
            due()
