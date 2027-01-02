"""Statements attached to emails in a Bichon archive (https://github.com/rustmailer/bichon).

The archive is only read. It holds the mail of whole mailboxes, so only files of
the senders the user names are looked at. The app puts the AI for PDF files, if
one is set up, into the config as `reader`.
"""

import re
from datetime import UTC, date, datetime, time
from urllib.parse import quote

import httpx

from ..documents import LARGEST, Shelf
from . import Failed, Field, Found, Source
from .mail import MAILS, note_of, read_files, senders

PAGE = 100


class Bichon(Source):
    kind = "bichon"
    title = "Email archive (Bichon)"
    about = "Imports statements attached to emails in your Bichon archive."
    every = 30
    fields = (
        Field("url", "Address", hint="For example https://bichon.example.com"),
        Field("token", "API token", kind="secret", hint="Use a token of a user with read and download access only."),
        Field("senders", "Only from", hint="Email addresses or parts of them, separated by commas. "
                                           "Other emails are never opened."),
    )
    transport = None  # for the tests

    def _address(self):
        if not re.match(r"https?://[^/\s]", self.config.get("url") or ""):
            raise Failed("The Bichon address is missing or not a valid URL.")

    def check(self):
        self._address()
        if not senders(self.config):
            raise Failed("Enter at least one sender.")

    def fetch(self, since: date, answer: str | None = None) -> Found:
        self.check()
        with httpx.Client(base_url=self.config["url"].strip().rstrip("/"), timeout=60, transport=self.transport,
                          headers={"Authorization": f"Bearer {self.config['token']}"}) as client:
            return self._read(client, since)

    @staticmethod
    def _ask(client, method, path, **more):
        try:
            answer = client.request(method, f"/api/v1/{path}", **more)
        except httpx.HTTPError:
            raise Failed("Bichon is not responding.") from None
        if answer.status_code in (401, 403):
            raise Failed("Bichon rejected the token, or it has no read access.")
        if answer.status_code != 200:
            raise Failed(f"Bichon returned an error ({answer.status_code}).")
        return answer

    def _search(self, client, since):
        """Every mail with files from these senders, the oldest first."""
        found = {}
        start = int(datetime.combine(since, time(), UTC).timestamp() * 1000)
        for sender in senders(self.config):
            page = 1
            while True:
                wanted = {"from": sender, "has_attachment": True, "since": start}
                answer = self._ask(client, "POST", "search-messages", json={
                    "filter": wanted, "page": page, "page_size": PAGE, "sort_by": "DATE", "desc": False})
                try:
                    items = answer.json()["items"]
                    # The search is by words: only what really is from them counts.
                    found |= {str(m["id"]): (m["date"], int(m["account_id"]), int(m["size"])) for m in items
                              if sender.lower() in str(m["from"]).lower()}
                except (ValueError, KeyError, TypeError):
                    raise Failed("Unexpected response from Bichon.") from None
                if len(items) < PAGE:
                    break
                page += 1
        return sorted(found.items(), key=lambda m: m[1][0])

    def _read(self, client, since):
        shelf, ai = Shelf(self.memory), self.config.get("reader")
        mails = self._search(client, since)
        # By number and not by date: the archive can take in old mail at any time.
        done = set(self.memory.get("done", ())) & {number for number, _ in mails}
        new = [m for m in mails if m[0] not in done]
        problems, away = [], ""
        for number, (_, account, size) in new[:MAILS]:
            if size > 2 * LARGEST:
                problems.append(("A very large email", "it exceeds the size limit"))
            else:
                raw = self._ask(client, "GET", f"download-message/{account}/{quote(number, safe='')}").content
                try:
                    problems += read_files(raw, shelf, ai)
                except Failed as error:
                    if not getattr(error, "again", False):
                        raise
                    away = str(error)
                    break
            done.add(number)
        self.memory["done"] = sorted(done)
        return Found(statements=shelf.statements(), note=note_of(problems, away, len(new[MAILS:])))
