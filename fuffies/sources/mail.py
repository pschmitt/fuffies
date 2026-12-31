"""Statements that arrive by email. The mailbox is only read: nothing is marked, moved or deleted.

A sender's address proves nothing, so only attached files are read, the way an
uploaded file is. Links in a mail are never opened. The app puts
the AI for PDF files, if one is set up, into the config as `reader`.
"""

import base64
import email
import email.policy
import imaplib
import re
import ssl
from datetime import date
from pathlib import Path

from ..documents import LARGEST, Shelf
from ..inbox import KINDS
from . import Failed, Field, Found, Source

MAILS = 200  # looked at in one run, the rest follows in the next
FILES = 20  # in one mail
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def mailbox_name(name):
    """A folder's name as IMAP wants it: letters outside of ASCII in modified UTF-7, in quotes."""
    if re.search(r"[\r\n\x00]", name):
        raise Failed("The folder name is not valid.")

    def pack(hit):
        packed = base64.b64encode(hit[0].encode("utf-16-be")).rstrip(b"=").replace(b"/", b",")
        return f"&{packed.decode()}-"
    name = re.sub(r"[^\x20-\x7e]+", pack, name.replace("&", "&-"))
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def senders(config):
    """The addresses, or parts of them, the user wants files from."""
    out = [s.strip() for s in (config.get("senders") or "").split(",") if s.strip()]
    if any(re.search(r'["\\\r\n]|[^\x20-\x7e]', s) for s in out):
        raise Failed("A sender address is not valid.")
    return out


def read_files(raw, shelf, ai):
    """Reads the files attached to one mail; returns [(name, problem)]."""
    problems, count = [], 0
    for part in email.message_from_bytes(raw, policy=email.policy.default).walk():
        name = Path(str(part.get_filename() or "").replace("\\", "/")).name
        if part.is_multipart() or Path(name).suffix.lower() not in KINDS:
            continue
        try:
            content = part.get_payload(decode=True) or b""
        except (ValueError, LookupError):
            continue
        count += 1
        if count > FILES:
            problems.append((name, "the email has too many attachments"))
            break
        digest = shelf.digest(content)
        if content and not shelf.has(digest, ai):
            problem = shelf.add(digest, name, content, ai)
            if problem:
                problems.append((name[:60], problem))
    return problems


def note_of(problems, away, late):
    note = []
    if problems:
        more = f", and {len(problems) - 1} more" if len(problems) > 1 else ""
        note.append(f"{problems[0][0]} could not be read: {problems[0][1]}{more}.")
    if away:
        note.append(f"The remaining emails are waiting: {away}.")
    elif late:
        note.append(f"{late} more email{'s' if late > 1 else ''} will be read at the next update.")
    return " ".join(note)


class Mail(Source):
    kind = "mail"
    title = "Email (IMAP)"
    about = "Imports statements attached to emails in a folder of your mailbox."
    every = 30
    fields = (
        Field("server", "Mail server", hint="For example imap.example.com. The connection is always encrypted."),
        Field("user", "User name"),
        Field("password", "Password", kind="secret", hint="Use an app password if your mail provider offers them."),
        Field("folder", "Folder", default="INBOX", needed=False),
        Field("senders", "Only from", needed=False,
              hint="Email addresses or parts of them, separated by commas. The AI for PDF files, if set up, "
                   "only gets files if this is set."),
    )

    def _connect(self):
        server, _, port = self.config["server"].strip().partition(":")
        if port and not port.isdigit():
            raise Failed("The mail server name is not valid.")
        try:
            client = imaplib.IMAP4_SSL(server, int(port or 993), ssl_context=ssl.create_default_context(), timeout=60)
        except ssl.SSLError:
            raise Failed("The mail server's certificate is not valid.") from None
        except (OSError, imaplib.IMAP4.error):
            raise Failed("The mail server is not responding.") from None
        return client

    def fetch(self, since: date, answer: str | None = None) -> Found:
        client = self._connect()
        try:
            try:
                client.login(self.config["user"], self.config["password"])
            except UnicodeEncodeError:
                raise Failed("The mail server does not support special characters in this password.") from None
            except imaplib.IMAP4.error:
                raise Failed("The mail server rejected the user name or password.") from None
            state, _ = client.select(mailbox_name(self.config.get("folder") or "INBOX"), readonly=True)
            if state != "OK":
                raise Failed("This folder does not exist in the mailbox.")
            return self._read(client, since)
        except (imaplib.IMAP4.error, OSError):
            raise Failed("The connection to the mail server was lost.") from None
        finally:
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                pass

    def _read(self, client, since):
        validity = (client.response("UIDVALIDITY")[1] or [None])[0]
        validity = validity.decode() if isinstance(validity, bytes) else str(validity)
        if self.memory.get("validity") != validity:  # the server numbered its mails anew
            self.memory.update(validity=validity, last=0)
        shelf, ai = Shelf(self.memory), self.config.get("reader")
        numbers = self._search(client, since)
        problems, late, away = [], len(numbers[MAILS:]), ""
        for number in numbers[:MAILS]:
            try:
                problems += self._mail(client, number, shelf, ai)
            except Failed as error:
                if not getattr(error, "again", False):
                    raise
                away = str(error)
                break
            self.memory["last"] = number
        return Found(statements=shelf.statements(), note=note_of(problems, away, late))

    def _senders(self):
        return senders(self.config)

    def _search(self, client, since):
        last, found = self.memory.get("last", 0), set()
        day = f"{since.day}-{MONTHS[since.month - 1]}-{since.year}"
        for sender in self._senders() or [""]:
            terms = ["UID", f"{last + 1}:*", "SINCE", day, *(["FROM", f'"{sender}"'] if sender else [])]
            state, data = client.uid("SEARCH", *terms)
            if state != "OK":
                raise Failed("The mail server cannot search this folder.")
            found |= {int(n) for n in (data[0] or b"").split()}
        return sorted(n for n in found if n > last)  # "n:*" also gives the last mail

    def _mail(self, client, number, shelf, ai):
        """Reads the files of one mail; returns [(name, problem)]."""
        state, data = client.uid("FETCH", str(number), "(RFC822.SIZE)")
        size = re.search(rb"RFC822\.SIZE (\d+)", b" ".join(
            d if isinstance(d, bytes) else d[0] for d in data if d)) if state == "OK" else None
        if not size:
            return []  # it was deleted meanwhile
        if int(size[1]) > 2 * LARGEST:
            return [("A very large email", "it exceeds the size limit")]
        state, data = client.uid("FETCH", str(number), "(BODY.PEEK[])")
        raw = next((d[1] for d in data if isinstance(d, tuple)), None)
        if state != "OK" or raw is None:
            return []
        ai = ai if self._senders() else None  # anybody can send an email, not everything may go to an AI
        return read_files(raw, shelf, ai)
