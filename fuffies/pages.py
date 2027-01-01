"""Reads the statements in a PDF without an AI, from where the words stand on the page.

There is no list of banks. A line that begins with a day and has an amount is a
booking, what stands under it is its text, and the head of the table says which
column takes and which gives. That can be wrong, so nothing is believed that the
document itself does not prove: every booking of a column has to be used, and the
opening balance plus all bookings has to be the closing balance, to the cent.
"""

import re
import unicodedata
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from itertools import islice, permutations, product

from .pay import clean_iban
from .sources import Failed, Row, Statement

ZERO = Decimal(0)
NEAR = 6  # points two right edges of one column may differ
GAP = "\t"  # between two cells of a line

MONTHS = {name: number for number, names in enumerate((
    "jan januar january janvier", "feb februar february fev fevr fevrier", "mar marz maerz march mars mrz",
    "apr april avr avril", "mai may", "jun juni june juin", "jul juli july juil juillet",
    "aug august aout", "sep sept september septembre", "okt oct oktober october octobre",
    "nov november novembre", "dez dec dezember december decembre"), 1) for name in names.split()}
WORD = r"[a-z]{3,9}"
DAY = (rf"(?:\d{{4}}-\d\d-\d\d|\d{{1,2}}[./-]\d{{1,2}}[./-](?:\d{{4}}|\d\d)(?!\d)|\d{{1,2}}\.? ?{WORD}\.?,? \d{{4}}"
       rf"|{WORD}\.? \d{{1,2}},? \d{{4}})")
FULL = re.compile(rf"(?<![\d./]){DAY}")
SHORT = re.compile(r"\d\d[./ ]\d\d\.?(?![\d,./])")
PERIOD = re.compile(rf"({DAY})\s*(?:\(?(?:bis|au|to|until|a|zum|-)\)?)\s*(?:zum |le )?({DAY})")

OPENS = (r"(?:alter|anfangs|start|eroffnungs|letzter|vorheriger)[ -]?(?:konto)?(?:saldo|stand)"
         r"|saldo ?vortrag|ubertrag vom"
         r"|(?:solde|soldes) (?:precedent|ancien|initial|anterieur|d.ouverture|en debut|de depart|au debut)"
         r"|(?:ancien|dernier) solde|(?:opening|previous|starting|initial|beginning) balance|balance brought")
CLOSES = (r"(?:neuer|end|schluss|abschluss|aktueller)[ -]?(?:konto)?(?:saldo|stand)"
          r"|(?:nouveau|nouv\.?) solde|solde (?:nouveau|final|actuel|de cloture|en fin|de fin|a la fin)"
          r"|(?:closing|ending|new|final|current) balance|balance carried")
EITHER = r"\bsolde|\bsaldo\b|kontostand|\bbalance\b"
OPENS, CLOSES, EITHER = (re.compile(p) for p in (OPENS, CLOSES, EITHER))
MINUS = re.compile(r"\bdebit(?:eur|or)?\b|\bsoll\b|\blastschrift(?:en)?\b|belastung|money out|paid out|\bausgang\b"
                   r"|zahlungsausgang|sorties?\b|outgoing|withdrawals?")
PLUS = re.compile(r"\bcredit(?:eur|or)?\b|\bhaben\b|\bgutschrift(?:en)?\b|money in\b|paid in\b|\beingang\b"
                  r"|zahlungseingang|entrees?\b|incoming|deposits?")
RUNNING = re.compile(r"\bsolde\b|\bsaldo\b|kontostand|\bbalance\b")
CURRENCY = re.compile(r"\b(EUR|USD|GBP|CHF|PLN|SEK|NOK|DKK|CZK|HUF|RON|LUF|DEM|FRF)\b")
NAMED = re.compile(r"\s*(?:kontoname|kontobezeichnung|account name|nom du compte)\s*:\s*(\S.*)", re.I)
NUMBER = re.compile(r"(?:konto(?:nummer|-?nr\.?)?|compte(?: courant)?(?: n[o°]?\.?)?|n[o°]\.? (?:de |du )?compte"
                    r"|account(?: number| no\.?)?)\s*[:\t ]\s*((?:\d[\d ]{4,20}\d)[a-z]?)")


def plain(text):
    """Small letters without accents, as long as the text: a place in one is a place in the other."""
    out = []
    for c in text:
        base = unicodedata.normalize("NFKD", c).encode("ascii", "ignore").decode().lower()
        out.append(base if len(base) == 1 else {"°": "o", "º": "o", "€": "€"}.get(c, " " if not base else base[0]))
    return "".join(out)


@dataclass
class Line:
    page: int
    y: float
    height: float
    text: str
    left: list[float]
    right: list[float]
    low: str = field(init=False)

    def __post_init__(self):
        self.low = plain(self.text)


@dataclass(frozen=True)
class Sum:
    """An amount on a line, and where."""

    value: Decimal
    sign: int  # 0: none given
    x0: float
    x1: float
    start: int


# --- the lines of a page ---------------------------------------------------

def lines_of(document):
    from pypdfium2 import raw
    out = []
    for number, page in enumerate(document):
        text = page.get_textpage()
        chars = []
        for i in range(text.count_chars()):
            code = raw.FPDFText_GetUnicode(text, i)
            if code < 33 or 0xD800 <= code < 0xE000 or code > 0x10FFFF or chr(code).isspace():
                continue
            if abs(raw.FPDFText_GetCharAngle(text, i)) % 6.2831 > .1:
                continue  # small print along the edge
            left, bottom, right, top = text.get_charbox(i, loose=True)
            if right > left and top > bottom:
                chars.append(((top + bottom) / 2, left, right, top - bottom, chr(code)))
        out += stacked(join(number, chars))
    return out


def stacked(lines):
    """Puts a day that is written in a narrow column, as 05 / Jan. / 2026, on the line of its booking."""
    out, index = [], 0
    while index < len(lines):
        found = day_down(lines, index)
        if found is None:
            out.append(lines[index])
            index += 1
            continue
        text, cut, end = found
        between = range(index, end + 1)
        middle = next((n for n in between if n in cut and n not in (index, end)), None)
        if middle is None:
            half = (lines[index].y + lines[end].y) / 2
            middle = min(between[1:-1], key=lambda n: abs(lines[n].y - half))
        for n in (middle, *(n for n in between if n != middle)):
            line, begin = lines[n], cut.get(n, 0)
            head = text + GAP if n == middle else ""
            if head or begin < len(line.text):
                x = lines[index].left[0], lines[index].right[0]
                out.append(Line(line.page, line.y, line.height, head + line.text[begin:],
                                [x[0]] * len(head) + line.left[begin:], [x[1]] * len(head) + line.right[begin:]))
        index = end + 1
    return out


def day_down(lines, index):
    """(day, {line: where the rest of it begins}, last line) if a day is written downwards from here, else None."""
    top = lines[index]
    if not (hit := re.match(rf"(\d{{1,2}})(?: ({WORD})\.?)?(?:\t|$)", top.low)) or hit[2] and hit[2] not in MONTHS:
        return None
    day, month, cut = hit[1], hit[2], {index: hit.end()}
    for n in range(index + 1, min(index + 7, len(lines))):
        line = lines[n]
        if abs(line.left[0] - top.left[0]) > 3:
            continue
        if month is None:
            hit = re.match(rf"({WORD})\.?(?:\t|$)", line.low)
            if not hit or hit[1] not in MONTHS:
                return None
            month = hit[1]
        elif hit := re.match(r"((?:19|20)\d\d)(?:\t|$)", line.low):
            cut[n] = hit.end()
            near = top.y - line.y < 6 * top.height and n - index > 1
            return (f"{day} {month} {hit[1]}", cut, n) if near else None
        else:
            return None
        cut[n] = hit.end()
    return None


def join(page, chars):
    chars.sort(key=lambda c: (-c[0], c[1]))
    groups = []
    for c in chars:
        # The second test keeps letters together that differ by a hair right at the limit.
        if groups and (groups[-1][0][0] - c[0] <= max(1.5, .35 * min(c[3], groups[-1][0][3]))
                       or groups[-1][-1][0] - c[0] < .1):
            groups[-1].append(c)
        else:
            groups.append([c])
    out = []
    for group in groups:
        group.sort(key=lambda c: c[1])
        text, left, right, end = [], [], [], None
        for _, x0, x1, height, c in group:
            if end is not None:
                if left and c == text[-1] and abs(x0 - left[-1]) < .6:
                    continue  # printed twice to look bold
                gap = x0 - end
                if gap > .16 * height:
                    text.append(GAP if gap > .85 * height else " ")
                    left.append(end)
                    right.append(x0)
            text.append(c)
            left.append(x0)
            right.append(x1)
            end = max(end or x1, x1)
        out.append(Line(page, group[0][0], group[0][3], "".join(text), left, right))
    return out


# --- amounts and days ------------------------------------------------------

class Amounts:
    """Finds amounts with cents. One document writes all of them alike."""

    def __init__(self, lines):
        votes = {",": 0, ".": 0}
        for line in lines:
            sure = 9 if EITHER.search(line.low) or "€" in line.text or "EUR" in line.text else 1
            for hit in re.finditer(r"(?<![\d.,/])\d[\d.,' ]*?([.,])\d\d(?=[-+ ]?(?:[A-Z]{3}|€|¤)?\s*$)", line.text):
                votes[hit[1]] += sure
        self.mark = "." if votes["."] > votes[","] else ","
        other = r"[ .'’\u00a0\u202f]" if self.mark == "," else r"[ ,'’\u00a0\u202f]"
        self.pattern = re.compile(
            r"(?:(?:(?<=[\s:])|^)(?P<before>[+\-−–])[ ]?)?(?:(?:EUR|€|¤)[ ]?)?(?P<inner>[+\-−–])?"
            rf"(?<![\d.,/])(?P<number>\d{{1,3}}(?:{other}\d{{3}})+|\d+){re.escape(self.mark)}"
            r"(?P<cents>\d\d)(?![\d%/]|[.,]\d| ?%)"
            r"(?:[ ]?(?:EUR|€|¤)(?![A-Za-z]))?(?:[ \t]?(?P<after>[+\-−–](?!\S)|(?:S|H|CR|DR|D|C|Cr|Dr)(?!\S)))?")

    def __call__(self, line):
        out = []
        for hit in self.pattern.finditer(line.text):
            value = Decimal(re.sub(r"\D", "", hit["number"]) + "." + hit["cents"])
            given = hit["before"] or hit["inner"] or hit["after"] or ""
            sign = 0 if not given else 1 if given.upper() in ("+", "H", "C", "CR") else -1
            end = hit.end("cents") - 1
            out.append(Sum(value, sign, line.left[hit.start("number")], line.right[end], hit.start()))
        return out


def day_in(text):
    """The day a text begins with, or None. The day comes before the month."""
    text = plain(text).strip()
    try:
        if m := re.match(r"(\d{4})-(\d\d)-(\d\d)", text):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := re.match(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4}|\d\d)(?!\d)", text):
            year = int(m[3])
            return date(year + (0 if year > 99 else 2000 if year < 80 else 1900), int(m[2]), int(m[1]))
        if m := re.match(rf"(\d{{1,2}})\.? ?({WORD})\.?,? (\d{{4}})", text):
            return date(int(m[3]), MONTHS[m[2]], int(m[1]))
        if m := re.match(rf"({WORD})\.? (\d{{1,2}}),? (\d{{4}})", text):
            return date(int(m[3]), MONTHS[m[1]], int(m[2]))
    except (ValueError, KeyError):
        pass
    return None


def start_day(line):
    """(day or (day, month), where the rest begins) for a line that starts with a day, else None."""
    begin = re.match(r"(?:\S\t)*", line.low).end()
    if hit := FULL.match(line.low, begin):
        day = day_in(hit[0])
        return (day, hit.end()) if day else None
    if hit := SHORT.match(line.low, begin):
        day, month = int(hit[0][:2]), int(hit[0][3:5])
        return ((day, month), hit.end()) if 1 <= day <= 31 and 1 <= month <= 12 else None
    return None


# --- one table -------------------------------------------------------------

@dataclass
class Entry:
    """A dated line with an amount."""

    index: int
    day: object
    rest: int
    sums: list


class Table:
    """The bookings of one account in a run of lines."""

    def __init__(self, lines, amounts):
        self.lines, self.amounts = lines, amounts
        self.balances, self.entries = [], []
        begin = self.head()
        for index, line in enumerate(lines):
            sums = amounts(line)
            if not sums:
                continue
            start = start_day(line)
            kind = self.label(line, sums, start)
            named = [(index, kind, sums[-1], line)] if kind else [] if start else self.above(index, sums)
            if named:
                self.balances += named
            elif start and index > begin and sums[-1].x0 > line.left[0] + 60:
                self.entries.append(Entry(index, *start, sums))

    @staticmethod
    def kind_of(words):
        """(kind, place) of the first name of a balance in a text, or None."""
        if len(re.findall(r"(?<!\S)[a-z](?!\S)", words)) > 3:  # s p a c e d
            words = re.sub(r"\s", "", words).replace("solde", " solde")
        for kind, pattern in (("open", OPENS), ("close", CLOSES), ("either", EITHER)):
            if hit := pattern.search(words):
                return kind, hit.start()
        return None

    def label(self, line, sums, start):
        hit = self.kind_of(line.low[start[1] if start else 0:sums[0].start].strip())
        # In a booking the word stands somewhere in the text, in a balance it is what the line is about.
        return hit[0] if hit and (not start or hit[1] < 12) else None

    def above(self, index, sums):
        """The balances of a line whose names stand over the amounts, like the heads of columns."""
        line = self.lines[index]
        for back in (1, 2):
            head = self.lines[index - back] if index >= back else None
            if head is None or head.page != line.page or start_day(head) or self.amounts(head):
                break
            cells, begin = [], 0
            for cell in head.low.split(GAP):
                if cell:
                    cells.append((head.left[begin], head.right[begin + len(cell) - 1], self.kind_of(cell.strip())))
                begin += len(cell) + 1
            out = []
            for s in sums:
                over = min(cells, key=lambda c: max(c[0] - s.x1, s.x0 - c[1], 0) * 10
                           + abs((c[0] + c[1]) - (s.x0 + s.x1)) / 2, default=None)
                near = over and over[0] < s.x1 + 5 and over[1] > s.x0 - 30
                if over and over[2] and (near or len(sums) == 1 and over is cells[-1]):
                    out.append((index, over[2][0], s, line))
            if out:
                return out
        return []

    def head(self):
        """Finds the columns for money out, money in and the running balance. Returns the place of the table's head."""
        self.minus = self.plus = self.running = None
        # The head of a table of totals has a line with several amounts and no day right under it.
        skipped = {n - 1 for n, line in enumerate(self.lines) if not start_day(line) and len(self.amounts(line)) > 2}
        for index, line in enumerate(self.lines):
            out, into = MINUS.search(line.low), PLUS.search(line.low)
            if not out or not into or index in skipped or self.amounts(line):
                continue
            if GAP in line.text[min(out.end(), into.end()):max(out.start(), into.start())]:
                self.minus, self.plus = self.span(line, out), self.span(line, into)
                saldo = RUNNING.search(line.low)
                self.running = self.span(line, saldo) if saldo else None
                return index
        for index, line in enumerate(self.lines):
            if re.search(r"\b(?:datum|date|buchung|buchungstag)\b", line.low) and (
                    hit := RUNNING.search(line.low)) and re.search(r"betrag|montant|amount|umsatz", line.low):
                self.running = self.span(line, hit)
                return index
        return -1

    @staticmethod
    def span(line, hit):
        return line.left[hit.start()], line.right[hit.end() - 1]

    def side(self, s):
        """-1 or 1 for a sum in the column for money out or in, 0 if it is in neither."""
        def far(span):
            return max(span[0] - s.x1, s.x0 - span[1], 0) * 10 + abs((span[0] + span[1]) / 2 - (s.x0 + s.x1) / 2)
        out, into = far(self.minus), far(self.plus)
        if self.running and far(self.running) < min(out, into):
            return 0
        return -1 if out < into else 1

    def columns(self):
        """For every column of amounts: {number of the entry: its sum there}."""
        out = []
        for x, number, s in sorted(((s.x1, n, s) for n, e in enumerate(self.entries) for s in e.sums),
                                   key=lambda t: t[:2]):
            if not out or x - out[-1][0] > NEAR:
                out.append([x, {}])
            out[-1][0] = x
            out[-1][1].setdefault(number, s)
        return [column for _, column in out]

    def readings(self):
        """Every way to take one signed amount from each booking: {number of the entry: amount}."""
        if not self.entries:
            yield {}
            return
        columns = sorted(self.columns(), key=len, reverse=True)[:12]
        if self.minus:
            sides = {side: [c for c in columns if self.side(next(iter(c.values()))) == side] or [{}]
                     for side in (-1, 1)}
            # Columns can move a little from page to page, then all of one side belong together.
            yield {n: s.value * (s.sign or side) for side in (-1, 1) for c in sides[side] for n, s in c.items()}
            for pair in islice(product(sides[-1], sides[1]), 60):
                yield {n: s.value * (s.sign or side) for side, c in zip((-1, 1), pair, strict=True)
                       for n, s in c.items()}
        for column in columns:
            if self.minus and not any(s.sign for s in column.values()):
                continue  # the head of the table says what this column is
            yield {n: s.value * (s.sign or 1) for n, s in column.items()}
            if all(s.sign >= 0 for s in column.values()):  # what goes out has no sign
                yield {n: s.value * (s.sign or -1) for n, s in column.items()}
        if self.minus is None:
            for out, into in permutations(columns, 2):  # two columns that nobody has named
                if not out.keys() & into.keys():
                    yield {**{n: -s.value for n, s in out.items()}, **{n: s.value for n, s in into.items()}}
        for column in columns:  # the balance after each booking tells the sign
            if len(column) > 1:
                yield from self.by_balance(column)

    def by_balance(self, column):
        numbers = sorted(column)
        after = [column[n].value * (column[n].sign or 1) for n in numbers]
        steps = [b - a for a, b in zip(after, after[1:], strict=False)]
        for known, loose in ((dict(zip(numbers[1:], steps, strict=True)), numbers[0]),  # the oldest first
                             (dict(zip(numbers, (-s for s in steps), strict=False)), numbers[-1])):
            others = {n: [s for s in self.entries[n].sums if s is not column[n]] for n in numbers}
            if all(any(s.value == abs(step) for s in others[n]) for n, step in known.items()):
                for s in others[loose]:
                    for sign in ((s.sign,) if s.sign else (1, -1)):
                        yield {**known, loose: s.value * sign}

    def signed(self, s, line):
        """What a balance can be. Without a sign the column or a word may tell, else both are tried."""
        if s.sign:
            return [s.value * s.sign]
        words = line.low
        if re.search(r"debiteur|\bsoll\b|overdrawn", words) and not re.search(r"crediteur|haben", words):
            return [-s.value]
        return [s.value, -s.value] if s.value else [ZERO]

    def solve(self):
        """(closing, first day, last day, {entry: amount}) if one reading of the bookings holds, else None.

        The days are those that stand with the two balances, or None.
        """
        found = {}
        for reading in self.readings():
            if len(reading) < len(self.entries) * .4:
                continue
            best = self.proof(sum(reading.values(), ZERO)) or self.ledger(reading)
            if best:
                found.setdefault(tuple(sorted(reading.items())), best)
        # The same amounts the other way round prove a debt instead of a credit: the better labels and signs win.
        ranked = sorted(((len(reading), *best[0]), reading, best) for reading, best in found.items())
        if not ranked or len(ranked) > 1 and ranked[-1][0] == ranked[-2][0]:
            return None
        _, reading, (_, closing, *lines) = ranked[-1]
        return closing, *(None if index is None else self.day_of(index) for index in lines), dict(reading)

    def day_of(self, index):
        """The day that a balance is of: on its own line, or on the one above when its name stands there."""
        for line in (self.lines[index], *self.lines[max(index - 1, 0):index]):
            days = [d for hit in FULL.finditer(line.low) if (d := day_in(hit[0]))]
            if days:
                return days[-1]
            if any(p.search(line.low) for p in (OPENS, CLOSES, EITHER)):
                return None
        return None

    def dated(self, index):
        return any(FULL.search(line.low) for line in self.lines[max(index - 1, 0):index + 1])

    def ledger(self, reading):
        """What `proof` gives, from the balance after every booking instead of two stated ones."""
        if len(reading) < 3 or any(kind != "either" for _, kind, *_ in self.balances):
            return None
        for column in self.columns():
            if column.keys() != reading.keys():
                continue
            numbers = sorted(column)
            after = [column[n].value * (column[n].sign or 1) for n in numbers]
            for order, kept in ((numbers, after), (numbers[::-1], after[::-1])):
                if all(b - a == reading[n] for a, b, n in zip(kept, kept[1:], order[1:], strict=False)):
                    first = kept[0] - reading[order[0]]
                    return (0, first >= 0, kept[-1] >= 0), kept[-1], None, None
        return None

    def proof(self, moved):
        """The two balances that differ by what was moved: (rank, closing, their two lines), or None."""
        best = None
        for (a, first), (b, last) in permutations(enumerate(self.balances[:20] + self.balances[20:][-20:]), 2):
            sure = (first[1] == "open") + (last[1] == "close")
            if first[1] == "close" or last[1] == "open" or sure < 2 and a > b:
                continue
            if not self.entries and not sure and not (self.dated(first[0]) and self.dated(last[0])):
                continue  # nothing was booked: then twice the same number has to be two balances of two days
            for opening, closing in product(self.signed(*first[2:]), self.signed(*last[2:])):
                if opening + moved == closing:
                    rank = sure, opening >= 0, closing >= 0
                    if best is None or rank >= best[0]:
                        best = rank, closing, first[0], last[0]
        return best


# --- the document ----------------------------------------------------------

def read_pages(document):
    """The statements in an open PDF. Failed if it cannot be proven that they were read rightly."""
    lines = lines_of(document)
    amounts = Amounts(lines)
    whole = Table(lines, amounts)
    # Several accounts in one document: each begins with its opening balance.
    starts = [i for i, kind, *_ in whole.balances if kind == "open"]
    if len(starts) < 2:
        solved = whole.solve()
        if solved:
            return [statement(whole, solved, lines)]
        if not whole.balances:
            raise Failed("the PDF states no opening and closing balance")
    else:
        out, floor, taken = [], 0, set()
        for number, begin in enumerate(starts):
            end = starts[number + 1] if number + 1 < len(starts) else len(lines)
            part = Table(lines[begin:end], amounts)
            if part.minus is None:
                part.minus, part.plus, part.running = whole.minus, whole.plus, whole.running
            solved = part.solve()
            if solved is None:
                break
            out.append(statement(part, solved, lines, (lines[:starts[0]], [
                line for line in lines[floor:begin + 1] if id(line) not in taken])))
            floor = begin + part.balances[-1][0] + 1
            taken = {id(line) for n in range(len(part.entries)) for line in text_of(part, n)[1]}
        else:
            return merged(out)
    raise Failed("the transactions found in this PDF do not add up to its balances")


def merged(statements):
    if len({s.key for s in statements}) < len(statements):
        raise Failed("the PDF does not say which of its accounts is which")
    return statements


def statement(table, solved, lines, several=None):
    closing, first, last, values = solved
    table.entries = [e for n, e in enumerate(table.entries) if n in values]
    values = [values[n] for n in sorted(values)]
    middle = centred(table)
    blocks = middle or [text_of(table, n) for n in range(len(table.entries))]
    used = {id(line) for block in blocks for line in block[1]} | {id(table.lines[e.index]) for e in table.entries}
    around = [line for line in lines if id(line) not in used]
    start, end = period(around, table, first, last)
    key, tail = one_of(*several, closing, table.amounts) if several else account(around)
    rows = []
    for entry, value, (texts, _) in zip(table.entries, values, blocks, strict=True):
        day = entry.day if isinstance(entry.day, date) else dated(entry.day, end)
        if day > date.today() + timedelta(days=5):
            raise Failed("the PDF has transactions dated in the future")
        if value:
            if middle:
                payee, note, iban = other_side(texts, key)
                rows.append(Row(day, value, payee[:200], note[:500], iban=iban))
                continue
            payee, *more = [t for t in texts if t] or [""]
            rows.append(Row(day, value, payee[:200], " ".join(more)[:500]))
    days = [r.day for r in rows]
    if days and (min(days) < start - timedelta(days=40) or max(days) > end + timedelta(days=10)):
        raise Failed("the days in this PDF do not fit its period")
    since, until = min([start, *days]), max([end, *days])
    name = f"Account {tail}" if len(tail) == 4 else tail
    return Statement(key=key, name=name, rows=rows, since=since, until=until, balance=closing,
                     balance_day=until, currency=currency(lines, table))


def period(around, table, first, last):
    """First and last day of the statement: as its balances say, as it says itself, or as its bookings show."""
    today = date.today() + timedelta(days=5)
    full = [e.day for e in table.entries if isinstance(e.day, date)]
    if last and last <= today and all(d <= last for d in full) and (not first or first <= last):
        # The first balance is often of the evening before.
        begin = min([first + timedelta(days=1), last] if first else [last])
        return min([begin, *full]), last
    for line in around:
        for hit in PERIOD.finditer(line.low):
            begin, final = day_in(hit[1]), day_in(hit[2])
            if begin and final and begin <= final <= today and final - begin < timedelta(days=370):
                return begin, final
    if full:
        return min(full), max(full)
    # Short days in the table, but the day of the value next to them may be whole. Else any day above the table.
    balances, bookings = [table.lines[i] for i, *_ in table.balances], [table.lines[e.index] for e in table.entries]
    for where in (balances, bookings, around[:60]):
        named = [d for line in where for hit in FULL.finditer(line.low) if (d := day_in(hit[0])) and d <= today]
        if named:
            end = max(named)
            return min([end, *(dated(e.day, end) for e in table.entries)]), end
    raise Failed("the PDF does not say which year it is about")


def dated(short, end):
    """A day without a year: the last one before the end of the statement."""
    for year in (end.year + 1, end.year, end.year - 1):
        try:
            day = date(year, short[1], short[0])
        except ValueError:
            continue
        if day <= end + timedelta(days=10):
            return day
    raise Failed("a day in the PDF does not exist")


def after_days(entry, line):
    """Where the text of an entry begins."""
    begin = entry.rest
    while hit := re.compile(rf"\s*(?:{DAY}|\d\d[./]\d\d\.?(?![\d,./]))\s*").match(line.low, begin):
        begin = hit.end()  # the day of the value
    return begin + len(line.text[begin:]) - len(line.text[begin:].lstrip())


def text_of(table, number):
    """(texts, lines under it) of an entry: what stands left of the amounts, down to the next entry."""
    entry, lines = table.entries[number], table.lines
    line = lines[entry.index]
    begin = after_days(entry, line)
    first = entry.sums[0]
    left = line.left[begin] if begin < len(line.left) and begin < first.start else None
    texts = [strip_days(line.text[begin:first.start])] if left is not None else []
    edge = min(s.x0 for e in table.entries for s in e.sums if s is e.sums[-1])
    stop = table.entries[number + 1].index if number + 1 < len(table.entries) else len(lines)
    taken = {i for i, *_ in table.balances}
    under, before = [], line
    for index in range(entry.index + 1, stop):
        now = lines[index]
        if index in taken or now.page != before.page or before.y - now.y > 2.6 * max(now.height, before.height):
            break
        at = 0 if left is None else bisect_right(now.left, left - 12)
        words = now.text[at:].strip()
        if words and now.left[min(at, len(now.left) - 1)] < edge and not table.amounts(now)[1:]:
            texts.append(strip_days(words))
        under.append(now)
        before = now
    return texts, under


def centred(table):
    """[(cells, other lines of it)] of every entry if all cells stand in the middle of their row, else None.

    Then a booking begins above its day. What proves it: the lines below mirror the lines above.
    """
    lines, rows = table.lines, {e.index: after_days(e, table.lines[e.index]) for e in table.entries}
    if not rows:
        return None
    right, starts = min(e.sums[-1].x0 for e in table.entries), Counter()
    for index, line in enumerate(lines):
        if index not in rows and any(lines[i].page == line.page and abs(lines[i].y - line.y) < 4 * line.height
                                     for i in rows):
            starts.update({round(line.left[n]) for n in (0, *(hit.end() for hit in re.finditer(GAP, line.text)))})
    columns = []
    for x in sorted(x for x, n in starts.items() if n >= max(len(rows) / 5, min(len(rows), 2)) and x < right - 20):
        if not columns or x - columns[-1] > 20:
            columns.append(x)

    def cells(line, begin=0, stop=None):
        """{column: text}"""
        out = {}
        for n in range(begin, len(line.text) if stop is None else stop):
            column = next((c for c in reversed(columns) if line.left[n] >= c - 3), None)
            if column is not None:
                out[column] = out.get(column, "") + line.text[n]
        return {c: text for c, t in out.items() if (text := strip_days(t))}

    numbers, out, mirrored, lonely, used = sorted(rows), [], 0, 0, set()
    for place, index in enumerate(numbers):
        line = lines[index]
        if not columns or line.left[min(rows[index], len(line.left) - 1)] < columns[0] - 3:
            return None  # the text begins left of every cell
        mine = cells(line, rows[index], next(e for e in table.entries if e.index == index).sums[0].start)
        over = range(index - 1, numbers[place - 1] if place else -1, -1)
        under = range(index + 1, numbers[place + 1] if place + 1 < len(numbers) else len(lines))
        texts, others = [], set()
        for column in columns:
            above, last = [], line
            for n in over:
                if lines[n].page != line.page or lines[n].y - last.y > 1.3 * line.height or n in used:
                    break
                if column in cells(lines[n]):
                    above.append(n)
                    last = lines[n]
            below = [n for a in above for n in under if lines[n].page == line.page and column in cells(lines[n])
                     and abs(lines[a].y + lines[n].y - 2 * line.y) < 1.5]
            mirrored += len(below)
            lonely += len(above) - len(below)  # an empty line of the cell
            others |= {*above, *below}
            text = [*(cells(lines[n])[column] for n in above[::-1]), mine.get(column),
                    *(cells(lines[n])[column] for n in below)]
            texts.append([t for t in text if t])
        used |= others
        out.append(([t for t in texts if t], [lines[n] for n in sorted(others)]))
    return out if mirrored > max(2, 9 * lonely) else None


def other_side(cells, own):
    """(payee, note, IBAN) from the cells of a booking: the last one tells, those before it say what kind it is."""
    *kind, told = cells or [[]]
    kind = [" ".join(c) for c in kind]
    at = next((n for n, t in enumerate(told) if re.match(r"(?:from|to|von|an|de|a) \S", plain(t))), None)
    if at is None:
        return " ".join(told), " ".join(kind), ""
    before, name = " ".join(told[:at]), " ".join(told[at:]).partition(" ")[2]
    hit = re.search(r"\s*\b[A-Z]{2}\d\d[A-Z0-9]{8,}(?:\s[A-Z0-9]{1,4})*$", name)
    found = ibans_in(Line(0, 0, 0, hit[0].replace(" ", ""), [], [])) if hit else []
    if found:
        name = name[:hit.start()].strip()
    if found and found[0] == own or not found and before and hit is None and kind and "debit" in plain(kind[0]):
        return before or name, " ".join(kind), ""  # a direct debit names the one who pays: that is the user
    return name, " ".join(filter(None, [before, *kind])), found[0] if found else ""


def strip_days(text):
    text = re.sub(rf"^\s*{DAY}(?=\s|$)", "", text, flags=re.I)
    text = re.sub(rf"\t{DAY}\s*$", "", text.rstrip(), flags=re.I)
    return " ".join(text.split()).strip(" .")


def ibans_in(line):
    out = []
    for hit in re.finditer(r"(?<![A-Z0-9])[A-Z]{2}\d\d(?:[ \t]?[A-Z0-9]{1,4}){3,8}", line.text.upper()):
        parts = re.split(r"[ \t]", hit[0])
        for end in range(len(parts), 0, -1):
            try:
                out.append(clean_iban("".join(parts[:end])))
                break
            except ValueError:
                continue
    # The older French number: bank, branch, account and a key that proves it.
    for hit in re.finditer(r"(?<!\w)(\d{5})\s?(\d{5})\s?(\d{11})\s?(\d\d)(?!\w)", line.text):
        bank, branch, number, proof = map(int, hit.groups())
        if number and 97 - (89 * bank + 15 * branch + 3 * number) % 97 == proof:
            rest = "".join(hit.groups())
            out.append(f"FR{98 - int(rest + '152700') % 97:02}{rest}")
    return out


def account(around):
    """(key, last characters) of the only account: the first IBAN outside of the bookings, or a number."""
    for line in around:
        for iban in ibans_in(line):
            return iban, iban[-4:]
    for line in around:
        if hit := NUMBER.search(line.low):
            number = re.sub(r"\W", "", hit[1]).upper()
            return f"file:{number}", number[-4:]
    raise Failed("the PDF does not name its account")


def one_of(overview, title, closing, amounts):
    """The same for one of several accounts: what stands over its table, or what the overview says has this balance.

    IBANs in the bookings of the account before it belong to other people.
    """
    listed = [line for line in overview if any(s.value == abs(closing) for s in amounts(line))]
    page = [line for line in title if line.page == title[-1].page]
    over, near, told = ({iban for line in where for iban in ibans_in(line)} for where in (title, page, listed))
    for found in (told, over, near) if title[:len(overview)] == overview else (over, near, told):
        if len(found) == 1:
            iban = found.pop()
            return iban, iban[-4:]
    if len(listed) == 1 and not told:  # a card has a number, but no IBAN
        name = re.sub(r"\W", "", listed[0].text[:amounts(listed[0])[-1].start]).upper()
        if re.search(r"\d{4}$", name):
            return f"file:{name}", name[-4:]
    # Some have no number at all, only the name their owner gave them.
    names = {" ".join(hit[1].split()) for line in page if (hit := NAMED.match(line.text))}
    if not (over or near or told) and len(names) == 1:
        name = names.pop()[:60]
        return f"file:{name}", name
    raise Failed("the PDF does not say which of its accounts is which")


def currency(lines, table):
    for _, _, _, line in table.balances:
        if hit := CURRENCY.search(line.text):
            return hit[1]
    text = "\n".join(line.text for line in lines)
    if "€" in text or "¤" in text or re.search(r"\beuros?\b", text, re.I) or "EUR" in text:
        return "EUR"
    if hit := CURRENCY.search(text):
        return hit[1]
    raise Failed("the PDF does not name its currency")
