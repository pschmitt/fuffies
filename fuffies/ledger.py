"""A Beancount ledger as plain bookings.

The ledger is the source of truth and is never written. Own accounts live under
Assets:, shared ones under Assets:Joint:, and money whose other side is not on
file under Equity:Unmatched:.
"""

import hashlib
import json
import re
import subprocess
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

BASE = "EUR"
JOINT = "Joint"
ZERO = Decimal(0)
UNCATEGORISED = "Uncategorized"


class Posting(NamedTuple):
    account: str
    number: Decimal
    currency: str
    value: Decimal | None  # in the base currency, at cost


@dataclass(frozen=True)
class Split:
    kind: str  # "expense" or "income"
    shared: bool
    category: str
    amount: Decimal  # positive: spent (expense) or received (income)


@dataclass
class Booking:
    id: str
    day: date
    payee: str
    note: str
    kind: str  # expense, income, shared, transfer, invest, unmatched, opening
    amount: Decimal  # effect on the money of the side it is shown for
    shared: bool  # happened on a shared account only
    accounts: list[str]
    splits: list[Split] = field(default_factory=list)
    order: int = 0
    was: str | None = None  # id of the provisional booking this one replaced
    pending: bool = False
    units: dict[str, Decimal] = field(default_factory=dict)  # coins and shares that moved
    effect: dict[str, Decimal] = field(default_factory=dict)  # account -> euros
    iban: str = ""  # of the other side, if anybody said it
    own: bool = False  # between the user's accounts, though the other one is not known yet


def humanise(name):
    """FlowersAndGifts -> Flowers and gifts, DKB:Visa -> DKB visa."""
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name.replace(":", " "))
    first, *rest = words.split(" ") or [""]
    return " ".join([first, *(word if word.isupper() else word.lower() for word in rest)])


def spaced(name):
    """A proper name keeps its capitals: TradeRepublic -> Trade Republic."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name.replace(":", " "))
    return re.sub(r"\b(?:Pay Pal|Bourso Bank)\b", lambda m: m[0].replace(" ", ""), text)


CASH = "CashWithdrawals"  # a category every ledger gets


def is_shared(account):
    return account.split(":")[1:2] == [JOINT]


def category_of(account):
    parts = account.split(":")[1:]
    if parts[:1] == [JOINT]:
        parts = parts[1:]
    return ":".join(parts)


IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")


def iban_in(text):
    """The IBAN a text names, "" if there is none or more than one."""
    found = set()
    for given in IBAN.findall(text) if text else ():
        given = given.replace(" ", "")
        # The words after it may look like a part of it, the check digits tell.
        for end in range(len(given), 14, -1):
            if int("".join(str(int(c, 36)) for c in given[4:end] + given[:4])) % 97 == 1:
                found.add(given[:end])
                break
    return found.pop() if len(found) == 1 else ""


def to_booking(row, order):
    day, payee, note, given, was, pending, postings, iban = row
    postings = [Posting(a, Decimal(n), c, None if v is None else Decimal(v)) for a, n, c, v in postings]
    assets = [p for p in postings if p.account.startswith(("Assets:", "Liabilities:"))]
    cash = [p for p in assets if p.currency == BASE]
    held = [p for p in assets if p.currency != BASE]
    own = sum((p.number for p in cash if not is_shared(p.account)), ZERO)
    joint = sum((p.number for p in cash if is_shared(p.account)), ZERO)
    equity = [p.account for p in postings if p.account.startswith("Equity:")]

    splits = []
    for p in postings:
        root = p.account.split(":", 1)[0]
        if root in ("Expenses", "Income") and p.value:
            splits.append(Split(
                "expense" if root == "Expenses" else "income", is_shared(p.account),
                category_of(p.account), p.value if root == "Expenses" else -p.value))

    touches_own = any(not is_shared(p.account) for p in assets)
    touches_joint = any(is_shared(p.account) for p in assets)
    shared = touches_joint and not touches_own
    amount = joint if shared else own

    if equity:
        kind = "unmatched" if any(":Unmatched" in a for a in equity) else "opening"
    elif held and cash:
        kind = "invest"
    elif any(s.kind == "income" for s in splits):
        kind = "income"
        if not cash:
            amount = sum((s.amount for s in splits if s.kind == "income"), ZERO)
    elif splits:
        kind = "expense"
        if not cash:
            amount = -sum((s.amount for s in splits), ZERO)
    elif touches_own and touches_joint:
        kind = "shared"
    else:
        kind = "transfer"
        amount = sum((p.value for p in assets if p.value and p.value > 0), ZERO)

    units = {}
    for p in held:
        if abs(p.number) > abs(units.get(p.currency, ZERO)):
            units[p.currency] = abs(p.number) if kind == "transfer" else p.number
    if not given:
        given = "x-" + hashlib.sha256(json.dumps([day, payee, note, row[6]]).encode()).hexdigest()[:20]
    ordered = sorted(assets, key=lambda p: p.number > 0)
    effect = {}
    for p in cash:
        effect[p.account] = effect.get(p.account, ZERO) + p.number
    return Booking(
        id=str(given), day=date.fromisoformat(day), payee=(payee or "").strip(), note=(note or "").strip(),
        kind=kind, amount=amount, shared=shared, accounts=list(dict.fromkeys(p.account for p in ordered)),
        splits=splits, order=order, was=str(was) if was else None, pending=pending, units=units, effect=effect,
        iban=iban_in(iban) or iban_in(note or "")), postings


class Position:
    """One currency in one account: units and cost at the end of every month something moved."""

    def __init__(self):
        self.months, self.units, self.cost = [], [], []

    def add(self, month, units, cost):
        if not self.months or self.months[-1] != month:
            self.months.append(month)
            self.units.append(self.units[-1] if self.units else ZERO)
            self.cost.append(self.cost[-1] if self.cost else ZERO)
        self.units[-1] += units
        self.cost[-1] += cost

    def at(self, month=None):
        index = len(self.months) if month is None else bisect_right(self.months, month)
        return (self.units[index - 1], self.cost[index - 1]) if index else (ZERO, ZERO)


# For people without a ledger: what bookings from their banks can be.
STARTER = [*(f"Expenses:{name}" for name in (
    "Cash", "Children", "Clothing", "Entertainment", "Fees", "GiftsAndDonations", "Groceries", "HealthAndDrugstore",
    "HomeAndGarden", "Housing", "Insurance", "Restaurants", "Shopping", "Sports", "Subscriptions", "Taxes",
    "TelephoneAndInternet", "Transport", "Travel", "Uncategorized", "Utilities")),
    *(f"Income:{name}" for name in ("Benefits", "Gifts", "Interest", "Other", "Refunds", "Salary", "Uncategorized"))]


def dump(path):
    """The ledger as the reader program prints it. Without a ledger the app starts empty."""
    if path is None or not Path(path).exists():
        return {"errors": [], "files": [], "opened": STARTER, "closed": [], "prices": [], "transactions": []}
    run = subprocess.run([sys.executable, "-m", "fuffies.reader", str(path)],  # noqa: S603
                         capture_output=True, timeout=180, check=False)
    if run.returncode:
        raise RuntimeError(f"cannot read the ledger: {run.stderr.decode(errors='replace')[-300:]}")
    return json.loads(run.stdout)


class Ledger:
    """One loaded state of the ledger."""

    def __init__(self, path):
        raw = dump(path)
        self.errors, self.files = raw["errors"], raw["files"]
        # Both are common, and no ledger of a bank export has an account for them.
        self.categories = {"expense": {CASH}, "income": {"Reimbursements"}}
        for account in raw["opened"]:
            root = account.partition(":")[0]
            if root in ("Expenses", "Income"):
                self.categories["expense" if root == "Expenses" else "income"].add(category_of(account))
        self.closed = set(raw["closed"])
        self.names = raw.get("names", {})  # of coins and shares, where the ledger tells
        self.prices = defaultdict(lambda: ([], []))
        for day, currency, number in sorted(raw["prices"]):
            days, numbers = self.prices[currency]
            days.append(day)
            numbers.append(Decimal(number))
        self.first, self.last, self.bookings = {}, {}, []
        self.moves = defaultdict(list)  # account -> [(booking, euros)]
        self.bought = defaultdict(list)  # coin or share -> [(day, price of one)], from what was paid
        self.since = {}  # coin or share -> day it was first held
        self.positions = defaultdict(lambda: defaultdict(Position))
        seen = Counter()
        for order, row in enumerate(raw["transactions"]):  # the reader prints them by date
            booking, postings = to_booking(row, order)
            seen[booking.id] += 1
            if seen[booking.id] > 1:
                booking.id += f"-{seen[booking.id]}"
            self.bookings.append(booking)
            cash, units, paid = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)
            for p in postings:
                if p.account.startswith(("Assets:", "Liabilities:")):
                    if p.currency == BASE:
                        cash[p.account] += p.number
                    else:
                        units[p.currency] += p.number
                        paid[p.currency] += p.value or ZERO
                    self.positions[p.account][p.currency].add(row[0][:7], p.number, p.value or ZERO)
                    self.first.setdefault(p.account, row[0])
                    self.last[p.account] = row[0]
            for account, number in cash.items():
                if number:
                    self.moves[account].append((booking, number))
            for currency, count in units.items():
                self.since.setdefault(currency, row[0])
                # Nothing is left of a move between own accounts, and cents for a crumb say little about the price.
                if count > 0 and paid[currency] >= 1 and booking.kind != "opening":
                    self.bought[currency].append((row[0], paid[currency] / count))
        self.accounts = sorted(self.positions)
        self.holding_accounts = {a for a, held in self.positions.items() if set(held) - {BASE}}
        self.by_id = {b.id: b for b in self.bookings}

    def price(self, currency, month=None):
        """Last known price, and its day, at the end of a month."""
        if currency not in self.prices:
            return None, None
        days, numbers = self.prices[currency]
        index = len(days) if month is None else bisect_right(days, f"{month}-31")
        return (numbers[index - 1], days[index - 1]) if index else (None, None)

    def holdings(self, account, month=None):
        """[(currency, units, cost, price, day of the price, value)]; without a price the cost counts."""
        out = []
        for currency, position in self.positions[account].items():
            units, cost = position.at(month)
            if not units:
                continue
            price, day = (Decimal(1), None) if currency == BASE else self.price(currency, month)
            out.append((currency, units, cost, price, day, cost if price is None else units * price))
        return out

    def balance(self, account, month=None):
        return sum((h[5] for h in self.holdings(account, month)), ZERO)
