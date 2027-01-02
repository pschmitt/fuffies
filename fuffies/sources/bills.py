"""Bills attached to emails in a Bichon archive.

Only the sender and the day of an email decide whether it is opened: there has to
be a payment to that company around that day. A file is kept if its amount fits
one of these payments. The app puts the payments into the config.
"""

import email
import email.policy
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import quote

import httpx

from ..bills import Payments, facts, site
from ..documents import LARGEST, Shelf
from ..pdf import Unreadable, text_of
from . import Bill, Failed, Field, Found
from .bichon import Bichon
from .mail import FILES

MAILS, PAGE = 150, 500


def files_of(raw):
    """(name, content) of every PDF in an email."""
    out = []
    for part in email.message_from_bytes(raw, policy=email.policy.default).walk():
        if part.is_multipart():
            continue
        try:
            content = part.get_payload(decode=True) or b""
            name = Path(str(part.get_filename() or "").replace("\\", "/")).name
        except (ValueError, LookupError):
            continue
        if content[:1024].lstrip().startswith(b"%PDF") and len(content) <= LARGEST:
            out.append(("".join(c for c in name if c.isprintable())[:120] or "bill.pdf", content))
    return out[:FILES]


class Bills(Bichon):
    kind = "bills"
    title = "Bills from email (Bichon)"
    about = "Finds the bills for your payments in your Bichon email archive."
    every = 30
    fields = (
        Field("url", "Address", hint="For example https://bichon.example.com"),
        Field("token", "API token", kind="secret",
              hint="Use a token of a user with read and download access only. Fuffies only opens emails from "
                   "companies you paid around that time."),
    )

    def check(self):
        self._address()

    def fetch(self, since: date, answer: str | None = None) -> Found:
        self.check()
        paid = self.config.get("payments") or []
        if not paid:
            return Found(soon=1)  # the ledger is not loaded yet
        with httpx.Client(base_url=self.config["url"].strip().rstrip("/"), timeout=60, transport=self.transport,
                          headers={"Authorization": f"Bearer {self.config['token']}"}) as client:
            return self._look(client, Payments(paid), min(p.day for p in paid))

    def _mails(self, client, first):
        """Every email with files, the newest first: number, account, size, day, address and name of the sender."""
        start, page = int(datetime(first.year, first.month, first.day, tzinfo=UTC).timestamp() * 1000), 1
        while True:
            answer = self._ask(client, "POST", "search-messages", json={
                "filter": {"has_attachment": True, "since": start}, "page": page, "page_size": PAGE,
                "sort_by": "DATE", "desc": True})
            try:
                items = answer.json()["items"]
                for m in items:
                    if site(str(m["from"])) != site(str(m.get("account_email") or "")):  # not what the user sent
                        yield (str(m["id"]), int(m["account_id"]), int(m["size"]),
                               datetime.fromtimestamp(m["date"] / 1000, UTC).date(), str(m["from"]),
                               str(m.get("from_name") or ""))
            except (ValueError, KeyError, TypeError):
                raise Failed("Unexpected response from Bichon.") from None
            if len(items) < PAGE:
                return
            page += 1

    def _look(self, client, paid, first):
        # An email is opened again when there is one more payment it may belong to: bills come before the money goes.
        done, new, known = self.memory.get("done") or {}, [], {}
        for mail in self._mails(client, first):
            number, *_, day, address, name = mail
            count = paid.of_sender(day, address, name)
            if count and done.get(number) == count:
                known[number] = count
            elif count:
                new.append((count, mail))
        found, soon = [], 1 if len(new) > MAILS else None
        for count, mail in new[:MAILS]:
            try:
                found += self._open(client, paid, *mail)
            except Failed:
                if not found:
                    raise
                soon = 10
                break
            known[mail[0]] = count
        self.memory["done"] = known
        left = len(new) - MAILS
        return Found(bills=found, soon=soon, note=f"{left} more emails will be checked." if left > 0 else "")

    def _open(self, client, paid, number, account, size, day, address, name):
        if size > 2 * LARGEST:
            return []
        out = []
        raw = self._ask(client, "GET", f"download-message/{account}/{quote(number, safe='')}").content
        for title, content in files_of(raw):
            try:
                text, pages = text_of(content)
            except Unreadable:
                continue
            about = {"day": day.isoformat(), "sender": address, "sender_name": name, **facts(text, title)}
            if paid.fitting(about):
                out.append(Bill(Shelf.digest(content), title, pages, content, about))
        return out
