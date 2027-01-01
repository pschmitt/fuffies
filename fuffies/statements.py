"""Statements on demand: the bank's own files where they are at hand, and others made from the bookings.

What Fuffies makes always says so: it is a list for people and programs, no document of a bank.
"""

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

from .documents import Shelf
from .ledger import BASE, ZERO
from .pay import clean_iban
from .sources.folder import Folder

FORMATS = {  # ending -> type of the file
    "pdf": "application/pdf", "csv": "text/csv; charset=utf-8", "xml": "application/xml",
    "ofx": "application/x-ofx", "qif": "application/x-qif",
}
GAP = "Not covered by any statement"
FONTS = Path(__file__).parent / "fonts"


@dataclass
class Line:
    id: str
    day: date
    amount: Decimal
    name: str
    note: str = ""
    iban: str = ""
    category: str = ""


@dataclass
class Extract:
    """One account from one day to another, both included. Opening plus lines is always closing."""

    title: str
    iban: str
    since: date
    until: date
    opening: Decimal
    closing: Decimal
    lines: list[Line] = field(default_factory=list)
    holder: str = ""
    made: date = field(default_factory=date.today)

    @property
    def name(self):
        plain = re.sub(r"[^A-Za-z0-9]+", "-", _plain(self.title)).strip("-") or "account"
        return f"{plain}_{self.since}_{self.until}"


def iban_of(streams, account):
    """The number of an account, if one of its sources knows it."""
    for s in streams:
        if s["account"] == account:
            try:
                return clean_iban(s["key"])
            except ValueError:
                continue
    return ""


def extract(views, account, since, until, iban="", holder=""):
    moves = [(b, amount) for b, amount in views.ledger.moves.get(account, ())]
    moves += [(b, b.effect[account]) for b in views.live.bookings if account in b.effect]
    moves.sort(key=lambda m: (m[0].day, m[0].order))

    def level(day):
        """What was there at the end of a day, as far as the bookings tell."""
        booked = sum((n for b, n in moves if b.day <= day), ZERO)
        if account in views.ledger.positions:
            return booked
        told = views.live.openings.get(account) or [("", ZERO)]
        return booked + next((n for when, n in reversed(told) if when <= day.isoformat()), told[0][1])

    lines = []
    for b, amount in moves:
        if since <= b.day <= until:
            category = views.main_category(b)
            lines.append(Line(b.id, b.day, amount, views.name_of(b), b.note if b.note != views.name_of(b) else "",
                              views.iban_of(b), views.category_name(category) if category else ""))
    opening, closing = level(since - timedelta(days=1)), level(until)
    if missing := closing - opening - sum((n.amount for n in lines), ZERO):
        lines.append(Line(f"gap-{until}", until, missing, GAP))  # of an old account with lost statements
    return Extract(views.look(account)["title"], iban, since, until, opening, closing, lines, holder, views.today)


def make(kind, x, comma=False):
    return {"pdf": pdf, "csv": table, "xml": camt, "ofx": ofx, "qif": qif}[kind](x, comma)


# --- for programs ----------------------------------------------------------

def table(x, comma=False):
    """A leading ' keeps a spreadsheet from running a name as a formula."""
    def safe(text):
        return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text

    def number(n):
        return f"{n:.2f}".replace(".", ",") if comma else f"{n:.2f}"
    out, balance = io.StringIO(), x.opening
    rows = csv.writer(out, delimiter=";" if comma else ",")
    rows.writerow(["Date", "Name", "Details", "IBAN", "Category", "Amount", "Balance", "Currency"])
    for n in x.lines:
        balance += n.amount
        rows.writerow([n.day, safe(n.name), safe(n.note), n.iban, n.category, number(n.amount), number(balance), BASE])
    return b"\xef\xbb\xbf" + out.getvalue().encode()  # the mark tells Excel that it is UTF-8


def _xml(text, limit):
    return escape(re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text)[:limit].strip())


def _number(x):
    return x.iban or x.title


def camt(x, comma=False):
    """CAMT.053, what bookkeeping programs in Europe read."""
    def amount(n, tag="Amt"):
        return f'<{tag} Ccy="{BASE}">{abs(n):.2f}</{tag}><CdtDbtInd>{"DBIT" if n < 0 else "CRDT"}</CdtDbtInd>'

    def balance(code, n, day):
        return f"<Bal><Tp><CdOrPrtry><Cd>{code}</Cd></CdOrPrtry></Tp>{amount(n)}<Dt><Dt>{day}</Dt></Dt></Bal>"

    def entry(n):
        side = "Dbtr" if n.amount > 0 else "Cdtr"
        number = f"<{side}Acct><Id><IBAN>{n.iban}</IBAN></Id></{side}Acct>" if n.iban else ""
        note = f"<RmtInf><Ustrd>{_xml(n.note, 140)}</Ustrd></RmtInf>" if n.note else ""
        return (f"<Ntry>{amount(n.amount)}<Sts><Cd>BOOK</Cd></Sts><BookgDt><Dt>{n.day}</Dt></BookgDt>"
                f"<ValDt><Dt>{n.day}</Dt></ValDt><AcctSvcrRef>{_xml(n.id[-35:], 35)}</AcctSvcrRef>"
                "<BkTxCd><Prtry><Cd>NTRF</Cd></Prtry></BkTxCd>"
                f"<NtryDtls><TxDtls><RltdPties><{side}><Pty><Nm>{_xml(n.name, 140)}</Nm></Pty></{side}>{number}"
                f"</RltdPties>{note}</TxDtls></NtryDtls></Ntry>")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    number = f"<IBAN>{x.iban}</IBAN>" if x.iban else f"<Othr><Id>{_xml(x.title, 34)}</Id></Othr>"
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.08"><BkToCstmrStmt>'
            f"<GrpHdr><MsgId>fuffies-{x.since}-{x.until}</MsgId><CreDtTm>{now}</CreDtTm></GrpHdr>"
            f"<Stmt><Id>{x.since}-{x.until}</Id><CreDtTm>{now}</CreDtTm>"
            f"<FrToDt><FrDtTm>{x.since}T00:00:00</FrDtTm><ToDtTm>{x.until}T23:59:59</ToDtTm></FrToDt>"
            f"<Acct><Id>{number}</Id><Ccy>{BASE}</Ccy><Nm>{_xml(x.title, 70)}</Nm></Acct>"
            + balance("OPBD", x.opening, x.since) + balance("CLBD", x.closing, x.until)
            + "".join(map(entry, x.lines)) + "</Stmt></BkToCstmrStmt></Document>\n").encode()


def ofx(x, comma=False):
    def day(d):
        return f"{d:%Y%m%d}120000"
    rows = "".join(
        f"<STMTTRN><TRNTYPE>{'DEBIT' if n.amount < 0 else 'CREDIT'}</TRNTYPE><DTPOSTED>{day(n.day)}</DTPOSTED>"
        f"<TRNAMT>{n.amount:.2f}</TRNAMT><FITID>{_xml(n.id, 255)}</FITID><NAME>{_xml(n.name, 32)}</NAME>"
        f"<MEMO>{_xml(n.note, 255)}</MEMO></STMTTRN>\n" for n in x.lines)
    status = "<STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>"
    return ('<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
            '<?OFX OFXHEADER="200" VERSION="211" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>\n'
            f"<OFX><SIGNONMSGSRSV1><SONRS>{status}<DTSERVER>{day(x.made)}</DTSERVER><LANGUAGE>ENG</LANGUAGE></SONRS>"
            f"</SIGNONMSGSRSV1><BANKMSGSRSV1><STMTTRNRS><TRNUID>0</TRNUID>{status}<STMTRS><CURDEF>{BASE}</CURDEF>"
            f"<BANKACCTFROM><BANKID>{x.iban[4:12] or 'FUFFIES'}</BANKID><ACCTID>{_xml(_number(x), 34)}</ACCTID>"
            f"<ACCTTYPE>CHECKING</ACCTTYPE></BANKACCTFROM><BANKTRANLIST><DTSTART>{day(x.since)}</DTSTART>"
            f"<DTEND>{day(x.until)}</DTEND>\n{rows}</BANKTRANLIST><LEDGERBAL><BALAMT>{x.closing:.2f}</BALAMT>"
            f"<DTASOF>{day(x.until)}</DTASOF></LEDGERBAL></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n").encode()


def qif(x, comma=False):
    def text(value):
        return " ".join(value.split())
    out = ["!Account", f"N{text(_number(x))}", "TBank", "^", "!Type:Bank"]
    for n in x.lines:
        out += [f"D{n.day:%d.%m.%Y}", f"T{n.amount:.2f}", f"P{text(n.name)}", *([f"M{text(n.note)}"] if n.note else []),
                *([f"L{text(n.category)}"] if n.category else []), "^"]
    return ("\n".join(out) + "\n").encode()


# --- for people ------------------------------------------------------------

def _plain(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def pdf(x, comma=False):
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    for name in ("regular", "bold"):
        pdfmetrics.registerFont(TTFont(f"archivo-{name}", FONTS / f"archivo-{name}.ttf"))
    has = pdfmetrics.getFont("archivo-regular").face.charToGlyph
    ink, quiet, rule = HexColor("#1d1238"), HexColor("#5d5870"), HexColor("#d9d6e3")
    (width, height), edge = A4, 48
    day_at, name_at, amount_at, balance_at = edge, edge + 62, width - edge - 84, width - edge

    def drawable(text):
        text = " ".join(text.split())
        return "".join(c if ord(c) in has else next((p for p in _plain(c) if ord(p) in has), "?") for c in text)

    def money(n, sign=False):
        text = f"{abs(n):,.2f}"
        if comma:
            text = text.translate(str.maketrans(",.", ".,"))
        return f"{'-' if n < 0 else '+' if sign and n else ''}{text}"

    def cut(text, room, size, font="archivo-regular"):
        text = drawable(text)
        while text and stringWidth(text, font, size) > room:
            text = text[:-2].rstrip() + "…" if len(text) > 2 else ""
        return text

    out = io.BytesIO()
    page = Canvas(out, pagesize=A4, invariant=True)
    page.setTitle(f"{x.title}, {x.since} to {x.until}")
    page.setAuthor("Fuffies")
    page.setSubject("List of transactions, not issued by the bank")

    def put(at, y, text, size=9, bold=False, color=ink, right=False):
        page.setFont(f"archivo-{'bold' if bold else 'regular'}", size)
        page.setFillColor(color)
        (page.drawRightString if right else page.drawString)(at, y, text)

    def line(y):
        page.setStrokeColor(rule)
        page.setLineWidth(.6)
        page.line(edge, y, width - edge, y)

    def columns(y):
        for at, text, right in ((day_at, "Date", 0), (name_at, "Transaction", 0), (amount_at, "Amount", 1),
                                (balance_at, "Balance", 1)):
            put(at, y, text, 8, color=quiet, right=right)
        line(y - 6)
        return y - 20

    def foot(number):
        put(edge, 30, f"Made by Fuffies on {x.made:%d.%m.%Y}. Not issued by the bank.", 8, color=quiet)
        put(width - edge, 30, f"Page {number}", 8, color=quiet, right=True)

    y = height - 62
    put(edge, y, cut(x.title, width - 2 * edge, 20, "archivo-bold"), 20, True)
    put(edge, y - 20, f"{x.since:%d.%m.%Y} to {x.until:%d.%m.%Y}", 11)
    y -= 38
    about = [x.holder, " ".join(re.findall(".{1,4}", x.iban)), f"All amounts in {BASE}"]
    for text in filter(None, about):
        put(edge, y, cut(text, width - 2 * edge, 9), color=quiet)
        y -= 13
    came = sum((n.amount for n in x.lines if n.amount > 0), ZERO)
    went = sum((n.amount for n in x.lines if n.amount < 0), ZERO)
    y -= 16
    for n, (name, value, sign) in enumerate((("Opening balance", x.opening, False), ("Money in", came, True),
                                             ("Money out", went, True), ("Closing balance", x.closing, False))):
        at = edge + n * (width - 2 * edge) / 4
        put(at, y, name, 8, color=quiet)
        put(at, y - 15, money(value, sign), 12, True)
    y, number, balance = columns(y - 46), 1, x.opening
    for n in x.lines:
        about = ", ".join(filter(None, (n.note, n.iban)))
        need = 27 if about else 16
        if y - need < 46:
            foot(number)
            page.showPage()
            number += 1
            y = columns(height - 54)
        balance += n.amount
        put(day_at, y, f"{n.day:%d.%m.%Y}")
        put(name_at, y, cut(n.name, amount_at - name_at - 70, 9, "archivo-bold"), bold=True)
        put(amount_at, y, money(n.amount, True), right=True)
        put(balance_at, y, money(balance), right=True, color=quiet)
        if about:
            put(name_at, y - 11, cut(about, amount_at - name_at - 70, 7.5), 7.5, color=quiet)
        line(y - need + 9)
        y -= need + 3
    if not x.lines:
        put(edge, y, "No transactions in this period.", color=quiet)
    foot(number)
    page.save()
    return out.getvalue()


# --- the bank's own files --------------------------------------------------

def _span(s):
    days = [r[0] for r in s["rows"]]
    since = s["since"] or min(days, default=s["balance_day"])
    return since, s["until"] or max([*days, *filter(None, [s["balance_day"]])], default=since)


def originals(feed, account, since=None, until=None):
    """The bank's own files for an account, from the watched folders and from the bank itself, the newest first."""
    keys, out = {(s["source"], s["key"]) for s in feed.streams() if s["account"] == account}, {}
    for source in feed.sources():
        memory = source["memory"]
        if source["kind"] != Folder.kind or not any(number == source["id"] for number, _ in keys):
            continue
        for name, (size, _, digest) in sorted((memory.get("files") or {}).items()):
            found = (memory.get("read") or {}).get(digest) or {"statements": []}
            spans = [_span(s) for s in found["statements"] if (source["id"], s["key"]) in keys]
            spans = [(a, b) for a, b in spans if a and b]
            if not spans or digest in out:
                continue
            first, last = min(a for a, _ in spans), max(b for _, b in spans)
            if (since and last < since.isoformat()) or (until and first > until.isoformat()):
                continue
            out[digest] = {"id": f"{source['id']}-{digest}", "name": Path(name).name, "since": first, "until": last,
                           "kind": Path(name).suffix[1:].lower(), "size": size}
    there = {(f["since"], f["until"]) for f in out.values() if f["kind"] == "pdf"}
    for p in feed.papers():
        if ((p["source"], p["key"]) in keys and p["digest"] not in out and (p["since"], p["until"]) not in there
                and not (since and p["until"] < since.isoformat()) and not (until and p["since"] > until.isoformat())):
            out[p["digest"]] = {"id": f"bank-{p['digest']}", "kind": "pdf",
                                **{k: p[k] for k in ("name", "since", "until", "size")}}
    # The document for people first, then what programs read.
    return sorted(sorted(out.values(), key=lambda f: f["kind"] != "pdf"), key=lambda f: f["until"], reverse=True)


def original(feed, number, config_of):
    """(name, content) of one of them, or None. Only files a source has read, and only as it has read them."""
    source, _, digest = number.partition("-")
    if source == "bank":
        return feed.paper(digest)
    source = feed.source(int(source)) if source.isdigit() else None
    if not source or source["kind"] != Folder.kind:
        return None
    for name, known in (source["memory"].get("files") or {}).items():
        if digest and known[2] == digest:
            try:
                content = Folder._content(Path(config_of(source).get("path", "")) / name)
            except OSError:
                continue
            if Shelf.digest(content) == digest:
                return Path(name).name, content
    return None
