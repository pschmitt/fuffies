"""Bills that came by email, and the payment each one belongs to.

Three things have to agree: who sent the email, when, and the amount in the file.
A bill in another currency has no such amount; there the rate has to be plausible
and the payment has to be close. In doubt a payment has no bill.
"""

import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import lru_cache
from typing import NamedTuple

from .contacts import fold
from .logos import compact, could_be_person, embedded, famous, query

BEFORE, AFTER = 12, 45  # days: a receipt comes after the payment, an invoice before it
CLOSE = 6  # days, when the amount proves nothing
# Anybody has an address there.
PEOPLE = frozenset("""gmail googlemail gmx web outlook hotmail live msn yahoo icloud me mac mailbox posteo proton
    protonmail aol freenet arcor laposte orange free wanadoo sfr""".split())
# The name of the sender says who it is.
SENDS_FOR_OTHERS = frozenset("""stripe paypal sendgrid mailgun mailchimp amazonses shopify paddle fastspring zendesk
    freshdesk billbee sevdesk lexoffice klarna""".split())
PLAIN = frozenset("""gmbh limited group holding company international europe european deutschland germany german
    deutsche france french technologies technology services
    service online shop store markt market versand handel vertrieb
    rechnung rechnungen invoice invoices billing kunden kundenservice support noreply info team bestellung order
    berlin paris london hamburg payment payments zahlung digital media software systems solutions global world
    haus home food restaurant hotel apotheke versicherung versicherungen allgemeine bank energie mobile royal
    union general national first city stadt club lieferservice google play""".split())
AMOUNT = re.compile(r"(?<![\d.,])(\d{1,3}(?:[., '\u00a0\u202f’]\d{3})+|\d+)[.,](\d{2})(?![\d%]|[.,]\d)")
EUROS = re.compile(r"€|\bEUR\b|\bEuro\b")
# What a unit of it has cost in euros in the last years, a bank's fee included.
RATES = {"USD": (.68, 1.1), "GBP": (1.05, 1.5), "CHF": (.78, 1.15), "CAD": (.55, .82), "AUD": (.5, .78)}
SIGN = {"US$": "USD", "$": "USD", "£": "GBP"}
SIGNS = r"US\$|\$|£|\bUSD\b|\bGBP\b|\bCHF\b|\bCAD\b|\bAUD\b"
MONEY = re.compile(rf"({SIGNS})[ \u00a0]*((?:\d[\d.,']*)?\d[.,]\d{{2}})(?!\d)"
                   rf"|(?<![\d.,])((?:\d[\d.,']*)?\d[.,]\d{{2}})[ \u00a0]*({SIGNS})")
SUM = re.compile(r"total|paid|due\b|charged|amount|betrag|summe|montant", re.IGNORECASE)
IS_BILL = re.compile(r"invoice|receipt|rechnung|quittung|beleg|facture|re[çc]u\b|ticket|order|bestell",
                     re.IGNORECASE)


def site(address):
    """The part of a mail address that names the company: billing@mail.example.co.uk is example."""
    parts = address.rpartition("@")[2].strip("> ").lower().split(".")
    if len(parts) > 2 and len(parts[-2]) <= 3 and len(parts[-1]) == 2:
        parts.pop()
    return parts[-2] if len(parts) > 1 else ""


@lru_cache(20_000)
def marks(name):
    """Words that tell a company from others, and the name of its website."""
    words = {w for w in fold(query(name)).split() if len(w) > 2 and w not in PLAIN}
    sites = {site(f"@{d}") for d in (famous(name), embedded(name)) if d}
    return frozenset(words), frozenset(sites), compact(query(name)), could_be_person(name)


@lru_cache(20_000)
def sender(address, name):
    own = site(address)
    words = frozenset(w for w in re.findall(r"[a-z0-9]{3,}", fold(name or "")) if w not in PLAIN)
    return own, words


def from_company(address, name, payee):
    """Did the company that was paid send this email?"""
    own, said = sender(address, name)
    if not own or own in PEOPLE:
        return False
    words, sites, whole, person = marks(payee)
    bare = own.replace("-", "")
    if own in sites or bare in words or bare == whole:
        return True
    if person:  # a shared surname is not enough
        return False
    if words & said:
        return True
    if own in SENDS_FOR_OTHERS:
        return False
    return len(bare) > 4 and bare in whole or any(len(w) > 4 and w in bare for w in words)


def figures(text):
    """Every amount in a text, in cents."""
    return {int(re.sub(r"\D", "", whole) + part) for whole, part in AMOUNT.findall(text)}


def foreign(text):
    """(currency, the sums in cents) of a file that is made out in another currency, else None."""
    if EUROS.search(text):
        return None
    lines = [[(SIGN.get(a or d, a or d), n) for a, b, c, d in MONEY.findall(line) for n in figures(b or c)]
             for line in text.splitlines()]
    found = [m for line in lines for m in line]
    if not found:
        return None
    currency = Counter(c for c, _ in found).most_common(1)[0][0]
    sums = [m for line, text in zip(lines, text.splitlines(), strict=True) if SUM.search(text) for m in line]
    return [currency, sorted({n for c, n in sums or found if c == currency and n})[-20:]]


def facts(text, name=""):
    """What counts of a file."""
    return {"amounts": sorted(figures(text))[-400:],
            "foreign": foreign(text) if IS_BILL.search(f"{name} {text}") else None}


class Payment(NamedTuple):
    id: str
    day: date
    cents: int
    names: tuple  # of who was paid: the bank's and the user's


def distance(day, mail):
    """Payments follow bills more often than the other way round."""
    gap = (day - mail).days
    return gap if gap >= 0 else -2 * gap


class Payments:
    """Every payment, by its amount and by its day."""

    def __init__(self, payments):
        self.by_cents, self.by_day = defaultdict(list), defaultdict(list)
        for p in payments:
            self.by_cents[p.cents].append(p)
            self.by_day[p.day].append(p)

    def fitting(self, bill):
        """The payments a bill may belong to, the best one first."""
        mail, out = date.fromisoformat(bill["day"]), {}
        # A dollar is no euro, even if the figure is the same.
        for cents in () if bill["foreign"] else bill["amounts"]:
            for p in self.by_cents.get(cents, ()) if cents else ():
                if -BEFORE <= (p.day - mail).days <= AFTER:
                    out[p.id] = distance(p.day, mail), p
        if bill["foreign"]:
            low, high = RATES[bill["foreign"][0]]
            for p in self.near(mail, CLOSE, CLOSE):
                if any(low <= p.cents / n <= high for n in bill["foreign"][1]):
                    out[p.id] = distance(p.day, mail), p
        return [p for _, p in sorted(out.values(), key=lambda f: f[0])
                if any(from_company(bill["sender"], bill["sender_name"], name) for name in p.names)]

    def near(self, mail, before=BEFORE, after=AFTER):
        return [p for n in range(-before, after + 1) for p in self.by_day.get(mail + timedelta(days=n), ())]

    def of_sender(self, mail, address, name):
        """How many payments around that day went to who sent the email. If none, nobody needs to open it."""
        if site(address) in PEOPLE:
            return 0
        return sum(any(from_company(address, name, n) for n in p.names) for p in self.near(mail))


def assign(bills, payments, refused=frozenset()):
    """{id of a payment: its bills}. `refused`: (bill, payment) the user said do not belong together."""
    known, out = Payments(payments), defaultdict(list)
    for bill in bills:
        for p in known.fitting(bill):
            if (bill["id"], p.id) not in refused:
                out[p.id].append(bill)
                break
    return dict(out)
