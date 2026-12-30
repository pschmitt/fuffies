"""Files the user drops in: kept in a folder until something has read them."""

import json
import os
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path

KINDS = {".pdf", ".csv", ".xml", ".sta", ".mt940", ".txt", ".ofx", ".qif", ".zip", ".json"}
LARGEST = 25 * 1024 * 1024


class Inbox:
    def __init__(self, folder):
        self.folder = Path(folder) if folder else None

    @property
    def done(self):
        return self.folder / "done"

    def add(self, name, content):
        """Store one file, never over another one. Returns the name it got."""
        name = re.sub(r"[^\w.\- ]+", "_", Path(name.replace("\\", "/")).name).strip(". ")[-100:]
        if Path(name).suffix.lower() not in KINDS:
            raise ValueError(f"only {', '.join(sorted(k[1:].upper() for k in KINDS))} files")
        if not content:
            raise ValueError("the file is empty")
        if name.lower().endswith(".pdf") and not content.startswith(b"%PDF"):
            raise ValueError("this is not a PDF")
        final = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{secrets.token_hex(3)}-{name}"
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        part = self.folder / f".{final}"
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
            handle.write(content)
        part.rename(self.folder / final)
        return final

    def waiting(self):
        if not self.folder or not self.folder.is_dir():
            return []
        return sorted(f for f in self.folder.iterdir() if f.is_file() and not f.name.startswith("."))

    def finish(self, file, state, message, **more):
        """Move a file that was read to done/, with a note of what came out."""
        self.done.mkdir(mode=0o700, exist_ok=True)
        note = self.done / f"{file.name}.json"
        with os.fdopen(os.open(note, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
            json.dump({"state": state, "message": message, **more}, handle)
        file.rename(self.done / file.name)

    def list(self, count=20):
        def show(name, **more):
            stamp, _, rest = name.partition("-")
            return {"id": name, "name": rest[7:] if re.match(r"[0-9a-f]{6}-", rest) else rest, "added": stamp, **more}
        rows = [show(f.name, state="waiting", message="") for f in self.waiting()]
        if self.folder and self.done.is_dir():
            for note in sorted(self.done.glob("*.json"), reverse=True)[:count]:
                try:
                    rows.append(show(note.name.removesuffix(".json"), **json.loads(note.read_text())))
                except ValueError:
                    continue
        return sorted(rows, key=lambda r: r["added"], reverse=True)[:count]
