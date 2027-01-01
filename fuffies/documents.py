"""Bank documents as statements: CAMT, MT940, OFX, QIF, CSV, PDF, and ZIP files of these.

What a file is follows from its content, never from its name. A file that can be
read in two ways is refused with the reason: a wrong amount is worse than none.
"""

import csv
import hashlib
import html
import io
import logging
import re
import threading
import unicodedata
import zipfile
import zlib
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree
from xml.parsers import expat

from .pages import read_pages
from .pay import clean_iban
from .sources import Failed, Found, NotStatement, Row, Statement

log = logging.getLogger(__name__)
LARGEST = 25 * 1024 * 1024
ZIP_MEMBERS, ZIP_BYTES = 300, 100 * 1024 * 1024
PDF_PAGES = 80
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")


NO_READER = "not readable without an AI, and no AI is set up"
WAITS = 3  # goes up when Fuffies itself learns to read more PDF files, so that waiting ones are tried again
PDFIUM = threading.Lock()  # the library is not made for two threads


class NoBookings(Failed):
    """An export of a time in which nothing was booked."""

    def __init__(self):
        super().__init__("the table contains no transactions")


class NoReader(Failed):
    """The file is fine, but only an AI might read it and none is set up."""


def read(name, content, ai=None):
    """One file as `Found`. `name` is only for messages."""
    if not content:
        raise Failed("the file is empty")
    if len(content) > LARGEST:
        raise Failed("the file is larger than 25 MB")
    if content.startswith(b"PK\x03\x04"):
        return read_zip(content, ai)
    return _read(content, ai)


def _read(content, ai):
    if content[:1024].lstrip().startswith(b"%PDF"):
        return Found(statements=read_pdf(content, ai))
    text = decode(content)
    start = text.lstrip()[:4000]
    if "OFXHEADER" in start or re.search(r"<OFX>", start, re.I):
        found = read_ofx(text)
    elif start.startswith("<"):
        found = read_camt(content)
    elif re.search(r"^:(60F|60M|61|62F|62M):", text, re.M):
        found = read_mt940(text)
    elif re.search(r"^!(Type|Account|Option):", start, re.M | re.I):
        found = read_qif(text)
    else:
        found = read_csv(text)
    return Found(statements=sorted(found, key=lambda s: s.until or date.min))


def decode(content):
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        kinds = ("utf-16",)
    else:
        kinds = ("utf-8-sig", "cp1252")
    for kind in kinds:
        try:
            text = content.decode(kind)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise Failed("this file type is not supported")


# --- helpers ---------------------------------------------------------------

def iban_in(text):
    """The first valid IBAN in a text, or ""."""
    for hit in IBAN.finditer(text.upper()):
        # The next word can look like a part of it, so shorter pieces count too.
        parts = hit.group().split(" ")
        for end in range(len(parts), 0, -1):
            try:
                return clean_iban("".join(parts[:end]))
            except ValueError:
                continue
    return ""


def whole(value):
    """An IBAN without spaces if it is one, else ""."""
    try:
        return clean_iban(value)
    except ValueError:
        return ""


def one_line(text):
    return " ".join(str(text or "").split())


def day_of(text):
    """The day of an ISO date or time, or None."""
    try:
        return date.fromisoformat((text or "").strip()[:10])
    except ValueError:
        return None


def purpose(text):
    """The readable part of a SEPA purpose: what follows SVWZ+, or the text without tagged fields."""
    text = one_line(text)
    tag = r"(?:EREF|KREF|MREF|CRED|DEBT|COAM|OAMT|SVWZ|ABWA|ABWE|IBAN|BIC|PURP)\+"
    free = re.search(rf"SVWZ\+\s*(.*?)(?=\s*{tag}|$)", text)
    if free:
        return free.group(1).strip()
    return re.sub(rf"{tag}.*?(?=\s*{tag}|$)", "", text).strip()


def label(name, key):
    tail = re.sub(r"\W", "", key)[-4:]
    return f"{one_line(name) or 'Account'} {tail}".strip()


def unique_refs(rows):
    """A bank id that several bookings share says nothing about one of them."""
    seen = Counter(r.ref for r in rows if r.ref)
    return [Row(r.day, r.amount, r.payee, r.note, "", r.iban, r.pending) if seen[r.ref] > 1 else r for r in rows]


# --- ZIP -------------------------------------------------------------------

def read_zip(content, ai):
    """Every document in it. Sizes are counted while unpacking, the ones in the file can lie."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
        members = [m for m in archive.infolist()
                   if not m.is_dir() and not re.search(r"(^|/)(__MACOSX/|\.)", m.filename)]
    except (zipfile.BadZipFile, ValueError, NotImplementedError):
        raise Failed("the ZIP file is damaged") from None
    if len(members) > ZIP_MEMBERS:
        raise Failed(f"the ZIP file contains more than {ZIP_MEMBERS} files")
    if any(m.flag_bits & 1 for m in members):
        raise Failed("the ZIP file is password-protected")
    found, problems, size, missing, quiet = Found(), [], 0, 0, False
    for member in members:
        try:
            with archive.open(member) as handle:
                part = handle.read(min(LARGEST, ZIP_BYTES - size) + 1)
        except (zipfile.BadZipFile, NotImplementedError, EOFError, OSError, zlib.error):
            raise Failed("the ZIP file is damaged") from None
        size += len(part)
        if len(part) > LARGEST or size > ZIP_BYTES:
            raise Failed("the ZIP file is too large once unpacked")
        try:
            if part.startswith(b"PK\x03\x04"):
                raise Failed("ZIP files inside ZIP files are not supported")
            if part:
                found.statements += _read(part, ai).statements
        except NoReader as error:
            missing += 1
            problems.append(str(error))
        except NoBookings:
            quiet = True
        except Failed as error:
            problems.append(str(error))
    if quiet and not problems and not found.statements:
        raise NoBookings
    if missing and missing == len(problems) and not found.statements:
        raise NoReader(problems[0])
    if not found.statements:
        raise Failed(f"nothing in the ZIP file could be read: {problems[0] if problems else 'it is empty'}")
    if problems:
        found.note = f"{len(problems)} of {len(members)} files in the ZIP file could not be read: {problems[0]}"
    found.statements.sort(key=lambda s: s.until or date.min)
    return found


# --- CAMT ------------------------------------------------------------------

def parse_xml(content):
    """The tree of an XML file. Files with a document type are refused: only those can define entities."""
    def refuse(*_):
        raise Failed("this XML file contains a document type definition, which is not allowed")

    checker = expat.ParserCreate()
    checker.StartDoctypeDeclHandler = refuse
    checker.EntityDeclHandler = refuse
    try:
        checker.Parse(content, True)
        root = ElementTree.fromstring(content)  # noqa: S314 - no document type, so no entities
    except (expat.ExpatError, ElementTree.ParseError, ValueError, LookupError):
        raise Failed("the XML file is damaged") from None
    for node in root.iter():
        if isinstance(node.tag, str):
            node.tag = node.tag.rpartition("}")[2]
    return root


def camt_amount(node):
    text = node.findtext("Amt")
    try:
        amount = Decimal((text or "").strip())
    except InvalidOperation:
        raise Failed("the CAMT file has a transaction without an amount") from None
    side = (node.findtext("CdtDbtInd") or "").strip()
    if side not in ("CRDT", "DBIT") or not amount.is_finite():
        raise Failed("the CAMT file does not show whether an amount is a debit or a credit")
    return amount if side == "CRDT" else -amount


def camt_day(node, *paths):
    for path in paths:
        day = day_of(node.findtext(f"{path}/Dt")) or day_of(node.findtext(f"{path}/DtTm"))
        if day:
            return day
    return None


def camt_party(part, amount):
    """Name and IBAN of the other side."""
    role = "Dbtr" if amount > 0 else "Cdtr"
    names = (f"RltdPties/{role}/Nm", f"RltdPties/{role}/Pty/Nm", f"RltdPties/Ultmt{role}/Nm",
             f"RltdPties/Ultmt{role}/Pty/Nm")
    name = next((one_line(part.findtext(n)) for n in names if part.findtext(n)), "")
    return name, whole(part.findtext(f"RltdPties/{role}Acct/Id/IBAN"))


def camt_rows(entry):
    amount = camt_amount(entry)
    day = camt_day(entry, "BookgDt", "ValDt")
    if day is None:
        raise Failed("the CAMT file has a transaction without a date")
    state = one_line(entry.findtext("Sts/Cd") or entry.findtext("Sts"))
    if state == "INFO":
        return []
    pending = state in ("PDNG", "FUTR")
    extra, ref = one_line(entry.findtext("AddtlNtryInf")), one_line(entry.findtext("AcctSvcrRef"))
    parts, rows = entry.findall("NtryDtls/TxDtls"), []
    for part in parts:
        # Within a collective booking every part has an amount of its own.
        value = part.findtext("Amt") or part.findtext("AmtDtls/TxAmt/Amt")
        try:
            value = Decimal((value or "").strip()).copy_sign(amount)
        except InvalidOperation:
            value = None
        side = part.findtext("CdtDbtInd")
        if value is not None and side in ("CRDT", "DBIT"):
            value = abs(value) if side == "CRDT" else -abs(value)
        payee, iban = camt_party(part, value or amount)
        note = purpose(" ".join(u.text or "" for u in part.findall("RmtInf/Ustrd")))
        rows.append(Row(day, value, payee, note or one_line(part.findtext("AddtlTxInf")) or extra,
                        one_line(part.findtext("Refs/AcctSvcrRef")) or (ref if len(parts) == 1 else ""), iban, pending))
    if len(rows) > 1 and all(r.amount is not None for r in rows) and sum(r.amount for r in rows) == amount:
        return rows
    first = rows[0] if len(rows) == 1 else Row(day, amount, "", extra, ref, "", pending)
    return [Row(day, amount, first.payee, first.note, ref or first.ref, first.iban, pending)]


def read_camt(content):
    root = parse_xml(content)
    out = []
    for kind in ("Stmt", "Rpt", "Ntfctn"):
        for node in root.iter(kind):
            rows = [r for entry in node.findall("Ntry") for r in camt_rows(entry)]
            balances = {}
            for b in node.findall("Bal"):
                code = one_line(b.findtext("Tp/CdOrPrtry/Cd"))
                balances.setdefault(code, []).append((camt_day(b, "Dt") or day_of(b.findtext("Dt")), camt_amount(b)))
            opening = (balances.get("OPBD") or balances.get("PRCD") or [None])[0]
            closing = (balances.get("CLBD") or [None])[-1]
            booked = sum((r.amount for r in rows if not r.pending), Decimal(0))
            fits = opening and closing and opening[1] + booked == closing[1]
            if kind == "Stmt" and opening and closing and not fits:
                raise Failed("the statement does not add up: its transactions do not lead from the opening to the "
                             "closing balance")
            account = node.find("Acct")
            if account is None:
                raise Failed("the CAMT file does not contain an account number")
            number = whole(account.findtext("Id/IBAN")) or one_line(account.findtext("Id/Othr/Id"))
            if not number:
                raise Failed("the CAMT file does not contain an account number")
            days = [r.day for r in rows]
            since = day_of(node.findtext("FrToDt/FrDtTm")) or day_of(node.findtext("FrToDt/FrDt"))
            until = day_of(node.findtext("FrToDt/ToDtTm")) or day_of(node.findtext("FrToDt/ToDt"))
            until = until or (closing and closing[0]) or max(days, default=None)
            since = since or min(days, default=until)
            # A report during the day and a notice only show a part, unless their balances prove otherwise.
            if not (fits or (kind == "Stmt" and not (opening and closing))):
                since = None
            if since and days:
                since, until = min(since, *days), max(until, *days)
            out.append(Statement(
                key=number if whole(number) else f"file:{number}",
                name=label(account.findtext("Nm") or account.findtext("Tp/Prtry"), number),
                rows=unique_refs(rows), since=since, until=until,
                balance=closing[1] if closing else None, balance_day=(closing[0] or until) if closing else None,
                currency=one_line(account.findtext("Ccy")) or currency_of(node) or "EUR"))
    if not out:
        raise Failed("this XML file is not a bank statement (CAMT)")
    return out


def currency_of(node):
    amount = node.find(".//Amt")
    return amount.get("Ccy") if amount is not None else None


# --- MT940 -----------------------------------------------------------------

def swift_amount(sign, text):
    try:
        amount = Decimal(text.replace(",", ".").rstrip("."))
    except InvalidOperation:
        raise Failed("the MT940 file has an invalid amount") from None
    return -amount if sign in ("D", "RC") else amount


def swift_day(text):
    try:
        year = int(text[:2])
        return date(2000 + year if year < 80 else 1900 + year, int(text[2:4]), int(text[4:6]))
    except ValueError:
        raise Failed("the MT940 file has an invalid date") from None


def swift_text(text):
    """(payee, note, iban) of field 86, in the German, the slashed or the free form."""
    fields = re.split(r"\?(\d\d)", text.replace("\n", ""))
    if len(fields) > 1:
        parts = defaultdict(str)
        for code, value in zip(fields[1::2], fields[2::2], strict=True):
            parts[int(code)] += value
        note = purpose("".join(v for c, v in sorted(parts.items()) if 20 <= c <= 29 or 60 <= c <= 63))
        payee = one_line(parts[32] + parts[33])
        return payee, note or one_line(parts[0]), whole(parts[31])
    slashed = dict(re.findall(r"/(NAME|REMI|IBAN|EREF|MARF|CSID|BIC|TRTP)/(.*?)(?=/(?:NAME|REMI|IBAN|EREF|MARF|"
                              r"CSID|BIC|TRTP)/|$)", text.replace("\n", "")))
    if "NAME" in slashed or "REMI" in slashed:
        return one_line(slashed.get("NAME")), one_line(slashed.get("REMI")).strip("/"), whole(slashed.get("IBAN"))
    return "", purpose(text), ""


def read_mt940(text):
    text = re.sub(r"\r\n?", "\n", text)
    tags = re.findall(r"^:(\d\d[A-Z]?):(.*?)(?=^:\d\d[A-Z]?:|^-\}?\s*$|\Z)", text, re.M | re.S)
    out, now = [], None
    for tag, value in tags:
        value = value.strip("\n")
        if tag == "20":
            now = {"account": "", "opening": None, "closing": None, "lines": []}
            out.append(now)
        if now is None:
            raise Failed("the MT940 file starts in the middle of a message")
        if tag.startswith("25"):
            now["account"] = one_line(value)
        elif tag[:2] in ("60", "62") and tag[2:] in ("F", "M"):
            hit = re.match(r"([CD])(\d{6})([A-Z]{3})([\d,]+)", value)
            if not hit:
                raise Failed("the MT940 file has a balance that cannot be read")
            now["opening" if tag.startswith("60") else "closing"] = (
                swift_day(hit[2]), swift_amount(hit[1], hit[4]), hit[3])
        elif tag == "61":
            hit = re.match(r"(\d{6})(\d{4})?(R?[CD])([A-Z])?([\d,]+)([A-Z][A-Z0-9]{3})?([^\n]*)", value)
            if not hit:
                raise Failed("the MT940 file has a transaction that cannot be read")
            day = swift_day(hit[1])
            if hit[2]:
                # The booking day has no year: the one next to the value day is meant.
                near = []
                for year in (day.year - 1, day.year, day.year + 1):
                    try:
                        near.append(date(year, int(hit[2][:2]), int(hit[2][2:])))
                    except ValueError:
                        continue
                day = min(near, key=lambda d: abs(d - day), default=day)
            now["lines"].append([day, swift_amount(hit[3], hit[5]), "", "", ""])
        elif tag == "86" and now["lines"] and now["closing"] is None:
            now["lines"][-1][2:] = swift_text(value)
    return join_messages(out)


def join_messages(messages):
    """Messages of one account that follow each other are one statement."""
    joined = []
    for m in messages:
        if not (m["opening"] and m["closing"] and m["account"]):
            raise Failed("the MT940 file has a message without an account or a balance")
        if m["opening"][1] + sum((line[1] for line in m["lines"]), Decimal(0)) != m["closing"][1]:
            raise Failed("the MT940 file does not add up: its transactions do not lead from the opening to the closing "
                         "balance")
        before = joined[-1] if joined else None
        if before and before["account"] == m["account"] and before["closing"][1:] == m["opening"][1:]:
            before["lines"] += m["lines"]
            before["closing"] = m["closing"]
        else:
            joined.append({**m, "lines": list(m["lines"])})
    out = []
    for m in joined:
        rows = [Row(day, amount, payee, note, "", iban) for day, amount, payee, note, iban in m["lines"]]
        days, start, end = [r.day for r in rows], m["opening"][0], m["closing"][0]
        # The opening balance is often that of the evening before.
        since = min([*days, start if start in days or start == end else start + timedelta(days=1)])
        iban = iban_in(m["account"])
        out.append(Statement(
            key=iban or f"file:{m['account']}", name=label("", iban or m["account"]), rows=rows,
            since=since, until=max([*days, end]), balance=m["closing"][1], balance_day=end, currency=m["closing"][2]))
    return out


# --- OFX and QIF -----------------------------------------------------------

def read_ofx(text):
    """Version 1 (without closing tags) and 2 alike: both are tags with a value behind them."""
    def value(block, tag):
        hit = re.search(rf"<{tag}>\s*([^<\r\n]*)", block, re.I)
        return one_line(html.unescape(hit[1])) if hit else ""

    def day(block, tag):
        digits = value(block, tag)[:8]
        try:
            return date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))
        except ValueError:
            return None

    def number(block, tag):
        raw = value(block, tag).replace(" ", "")
        if "," in raw and "." not in raw:
            raw = raw.replace(",", ".")
        try:
            return Decimal(raw)
        except InvalidOperation:
            return None

    out = []
    for block in re.split(r"<(?:CC)?STMTRS>", text, flags=re.I)[1:]:
        account = value(block, "ACCTID")
        if not account:
            raise Failed("the OFX file does not contain an account number")
        rows = []
        for part in re.split(r"<STMTTRN>", block, flags=re.I)[1:]:
            part = re.split(r"</STMTTRN>|</BANKTRANLIST>|<LEDGERBAL>", part, flags=re.I)[0]
            when, amount = day(part, "DTPOSTED"), number(part, "TRNAMT")
            if when is None or amount is None:
                raise Failed("the OFX file has a transaction without a date or amount")
            payee, note = value(part, "NAME"), value(part, "MEMO")
            rows.append(Row(when, amount, payee, purpose(note), value(part, "FITID")))
        days = [r.day for r in rows]
        since = min([d for d in (day(block, "DTSTART"), *days) if d], default=None)
        until = max([d for d in (day(block, "DTEND"), *days) if d], default=None)
        ledger = re.split(r"<LEDGERBAL>", block, flags=re.I)
        balance = number(ledger[1], "BALAMT") if len(ledger) > 1 else None
        iban = whole(account)
        out.append(Statement(
            key=iban or f"file:{value(block, 'BANKID')}:{account}", name=label("", account), rows=unique_refs(rows),
            since=since, until=until, balance=balance,
            balance_day=(day(ledger[1], "DTASOF") or until) if balance is not None else None,
            currency=value(block, "CURDEF") or "EUR"))
    if not out:
        raise Failed("the OFX file contains no account statement")
    return out


def read_qif(text):
    records, now, account, naming, kind = [], {}, "", False, ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("!"):
            naming = line.lower().startswith("!account")
            kind = kind if naming else line.partition(":")[2].strip().lower()
        elif line == "^":
            if naming:
                account = now.get("N", account)
            elif now:
                records.append(now)
            now = {}
        elif line:
            now.setdefault(line[0].upper(), line[1:].strip())
    if now and not naming:
        records.append(now)
    if kind.startswith("invst"):
        raise Failed("QIF files of securities accounts are not supported")
    days = Days([re.sub(r"'\s*", "/", r.get("D", "")) for r in records], "")
    money = Money([r.get("T") or r.get("U", "") for r in records])
    rows = []
    for r in records:
        day, amount = days(re.sub(r"'\s*", "/", r.get("D", ""))), money(r.get("T") or r.get("U", ""))
        if day is None or amount is None:
            raise Failed("the QIF file has a transaction without a date or amount")
        rows.append(Row(day, amount, one_line(r.get("P")), purpose(r.get("M"))))
    if not rows:
        raise Failed("the QIF file contains no transactions")
    # Without the name of an account this could be any part of any account.
    return [Statement(
        key=f"file:qif:{account}", name=account or "QIF file", rows=rows,
        since=min(r.day for r in rows) if account else None, until=max(r.day for r in rows))]


# --- numbers and days of a column -------------------------------------------

class Money:
    """Reads amounts. Whether the comma or the point is decimal is decided for all cells together."""

    def __init__(self, cells):
        votes = {}
        unsure = ""
        for cell in cells:
            digits = self.bare(cell)
            marks = [c for c in digits if c in ".,"]
            if not marks:
                continue
            last = marks[-1]
            head, _, tail = digits.rpartition(last)
            if len(set(marks)) == 2 or (marks.count(last) == 1 and (len(tail) != 3 or head in ("", "0"))):
                votes.setdefault(last, cell)
            elif marks.count(last) > 1:
                votes.setdefault("." if last == "," else ",", cell)
            else:
                unsure = unsure or cell
        if len(votes) > 1:
            raise Failed("the amounts use both a comma and a point as decimal separator: "
                         f"“{one_line(votes[','])}” and “{one_line(votes['.'])}”")
        if not votes and unsure:
            raise Failed(f"the amount “{one_line(unsure)}” is ambiguous")
        self.decimal = next(iter(votes), ".")

    @staticmethod
    def bare(cell):
        return re.sub(r"[^\d.,]", "", cell or "")

    def __call__(self, cell):
        """None for an empty cell; Failed for something that is no amount."""
        text = re.sub(r"[\s'’\u00a0\u202f]|EUR|€|USD|\$|GBP|£|CHF", "", cell or "").replace("−", "-")
        if text in ("", "-", "--"):
            return None
        negative = text.startswith("-") or text.endswith("-") or (text.startswith("(") and text.endswith(")"))
        text = text.strip("+-()")
        text = text.replace("," if self.decimal == "." else ".", "").replace(self.decimal, ".")
        if not re.fullmatch(r"\d+(\.\d*)?|\.\d+", text):
            raise Failed(f"“{one_line(cell)[:40]}” is not an amount")
        return -Decimal(text) if negative else Decimal(text)


MONTHS = {name: number for number, names in enumerate((
    "jan januar january janvier", "feb februar february fev fevrier", "mar marz march mrz mars",
    "apr april avr avril", "mai may", "jun juni june juin", "jul juli july juil juillet",
    "aug august aout", "sep sept september septembre", "okt oct oktober october octobre",
    "nov november novembre", "dez dec dezember december decembre"), 1) for name in names.split()}


def plain(text):
    text = unicodedata.normalize("NFKD", text.replace("ß", "ss")).encode("ascii", "ignore").decode()
    return text.lower()


class Days:
    """Reads days. Whether 03/04 is in March or April is decided for all cells together."""

    def __init__(self, cells, language):
        pairs = [(int(m[1]), int(m[2]), cell) for cell in cells
                 if (m := re.match(r"\s*(\d{1,2})[/-](\d{1,2})[/-]\d{2,4}", cell or ""))]
        day_first, month_first = any(a > 12 for a, _, _ in pairs), any(b > 12 for _, b, _ in pairs)
        if day_first and month_first:
            raise Failed("the dates use two different formats")
        if pairs and not day_first and not month_first and language not in ("de", "fr"):
            tomorrow = date.today() + timedelta(days=1)
            late = {first: any((d := self.make(c, first)) and d > tomorrow for _, _, c in pairs)
                    for first in (True, False)}
            if late[True] == late[False]:
                raise Failed(f"“{one_line(pairs[0][2])}” is ambiguous: the file does not show whether the "
                             "day or the month comes first")
            month_first = late[True]
        self.day_first = not month_first

    @staticmethod
    def make(cell, day_first):
        text = one_line(cell)
        try:
            if m := re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)", text) or re.match(
                    r"(\d{4})(\d\d)(\d\d)(?!\d)", text):
                return date(int(m[1]), int(m[2]), int(m[3]))
            if m := re.match(r"(\d{1,2})([./-])(\d{1,2})\2(\d{4}|\d{2})(?!\d)", text):
                first, second, year = int(m[1]), int(m[3]), int(m[4])
                year += 0 if year > 99 else 2000 if year < 80 else 1900
                return date(year, second, first) if day_first or m[2] == "." else date(year, first, second)
            if m := re.match(r"(\d{1,2})\.? ([a-z]+)\.?,? (\d{4})", plain(text)):
                return date(int(m[3]), MONTHS[m[2]], int(m[1]))
            if m := re.match(r"([a-z]+)\.? (\d{1,2}),? (\d{4})", plain(text)):
                return date(int(m[3]), MONTHS[m[1]], int(m[2]))
        except (ValueError, KeyError):
            pass
        return None

    def __call__(self, cell):
        return self.make(cell or "", self.day_first)


# --- CSV -------------------------------------------------------------------

def tidy(name):
    """Column names without accents, signs and the currency: “Betrag (€)” and “Betrag in EUR” are one."""
    text = re.sub(r"[^a-z0-9]+", " ", plain(name)).strip()
    text = text.replace("ae", "a").replace("oe", "o").replace("ue", "u")
    return re.sub(r"( in)?( (eur|uro|uros|euro|euros))$", "", text)


ROLES = {role: [tidy(name) for name in names.split("|")] for role, names in {
    "day": "buchungstag|buchungsdatum|buchung|booking date|completed date|date operation|date de l'operation|dateop|"
           "date de comptabilisation|date comptable|date d'operation|transaction date|posting date|datum|date",
    "value": "wertstellung|wertstellungsdatum|wertstellung (valuta)|valutadatum|valuta|wert|value date|date valeur|"
             "date de valeur|dateval|started date|interest date",
    "amount": "betrag|umsatz|netto|net|amount|montant|montant de l'operation|betrag brutto|brutto|gross|value",
    "debit": "soll|debit|belastung|ausgaben|paid out|money out|withdrawal|withdrawals|lastschrift",
    "credit": "haben|credit|gutschrift|einnahmen|paid in|money in|deposit|deposits",
    "side": "soll/haben|s/h|sh|soll haben kennzeichen|kreditor/debitor|debitor/kreditor|debit/credit|credit/debit|"
            "dbit/crdt|credit debit indicator|af bij|sens",
    "fee": "gebuhr|fee|fees|frais", "tax": "tax|steuer|taxe",
    "balance": "saldo|saldo nach buchung|kontostand|balance|running balance|solde|guthaben|accountbalance",
    "currency": "wahrung|currency|devise|umsatzwahrung|kontowahrung",
    "payer": "zahlungspflichtige*r|zahlungspflichtiger|auftraggeber",
    "taker": "zahlungsempfanger*in|zahlungsempfanger|empfanger",
    "payee": "counterparty name|partner name|name zahlungsbeteiligter|beguenstigter/zahlungspflichtiger|"
             "auftraggeber/empfanger|begunstigter / auftraggeber|auftraggeber / begunstigter|"
             "auftraggeber/begunstigter|empfanger/auftraggeber|payee|merchant|supplierfound|name|handler|marchand",
    "iban": "counterparty iban|partner iban|iban zahlungsbeteiligter|kontonummer/iban|iban|counterparty|gegenkonto|"
            "account number|kontonummer|iban contrepartie",
    "own": "iban auftragskonto|auftragskonto|accountnum|account|compte|numero de compte|eigenes konto",
    "title": "accountlabel|account name|kontoname|bezeichnung auftragskonto",
    "note": "verwendungszweck|payment reference|zahlungsreferenz|beschreibung|description|libelle|label|"
            "libelle operation|purpose|reference|betreff|buchungstext|communication|details|memo|motif|nachricht",
    "ref": "transaktionscode|transaction id|transactionid|transaktions id|uuid",
    "state": "status|state|umsatzstatus|info|etat", "part": "product|produkt",
}.items()}
WAITING = ("pending", "vorgemerkt", "ausstehend", "en attente", "offen", "umsatz vorgemerkt", "a venir")
VOID = ("reverted", "declined", "failed", "canceled", "cancelled", "abgelehnt", "storniert", "abgebrochen",
        "zuruckgewiesen", "refuse", "annule", "verweigert")
OUT_, IN_ = {"s", "soll", "d", "debit", "dbit", "af", "belastung"}, {
    "h", "haben", "c", "credit", "crdt", "kredit", "bij", "gutschrift"}


def roles_of(cells):
    """Which column plays which part: {role: index}."""
    names, out = [tidy(c) for c in cells], {}
    for role, known in ROLES.items():
        index = next((names.index(k) for k in known if k in names), None)
        if index is not None and index not in out.values():
            out[role] = index
    if "currency" in out and "amount" in out:
        # Some files have a currency for the balance and one for the amount: the nearest one behind counts.
        places = [i for i, n in enumerate(names) if n in ROLES["currency"]]
        out["currency"] = min(places, key=lambda i: (i < out["amount"], abs(i - out["amount"])))
    return out


def is_header(roles):
    return ("day" in roles or "value" in roles) and ("amount" in roles or {"debit", "credit"} <= roles.keys())


def table_of(text):
    """(rows before the header, header, rows behind it) with the delimiter that finds a header."""
    text = text.replace("\x00", "")
    best = None
    for mark in ";,\t|":
        try:
            rows = [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), delimiter=mark)]
        except csv.Error:
            continue
        for index, row in enumerate(rows[:60]):
            names = list(map(tidy, row))
            if names.count("solde") == 2 and "montant" not in names:
                # BoursoBank's web export calls the amount "Solde" as well. The balance comes last.
                row = ["Montant" if i == names.index("solde") else c for i, c in enumerate(row)]
            roles = roles_of(row)
            if is_header(roles) and (best is None or len(roles) > best[0]):
                best = (len(roles), rows[:index], row, rows[index + 1:])
                break
    if best:
        return best[1:]
    for mark in ";,\t|":
        rows = [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), delimiter=mark) if any(row)]
        # LCL gives no header: day, amount, kind, number, text ... and a last line with account and balance.
        if len(rows) > 1 and all(len(r) >= 4 and Days.make(r[0], True) and Money.bare(r[1]) for r in rows):
            if mark == ";" and re.fullmatch(r"\d{4,5} ?\d{5,6} ?[A-Z]", rows[-1][3]) and not rows[-1][2]:
                *rows, last = rows
                before = [["Compte", last[3]], ["Solde", last[0], last[1]]]
                return before, ["Date", "Montant", "Type", "Numero", "Libelle", "Libelle court"], rows
            break
    raise Failed("no column headers found: the file needs a header row with a date and an amount")


def language_of(header):
    names = " ".join(map(tidy, header))
    if re.search(r"betrag|buchung|umsatz|wahrung|datum|saldo|empfang", names):
        return "de"
    return "fr" if re.search(r"montant|libelle|solde|dateop|devise|valur", names) else "en"


def around(rows, days, money):
    """What the lines before and after the table say: IBAN, balance, period, name."""
    out = {"iban": "", "balance": None, "balance_day": None, "since": None, "until": None, "made": None, "name": ""}
    pattern = r"\d{4}-\d\d-\d\d|\d{1,2}[./]\d{1,2}[./]\d{4}|\d{1,2}\.\d{1,2}\.\d{2}(?!\d)"
    for row in rows:
        line = " ".join(row)
        low = plain(line)
        found = [d for d in map(days, re.findall(pattern, line)) if d]
        out["iban"] = out["iban"] or iban_in(line)
        if re.fullmatch(r"\s*(?:compte|konto|account)\W+[\w ]+", low):
            out["name"] = out["name"] or row[-1]
        if re.match(r"\W*(kontoname|account name|kontobezeichnung)", low) and len(row) > 1:
            out["name"] = next((c for c in row[1:] if c), "")
        if "erstellt" in low or "created" in low:
            out["made"] = out["made"] or next(iter(found), None)
        elif len(found) == 2 and found[0] <= found[1] and out["since"] is None:
            out["since"], out["until"] = found
        if re.search(r"kontostand|\bsaldo\b|\bsolde\b|balance", low) and not re.search(
                r"\balt|anfang|opening|start|ancien|verfugbar|available", low):
            cells = [c for cell in row for c in re.split(r":", cell)]
            for cell in cells:
                if not days(cell) and re.fullmatch(r"\W*\d[\d.,'\s]*[.,]\d\d\W*(EUR|€)?\W*-?", cell):
                    out["balance"], out["balance_day"] = money(cell), next(iter(found), None)
    return out


def chain(pairs):
    """(opening, closing) of [(amount, balance after it)] in any order, or None if they are not one chain."""
    before, after = Counter(b - a for a, b in pairs), Counter(b for _, b in pairs)
    start, end = list((before - after).elements()), list((after - before).elements())
    if len(start) == len(end) == 1:
        return start[0], end[0]
    if not start and not end:
        # It ends where it began: the order of the lines tells where that is.
        up = all(pairs[i][1] == pairs[i - 1][1] + pairs[i][0] for i in range(1, len(pairs)))
        last = pairs[-1][1] if up else pairs[0][1]
        return last, last
    return None


def split_text(text):
    """comdirect puts everything into one text: who, their IBAN and the purpose."""
    hit = re.search(r"(?:Auftraggeber|Empf[äa]nger|Zahlungspflichtiger):\s*(.+?)\s*(?=Kto/IBAN:|Buchungstext:|$)", text)
    if not hit:
        return "", text
    note = re.search(r"Buchungstext:\s*(.+?)(?:\s+Ref\.\s.*)?$", text)
    return hit[1], note[1] if note else ""


def read_csv(text):
    top, header, body = table_of(text)
    roles, language = roles_of(header), language_of(header)
    width = max(roles.values()) + 1

    def cell(row, role):
        index = roles.get(role)
        return row[index] if index is not None and index < len(row) else ""

    table, rest, ended = [], [], False

    def probe(text):
        return Days.make(text, True) or Days.make(text, False)

    for number, row in enumerate(body, 1):
        if not any(row):
            continue
        when = cell(row, "day") or cell(row, "value")
        open_ = plain(cell(row, "day")) in WAITING
        if not ended and (probe(when) or open_) and len(row) >= min(width, len(header)) - 1:
            table.append((number, row))
        else:
            # Only totals and balances may stand between or below the bookings. Nothing else is left out silently.
            moved = any(Money.bare(cell(row, role)) for role in ("amount", "debit", "credit"))
            if moved and not re.search(r"summe|total|saldo|solde|balance|kontostand", plain(" ".join(row))):
                raise Failed(f"line {number} below the header cannot be read")
            rest.append(row)
            ended = bool(table)
    if not table:
        raise NoBookings
    numeric = [cell(r, role) for _, r in table for role in ("amount", "debit", "credit")]
    money = Money(numeric)
    try:  # BoursoBank writes amounts with a comma and the balance with a point
        saldo = Money([cell(r, "balance") for _, r in table])
    except Failed:
        saldo = money
    if not any("," in c or "." in c for c in numeric):
        money = saldo
    days = Days([cell(r, role) for _, r in table for role in ("day", "value")], language)
    about = around([r for r in top + rest if any(r)], days, money)

    entries = []
    for number, row in table:
        entry = csv_entry(number, row, cell, roles, days, money, saldo)
        if entry:
            entries.append(entry)
    if not entries:
        raise NoBookings
    set_signs(entries, roles)
    groups = defaultdict(list)
    for e in entries:
        groups[e["own"], e["part"], e["currency"]].append(e)
    out = []
    for (own, part, currency), group in groups.items():
        out.append(csv_statement(own, part, currency, group, about, header, alone=len(groups) == 1))
    return out


def csv_entry(number, row, cell, roles, days, money, saldo):
    state = re.sub(r"\s+", " ", plain(cell(row, "state"))).strip()
    if any(state.startswith(v) for v in VOID):
        return None
    pending = state in WAITING or plain(cell(row, "day")) in WAITING
    day = days(cell(row, "day")) or days(cell(row, "value"))
    if day is None:
        if pending:
            return None
        raise Failed(f"line {number} below the header has no valid date")
    amount, signed = None, False
    debit, credit = money(cell(row, "debit")), money(cell(row, "credit"))
    if debit and credit:
        raise Failed(f"line {number} below the header has both a debit and a credit")
    if debit or credit:
        amount, signed = -abs(debit) if debit else credit, True
    else:
        amount = money(cell(row, "amount"))
        if amount is None and debit is None and credit is None:
            return None  # nothing moved, e.g. a split of shares
        amount = amount or Decimal(0)
    note, payee = one_line(cell(row, "note")), one_line(cell(row, "payee"))
    if not payee and "payee" not in roles and not (roles.keys() & {"payer", "taker"}):
        payee, note = split_text(note)
    return {
        "number": number, "day": day, "amount": amount, "signed": signed, "pending": pending,
        "side": re.sub(r"\W", "", plain(cell(row, "side"))), "payee": payee, "note": purpose(note),
        "payer": one_line(cell(row, "payer")), "taker": one_line(cell(row, "taker")),
        "fee": money_or_none(cell(row, "fee")), "tax": money_or_none(cell(row, "tax")),
        "net": tidy_is_net(roles), "balance": saldo(cell(row, "balance")), "ref": one_line(cell(row, "ref")),
        "iban": whole(cell(row, "iban")), "own": cell(row, "own"), "title": cell(row, "title"),
        "part": cell(row, "part"), "currency": cell(row, "currency").upper() or "EUR"}


def money_or_none(text):
    """Fees are small and sometimes in another notation; what is unclear is refused later."""
    try:
        return Money([text])(text)
    except Failed:
        return None


def tidy_is_net(roles):
    return roles.get("amount") is not None and "fee" in roles and roles["fee"] < roles["amount"]


def set_signs(entries, roles):
    """Gives amounts without a sign the one of the column that says which way the money went."""
    unsigned = [e for e in entries if not e["signed"]]
    if "side" not in roles or any(e["amount"] < 0 for e in unsigned):
        return
    for e in unsigned:
        if e["side"] in OUT_:
            e["amount"] = -e["amount"]
        elif e["side"] not in IN_:
            raise Failed(f"line {e['number']} below the header does not show whether it is a debit or a credit")


def with_fees(group):
    """Adds fees in a column of their own, if the file shows that the amounts are without them."""
    costs = [[c for c in (e["fee"], e["tax"]) if c] for e in group]
    if not any(costs) or all(e["net"] for e in group):
        return
    if any(e["balance"] is not None for e in group):
        booked = [(e, c) for e, c in zip(group, costs, strict=True) if e["balance"] is not None and not e["pending"]]
        if chain([(e["amount"], e["balance"]) for e, _ in booked]):
            return
    elif not all(c < 0 for cost in costs for c in cost):
        raise Failed("the file has a separate fee column and does not show whether the amounts include the fees")
    for e, cost in zip(group, costs, strict=True):
        e["amount"] -= sum(map(abs, cost), Decimal(0))


def count_pending(group):
    """PayPal calls some transactions pending that its balance already has. The balance column shows which is true."""
    if not any(e["pending"] for e in group):
        return
    known = [e for e in group if e["balance"] is not None]

    def fits(entries):
        sums = ([(e["amount"], e["balance"]) for e in entries],
                [(e["amount"] - sum(abs(c) for c in (e["fee"], e["tax"]) if c), e["balance"]) for e in entries])
        return len(entries) > 2 and any(chain(s) for s in sums)
    if not fits([e for e in known if not e["pending"]]) and fits(known):
        for e in known:
            e["pending"] = False


def csv_statement(own, part, currency, group, about, header, alone):
    count_pending(group)
    with_fees(group)
    days = [e["day"] for e in group]
    since, until = min(days), max(days)
    if about["since"] and about["since"] <= since and until <= about["until"]:
        since, until = about["since"], min(about["until"], max(about["made"] or date.max, until))
    balance = balance_day = None
    running = [(e["amount"], e["balance"]) for e in group if e["balance"] is not None and not e["pending"]]
    if len(running) > 1 and len({b for _, b in running}) > 1:
        ends = chain(running)
        if ends is None:
            raise Failed("the balance column does not match the amounts: a transaction is missing or was misread")
        balance, balance_day = ends[1], max(days)
    elif alone and about["balance"] is not None:
        balance, balance_day = about["balance"], about["balance_day"] or about["made"] or until
    iban = whole(own) or ("" if own else about["iban"])
    number = iban or one_line(own) or about["name"]
    # Files of one bank share their column names. That is no account, so nothing is said to be complete.
    key = number or hashlib.sha256("|".join(map(tidy, header)).encode()).hexdigest()[:10]
    key = iban or f"file:{key}"
    key += "".join(f":{x}" for x in (part, currency if currency != "EUR" else "") if x)
    title = next((e["title"] for e in group if e["title"]), "") or (about["name"] if not own else "")
    name = one_line(" ".join(x for x in (title, part) if x))
    name = label(name, iban) if iban or not number else name or one_line(number)[:60]
    rows = []
    for e in group:
        payee = e["payee"] or (e["taker"] if e["amount"] < 0 else e["payer"]) or e["taker"] or e["payer"]
        if e["amount"]:
            rows.append(Row(e["day"], e["amount"], payee, e["note"], e["ref"],
                            "" if e["iban"] == iban else e["iban"], e["pending"]))
    return Statement(
        key=key, name=name if number else f"Table ({header[0]} …)",
        rows=unique_refs(rows), since=since if number else None, until=until, balance=balance,
        balance_day=balance_day, currency=currency)


# --- PDF -------------------------------------------------------------------

def read_pdf(content, ai):
    """Read here if the document proves itself. Else an AI gets its text or pictures, and its answer is checked."""
    from pypdf import PdfReader
    try:
        document = PdfReader(io.BytesIO(content))
        if document.is_encrypted and not document.decrypt(""):
            raise Failed("the PDF is password-protected")
        if len(document.pages) > PDF_PAGES:
            raise Failed(f"the PDF has more than {PDF_PAGES} pages")
    except Failed:
        raise
    except Exception:  # pypdf raises many kinds for damaged files
        raise Failed("the PDF is damaged") from None
    try:
        return by_ourselves(content)
    except Failed as error:
        log.debug("a PDF is not read here: %s", error)
    if ai is None:
        raise NoReader(NO_READER)
    try:
        text = "\n\f\n".join(page.extract_text() or "" for page in document.pages)
    except Exception:
        raise Failed("the PDF is damaged") from None
    if len(re.sub(r"\W", "", text)) >= 100:
        return ai.read(text=text)
    return ai.read(images=pictures(content))


def by_ourselves(content):
    try:
        import pypdfium2
    except ImportError:
        raise Failed("a library for reading PDF text is missing") from None
    with PDFIUM:
        try:
            document = pypdfium2.PdfDocument(content)
            try:
                return read_pages(document)
            finally:
                document.close()
        except (pypdfium2.PdfiumError, OSError, ValueError, ArithmeticError, LookupError) as error:
            raise Failed(f"the pages cannot be read: {type(error).__name__}") from None


def pictures(content):
    try:
        import pypdfium2
    except ImportError:
        raise Failed("the PDF is a scan without text, and this server cannot convert it to images") from None
    out = []
    try:
        with PDFIUM:
            document = pypdfium2.PdfDocument(content)
            for page in document:
                handle = io.BytesIO()
                page.render(scale=2).to_pil().convert("L").save(handle, "PNG")
                out.append(handle.getvalue())
    except (pypdfium2.PdfiumError, ImportError, OSError, ValueError):
        raise Failed("the PDF pages cannot be converted to images") from None
    return out


# --- keeping what was read --------------------------------------------------

def pack(s):
    """A statement as JSON, for a source's memory."""
    def day(d):
        return d.isoformat() if d else None
    return {"key": s.key, "name": s.name, "since": day(s.since), "until": day(s.until),
            "balance": None if s.balance is None else str(s.balance), "balance_day": day(s.balance_day),
            "currency": s.currency,
            "rows": [[r.day.isoformat(), str(r.amount), r.payee, r.note, r.ref, r.iban, r.pending] for r in s.rows]}


def unpack(raw):
    def day(d):
        return date.fromisoformat(d) if d else None
    return Statement(
        key=raw["key"], name=raw["name"], since=day(raw["since"]), until=day(raw["until"]),
        balance=None if raw["balance"] is None else Decimal(raw["balance"]), balance_day=day(raw["balance_day"]),
        currency=raw["currency"], rows=[Row(date.fromisoformat(r[0]), Decimal(r[1]), *r[2:]) for r in raw["rows"]])


class Shelf:
    """Everything a source has read, by content: the same file is read once, whatever it is called."""

    def __init__(self, memory):
        self.kept = memory.setdefault("read", {})

    @staticmethod
    def digest(content):
        return hashlib.sha256(content).hexdigest()[:32]

    def has(self, digest, ai):
        known = self.kept.get(digest)
        return known is not None and (not known.get("waits") or known["waits"] == WAITS and ai is None)

    def add(self, digest, name, content, ai):
        """Reads a file once. Returns "" or why it failed."""
        try:
            found = read(name, content, ai)
        except NoReader as error:
            self.kept[digest] = {"waits": WAITS, "statements": []}
            return str(error)
        except (NoBookings, NotStatement):  # nobody asked for this file just now, so there is nothing to tell
            self.kept[digest] = {"statements": []}
            return ""
        except Failed as error:
            if getattr(error, "again", False):  # the AI was away, the file is not to blame
                raise
            tries = self.kept.get(digest, {}).get("tries", 0) + 1
            slow = getattr(error, "slow", False) and tries < 3  # it may be quicker another time
            self.kept[digest] = {"waits": WAITS, "tries": tries, "statements": []} if slow else {"statements": []}
            return str(error)
        self.kept[digest] = {"statements": [pack(s) for s in found.statements]}
        return found.note

    def statements(self):
        """All of them, the latest last, so that its balance counts."""
        out = [unpack(s) for k in self.kept.values() for s in k["statements"]]
        return sorted(out, key=lambda s: (s.until or date.min, s.balance_day or date.min))
