"""Where bookings, balances and prices come from besides the ledger.

One module per kind of source. A source only reports what it sees now; feed.py
stores it, removes duplicates and shows the rest. The contract:

- `fetch` is a plain function and runs in a thread of its own. It reports the
  complete state, never "what is new": the same call twice gives the same rows.
- It returns `Found`, or raises `NeedsYou` when a person has to do something, or
  `Failed` with one sentence for that person. Any other exception is a bug.
- `config` holds the values of `fields`. `memory` is a dict of the source's own
  that is kept as JSON between runs (cursors, a session, a bank's system id).
- Nothing secret goes into a message, an exception or the log.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

COINS, OWN = "coins", "own"  # coins were bought or sold, "coins BTC 0.01" if known; it moved between own accounts


@dataclass(frozen=True)
class Row:
    """One booking as the bank reports it, seen from the account: negative is money that left."""

    day: date
    amount: Decimal
    payee: str = ""  # who is on the other side, "" if unknown
    note: str = ""  # purpose, remittance text
    ref: str = ""  # the bank's own id, only if it stays the same in every fetch
    iban: str = ""  # of the other side
    pending: bool = False  # the bank has not booked it for good
    became: str = ""  # where the money went or came from, if not spent: COINS, OWN or the ISIN of a share


@dataclass
class Statement:
    """What a source says about one account."""

    key: str  # what the source calls it: the IBAN if there is one
    name: str  # for people, e.g. "Checking 1234"
    rows: list[Row] = field(default_factory=list)
    since: date | None = None  # from this day on the rows are complete; None: they are not
    until: date | None = None  # up to this day; None: up to now
    balance: Decimal | None = None  # of booked rows
    balance_day: date | None = None  # the balance is of the end of this day; None: now
    currency: str = "EUR"
    account: str = ""  # of the ledger, if the user's settings name it


@dataclass
class Wallet:
    """Coins or shares held somewhere. `rows` are changes in units, if the source knows them."""

    key: str
    name: str
    currency: str  # BTC, XMR, ...
    units: Decimal
    rows: list[Row] = field(default_factory=list)
    account: str = ""  # of the ledger, if it already counts these coins


@dataclass(frozen=True)
class Price:
    currency: str
    price: Decimal  # in euros
    day: date


@dataclass
class Paper:
    """A statement as the bank issued it."""

    key: str  # of the account, as in Statement
    name: str
    content: bytes
    since: date
    until: date


@dataclass
class Bill:
    """A bill for something that was paid."""

    id: str  # follows from the content
    name: str
    pages: int
    content: bytes
    about: dict  # day, sender, sender_name, amounts and foreign, see bills.py


@dataclass
class Found:
    statements: list[Statement] = field(default_factory=list)
    wallets: list[Wallet] = field(default_factory=list)
    prices: list[Price] = field(default_factory=list)
    papers: list[Paper] = field(default_factory=list)
    bills: list[Bill] = field(default_factory=list)
    note: str = ""  # one sentence worth telling, e.g. "The bank wants a new consent on 27 May."
    soon: float | None = None  # minutes until the next run, if there is more to do before the usual time
    missing: str = ""  # what did not come although the rest did, e.g. "The savings account is unavailable."


class Failed(Exception):
    """It did not work. The text is one plain sentence for the user."""

    soon = None  # minutes until the next try, if that is before the usual time


class NotStatement(Failed):
    """The document could be read, but it is something else: an invoice, a letter."""


class Busy(Failed):
    """Nothing is wrong, there was just no room for it at the moment."""

    soon = 30


class NeedsYou(Exception):  # noqa: N818
    """Only a person can go on. The next `fetch` gets the answer."""

    def __init__(self, question, *, kind="confirm", link=None):
        """kind: "confirm" (done in another app, then go on), "code" (type something), "link" (open it)."""
        super().__init__(question)
        self.question, self.kind, self.link = question, kind, link


@dataclass(frozen=True)
class Field:
    """One value the user gives. The form is made from these."""

    name: str
    label: str
    kind: str = "text"  # text, secret, number, choice, lines (a text of several lines)
    hint: str = ""
    needed: bool = True
    choices: tuple[tuple[str, str], ...] = ()  # (value, label)
    default: str = ""


class Source(ABC):
    kind: str  # the module's short name, stays for ever
    title: str  # "Bank (FinTS)"
    about: str  # one sentence: what you get and what you need
    site: str = ""  # whose logo stands for it
    every: int = 360  # minutes between two runs
    fields: tuple[Field, ...] = ()
    address: tuple[str, ...] = ("url", "server")  # with another value here, the secrets have to be entered again
    rare: bool = False  # a restart of the app is no reason to run

    def __init__(self, config: dict, memory: dict):
        self.config, self.memory = config, memory

    def check(self):  # noqa: B027
        """Raises Failed if the values cannot be right. Called before they are stored."""

    @abstractmethod
    def fetch(self, since: date, answer: str | None = None) -> Found:
        """Everything from `since` on, or as far back as the source goes.

        `answer` is what the user said to the last `NeedsYou`: the code, or "" for "done".
        For kind "link" it is the query string the link came back with.
        """
