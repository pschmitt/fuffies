"""The numbers the app shows, computed from the ledger and the user's choices."""

import calendar
import csv
import io
import statistics
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from functools import cached_property

from . import loans
from .bills import Payment, assign
from .contacts import Book, match_key
from .ledger import BASE, CASH, UNCATEGORISED, ZERO, Ledger, Split, humanise, is_shared, spaced
from .links import funded, likely
from .logos import could_be_person, payees
from .names import by_bank, is_cash, plain_name
from .patterns import Guess, add_months, payee_key, recurring, rhythms
from .sources.prices import coin_name

NOTE = 50
OWN_MOVE = "Transfer"  # chosen instead of a category: money between the user's own accounts
SHARED_CATEGORY = "SharedAccount"
SPENT, EARNED = "spent", "earned"  # filters: all that counts, like the fee in a purchase of shares
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
          "december")


@dataclass
class Decisions:
    """What the user decided; see store.py."""

    choices: dict = field(default_factory=dict)
    rules: dict = field(default_factory=dict)
    limits: dict = field(default_factory=dict)
    goals: list = field(default_factory=list)
    allowance: float | None = None
    contacts: list = field(default_factory=list)
    accounts: dict = field(default_factory=dict)  # ledger account -> name, logo, picture
    loans: list = field(default_factory=list)  # {"id", "terms"}; see loans.py
    refused: list = field(default_factory=list)  # (bill, booking) that do not belong together
    comments: list = field(default_factory=list)  # {"id", "booking", "text", "by", "author", "at", "edited"}
    links: list = field(default_factory=list)  # (booking, booking, whether they belong together)
    count_property: bool = False  # property minus loans counts in what the user owns


@dataclass
class Live:
    """What sources report beyond the ledger; see feed.py."""

    bookings: list = field(default_factory=list)
    was: dict = field(default_factory=dict)  # ledger booking -> id it had while it was provisional
    wallets: list = field(default_factory=list)
    coins: dict = field(default_factory=dict)  # ledger account -> currency -> [(day, units) lists], what is there now
    prices: dict = field(default_factory=dict)  # currency -> [(day, price)], oldest first
    openings: dict = field(default_factory=dict)  # accounts the ledger does not have -> [(day, euros beyond bookings)]
    closed: dict = field(default_factory=dict)  # those of them that do not exist any more -> day
    ibans: dict = field(default_factory=dict)  # ledger booking -> IBAN of the other side a source told
    unlisted: dict = field(default_factory=dict)  # account -> euros its bank has beyond all bookings
    settled: set = field(default_factory=set)  # ledger bookings a live one shows with both sides
    names: dict = field(default_factory=dict)  # booking -> payee, where the bank only names PayPal or the like


def shift(month, by):
    year, number = map(int, month.split("-"))
    index = year * 12 + number - 1 + by
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def euro(value):
    return float(round(value, 2))


def total(values):
    return sum(values, ZERO)


def ranked(amounts, name):
    return [{"id": c, "name": name(c), "amount": euro(v)} for c, v in sorted(amounts.items(), key=lambda i: -i[1]) if v]


def cost_now(units, cost, now, price):
    """What a coin or share cost when the source knows of more or less than the ledger. A little more, such as
    staking income or a new purchase, counts at today's price, so it adds no gain. A sale takes its part of the cost."""
    if not cost or units <= 0 or abs(now - units) > units / 4:
        return None  # too much is unknown
    return cost + (now - units) * price if now > units else cost * now / units


class Views:
    def __init__(self, ledger: Ledger, decided: Decisions | None = None, live: Live | None = None, today=None,
                 logos=None, bills=()):
        self.all_bills = bills
        self.ledger, self.decided, self.live = ledger, decided or Decisions(), live or Live()
        self.today = today or date.today()
        self.month = self.today.strftime("%Y-%m")
        self.origin, self.contacts = {}, {}  # by booking
        self.cash = set()  # banknotes from a machine
        self.moved = {}  # what a booking was before the user called it a transfer
        self.book = Book(self.decided.contacts, self.decided.accounts, logos)
        listed = [b for b in ledger.bookings if b.id not in self.live.settled]
        names = self.live.names
        self.bookings = [self._apply(replace(b, payee=names[b.id]) if b.id in names else b)
                         for b in [*listed, *self.live.bookings]]
        self.bookings.sort(key=lambda b: (b.day, b.order), reverse=True)
        self.by_id = {b.id: b for b in self.bookings}
        self.by_month = defaultdict(list)
        for booking in self.bookings:
            self.by_month[booking.day.strftime("%Y-%m")].append(booking)
        self.first_month = min(self.by_month, default=self.month)
        self.provisional = defaultdict(list)  # account -> [(month, euros)]
        self.first, self.last = dict(ledger.first), dict(ledger.last)
        for b in sorted(self.live.bookings, key=lambda b: b.day):
            for account, amount in b.effect.items():
                self.provisional[account].append((b.day.strftime("%Y-%m"), amount))
                self.first.setdefault(account, b.day.isoformat())
                self.last[account] = max(self.last.get(account, ""), b.day.isoformat())
        for account in self.live.openings:
            self.first.setdefault(account, self.today.isoformat())
            self.last.setdefault(account, self.today.isoformat())
        self.account_names = sorted({*ledger.accounts, *self.live.openings})

    def names_of(self, booking):
        """Every id a booking has had: a choice made while it was provisional stays."""
        return [booking.id, *(booking.was or "").split(), *(self.live.was.get(booking.id) or "").split()]

    @cached_property
    def comments(self):
        """{id of a booking: its comments, oldest first}, also those from when it was provisional."""
        said, out = {c["booking"] for c in self.decided.comments}, {}
        if not said:
            return out
        now = {i: b.id for b in self.bookings for i in self.names_of(b) if i in said}
        for c in self.decided.comments:
            out.setdefault(now.get(c["booking"]), []).append({k: v for k, v in c.items() if k != "booking"})
        return out

    @cached_property
    def funds(self):
        """{money that came in for a purchase: the purchase}, like the debit of a bank for PayPal."""
        return {money.id: bought for bought, money in funded(self.bookings)}

    @cached_property
    def links(self):
        """{booking: {linked booking: whether the user linked them}}."""
        said = {i for one, other, _ in self.decided.links for i in (one, other)}
        now = {i: b.id for b in self.bookings for i in self.names_of(b) if i in said} if said else {}
        pairs = {frozenset((money, bought.id)): False for money, bought in self.funds.items()}
        for one, other, joined in self.decided.links:
            both = frozenset((now.get(one), now.get(other)))
            if None in both or len(both) < 2:
                continue  # gone, or one booking by now
            if joined:
                pairs[both] = True
            else:
                pairs.pop(both, None)
        out = defaultdict(dict)
        for (one, other), by_user in pairs.items():
            out[one][other] = out[other][one] = by_user
        return dict(out)

    def linked(self, b):
        """Oldest first."""
        found = [(self.by_id[i], by_user) for i, by_user in self.links.get(b.id, {}).items()]
        return [{**self.as_json(x), "byUser": by_user}
                for x, by_user in sorted(found, key=lambda f: (f[0].day, f[0].order))]

    def likely_links(self, b):
        return [self.as_json(x) for x in likely(b, self.bookings, self.links.get(b.id, ()))]

    @cached_property
    def payments(self):
        """What was paid to others, for finding the bills."""
        out = []
        for b in self.bookings:
            if b.kind == "expense" and b.amount < 0:
                names = {b.payee, b.note if not b.payee else "", self.name_of(b)} - {"", "No name"}
                out.append(Payment(b.id, b.day, round(-b.amount * 100), tuple(names)))
        return out

    @cached_property
    def bills(self):
        refused = set(self.decided.refused)
        if refused:  # said about a payment while it was provisional
            wanted = {i for _, i in refused}
            now = {i: b.id for b in self.bookings for i in self.names_of(b) if i in wanted}
            refused = {(bill, now.get(i, i)) for bill, i in refused}
        return assign(self.all_bills, self.payments, refused)

    def bills_of(self, b):
        """The bills of a payment. Of two files with one name the later one counts."""
        found = {x["name"]: x for x in sorted(self.bills.get(b.id, ()), key=lambda x: x["day"])}
        return [{"id": x["id"], "name": x["name"], "pages": x["pages"], "date": x["day"],
                 "from": x["sender_name"] or x["sender"]} for x in found.values()]

    def iban_of(self, booking):
        return booking.iban or self.live.ibans.get(booking.id, "")

    def name_of(self, booking):
        contact = self.contacts.get(booking.id)
        if contact:
            return contact["name"]
        if booking.id in self.cash:
            return "Cash withdrawal"
        name = plain_name(booking.payee) or plain_name(booking.note)
        if not name and booking.own:  # only the purchase says what the money is for
            bought = self.funds.get(booking.id)
            return f"Top-up for {self.name_of(bought)}" if bought else "Top-up" if booking.amount > 0 else "Withdrawal"
        return name or "No name"

    def _apply(self, booking):
        contact = self.book.find(booking.payee or booking.note, self.iban_of(booking))
        if contact:
            self.contacts[booking.id] = contact
        if booking.amount < 0 and booking.kind in ("expense", "unmatched") and is_cash(booking.payee, booking.note):
            booking = self._withdrawn(booking)
        if booking.kind not in ("expense", "income") or not booking.splits:
            return booking
        chosen = next((self.decided.choices[i] for i in self.names_of(booking) if i in self.decided.choices), None)
        category = chosen or self.decided.rules.get((booking.kind, payee_key(booking.payee)))
        if category is None and contact:
            category = self.decided.rules.get((booking.kind, f"contact:{contact['id']}"))
        if category is None:
            return booking
        if category == OWN_MOVE:
            self.origin[booking.id], self.moved[booking.id] = "own", booking.kind
            return replace(booking, kind="unmatched", own=True, splits=[])
        self.origin[booking.id] = "you" if chosen else "rule"
        main = max((s for s in booking.splits if s.kind == booking.kind), key=lambda s: abs(s.amount))
        return replace(booking, splits=[replace(s, category=category) if s is main else s for s in booking.splits])

    def _withdrawn(self, booking):
        """Money from a cash machine is spent: nobody tells where the banknotes go."""
        if booking.kind == "unmatched" and not booking.own and len(booking.accounts) == 1:
            split = Split("expense", booking.shared, CASH, -booking.amount)
            booking = replace(booking, kind="expense", splits=[split])
        elif booking.kind == "expense" and len(booking.splits) == 1 and booking.splits[0].category == UNCATEGORISED:
            booking = replace(booking, splits=[replace(booking.splits[0], category=CASH)])
        if booking.kind == "expense":
            self.cash.add(booking.id)
        return booking

    # --- one month ---------------------------------------------------------

    def flows(self, month, until_day=31):
        """Own money in one month: income, spending by category, put aside."""
        income, spent = defaultdict(Decimal), defaultdict(Decimal)
        invested = ZERO
        for b in self.by_month.get(month, ()):
            if b.day.day > until_day or b.shared:
                continue
            for s in b.splits:
                (income if s.kind == "income" else spent)[s.category] += s.amount
            if b.kind == "shared":
                spent[SHARED_CATEGORY] -= b.amount
            elif b.kind == "invest":
                invested -= b.amount
        return income, spent, invested

    def shared_flows(self, month):
        income, spent, paid_in = defaultdict(Decimal), defaultdict(Decimal), ZERO
        for b in self.by_month.get(month, ()):
            if b.shared:
                for s in b.splits:
                    (income if s.kind == "income" else spent)[s.category] += s.amount
            elif b.kind == "shared":
                paid_in -= b.amount
        return income, spent, paid_in

    def allowance(self, month):
        """What a month may cost: set by the user, else what came in, a bonus included.

        While the month runs and its salary may still come, it is the usual income if that is more.
        """
        if self.decided.allowance is not None:
            return Decimal(self.decided.allowance), "set"
        income = total(self.flows(month)[0].values())
        if month < self.month:
            return income, "income"
        past = [total(self.flows(shift(month, -n))[0].values()) for n in range(1, 7)]
        past = [value for value in past if value > 0]
        usual = Decimal(statistics.median(past)) if past else ZERO
        return (income, "income") if income >= usual else (usual, "usual")

    def summary(self, month):
        income, spent, invested = self.flows(month)
        current = month == self.month
        days = calendar.monthrange(*map(int, month.split("-")))[1]
        day = self.today.day if current else days
        by_now = [self.flows(shift(month, -n), day if current else 31)[1] for n in range(1, 4)]
        until_now = total(total(m.values()) for m in by_now) / 3
        before = [self.flows(shift(month, -n))[1] for n in range(1, 4)]
        whole = total(total(m.values()) for m in before) / 3
        allowance, source = self.allowance(month)
        out = total(spent.values())
        due = [r for r in self.repeating if r["kind"] != "income" and self.today < r["next"]
               and r["next"].strftime("%Y-%m") == month] if current else []
        to_come = total(r["amount"] for r in due)
        joint_in, joint_out, paid_in = self.shared_flows(month)
        categories = ranked(spent, self.category_name)
        for c in categories:
            c["usual"] = euro(total(m[c["id"]] for m in before) / 3)
            c["limit"] = self.decided.limits.get(c["id"])
        # What makes the difference to those months, the biggest first.
        changes = {c: spent.get(c, ZERO) - total(m.get(c, ZERO) for m in by_now) / 3 for c in {*spent}.union(*by_now)}
        changes = sorted(((by, c) for c, by in changes.items() if abs(by) >= 25), key=lambda x: (-abs(x[0]), x[1]))[:5]
        return {
            "month": month, "today": self.today.isoformat(), "current": current, "day": day, "days": days,
            "allowance": euro(allowance), "allowanceSource": source, "note": NOTE,
            "spent": euro(out), "left": euro(allowance - out),
            "income": euro(total(income.values())), "invested": euro(invested),
            "usualByNow": euro(until_now),
            "changes": [{"id": c, "name": self.category_name(c), "by": euro(by)} for by, c in changes],
            "toCome": euro(to_come), "toComeCount": len(due),
            "expected": euro(out + max(whole - until_now, to_come)) if current else None,
            "categories": categories, "incomes": ranked(income, self.category_name),
            "shared": {
                "balance": euro(total(self.balance(a, month) for a in self.account_names if is_shared(a))),
                "spent": euro(total(joint_out.values())), "youPaidIn": euro(paid_in),
                "othersPaidIn": euro(total(joint_in.values())),
                "categories": ranked(joint_out, self.category_name)} if self.has_shared else None,
            "uncategorised": sum(1 for b in self.by_month.get(month, ()) if self.is_open(b)),
        }

    @cached_property
    def has_shared(self):
        return any(is_shared(a) for a in self.account_names)

    def months(self, count, until=None, category=None):
        until = until or self.month
        out = []
        for back in range(count - 1, -1, -1):
            month = shift(until, -back)
            income, spent, invested = self.flows(month)
            if category:
                spent, income = {category: spent.get(category, ZERO)}, {category: income.get(category, ZERO)}
            out.append({"month": month, "income": euro(total(income.values())),
                        "spent": euro(total(spent.values())), "invested": euro(invested)})
        return out

    # --- plan --------------------------------------------------------------

    @cached_property
    def repeating(self):
        return recurring(self.bookings, self.today)

    def fixed(self):
        """Regular payments and income, the biggest per year first."""
        def show(r):
            who = self.who(r["booking"])
            return {**{k: r[k] for k in ("key", "kind", "every", "count")}, **who,
                    **{k: r[k].isoformat() for k in ("last", "next", "since")},
                    "amount": euro(r["amount"]), "perYear": euro(r["perYear"]),
                    "before": euro(r["before"]) if r["before"] else None,
                    "categoryName": self.as_json(r["booking"])["categoryName"], "route": self.route(r["booking"])}
        costs = [r for r in self.repeating if r["kind"] != "income"]
        return {"items": [show(r) for r in self.repeating], "perMonth": euro(total(r["perYear"] for r in costs) / 12),
                "incomePerMonth": euro(total(r["perYear"] for r in self.repeating if r["kind"] == "income") / 12)}

    def budgets(self):
        """Every category with what it usually costs, and the limit the user gave it."""
        now = self.flows(self.month)[1]
        before = [self.flows(shift(self.month, -n))[1] for n in range(1, 7)]
        names = {*now, *(c for m in before for c in m), *self.decided.limits}
        rows = [{"id": c, "name": self.category_name(c), "spent": euro(now.get(c, ZERO)),
                 "usual": euro(total(m[c] for m in before) / 6), "limit": self.decided.limits.get(c)} for c in names]
        return sorted(rows, key=lambda r: (r["limit"] is None, -max(r["usual"], r["spent"])))

    def goals(self):
        own = [a for a in self.account_names if not is_shared(a) and not self.invested(a)]
        cash = total(self.balance(a) for a in own)
        out = []
        for goal in self.decided.goals:
            saved = self.balance(goal["account"]) if goal["account"] in self.account_names else cash
            missing = max(Decimal(str(goal["target"])) - saved, ZERO)
            left = None
            if goal["due"]:
                due = date.fromisoformat(goal["due"])
                left = max((due.year - self.today.year) * 12 + due.month - self.today.month, 1)
            out.append({**goal, "saved": euro(saved), "perMonth": euro(missing / left) if left and missing else None})
        return out

    def plan(self):
        return {"fixed": self.fixed(), "budgets": self.budgets(), "goals": self.goals()}

    # --- wealth ------------------------------------------------------------

    def price(self, currency, month=None):
        """The ledger's price, or a newer one from a source. (None, None) if nobody knows."""
        price, day = self.ledger.price(currency, month)
        known = self.live.prices.get(currency, ())
        index = len(known) if month is None else bisect_right(known, f"{month}-31", key=lambda p: p[0])
        if index and (day is None or known[index - 1][0] >= day):
            return known[index - 1][::-1]
        return price, day

    def prices(self, currency):
        """Every price there is of a coin or share, by day. What was paid fills the days without one."""
        days = dict(self.ledger.bought.get(currency, ()))
        days.update(zip(*self.ledger.prices.get(currency, ((), ())), strict=True))
        days.update(self.live.prices.get(currency, ()))
        return {"currency": currency, "prices": [[day, float(f"{days[day]:.6g}")] for day in sorted(days)]}

    def holdings(self, account, month=None):
        out, live = [], self.units(account, month)
        for currency, units, cost, price, day, _ in self.ledger.holdings(account, month):
            if currency != BASE:
                price, day = self.price(currency, month)
            now = live.pop(currency, units)
            if now != units and price is not None:
                units, cost = now, cost_now(units, cost, now, price)
            if units:
                out.append((currency, units, cost, price, day, cost if price is None else units * price))
        for currency, units in live.items():
            price, day = self.price(currency, month)
            if units and price is not None:
                out.append((currency, units, None, price, day, units * price))
        return out

    def invested(self, account):
        return account in self.ledger.holding_accounts or account in self.live.coins

    def units(self, account, month=None):
        """What sources say an account of the ledger holds. The past belongs to the ledger, up to its last booking."""
        out = {}
        for currency, wallets in self.live.coins.get(account, {}).items():
            known = [[u for day, u in days if month is None or day[:7] <= month] for days in wallets]
            booked = self.ledger.positions[account].get(currency)
            if (month or self.month) < self.month and (not all(known) or (booked and month <= booked.months[-1])):
                continue
            out[currency] = total(u[-1] if u else days[0][1] for u, days in zip(known, wallets, strict=True))
        return out

    def balance(self, account, month=None):
        extra = total(n for m, n in self.provisional.get(account, ()) if month is None or m <= month)
        if account not in self.ledger.positions:
            told = self.live.openings.get(account) or [("", ZERO)]
            return next((n for day, n in reversed(told) if month is None or day[:7] <= month), told[0][1]) + extra
        if month is None or month >= self.month:
            extra += self.live.unlisted.get(account, ZERO)
        return total(h[5] for h in self.holdings(account, month)) + extra

    def wealth(self, first=None, until=None):
        until, month = until or self.month, first or shift(self.month, -24)
        month, series = max(month, self.first_month), []
        while month <= until:
            cash = invested = joint = ZERO
            for account in self.account_names:
                value = self.balance(account, month)
                if is_shared(account):
                    joint += value
                elif self.invested(account):
                    invested += value
                else:
                    cash += value
            invested += total(self.wallet_value(w, month) for w in self.live.wallets)
            series.append({"month": month, "cash": euro(cash), "invested": euro(invested), "shared": euro(joint)})
            month = shift(month, 1)
        return series

    def money(self):
        """Cash and investments of the user alone, today. A loan does not make it less."""
        now = self.wealth(self.month)[-1]
        return euro(Decimal(str(now["cash"])) + Decimal(str(now["invested"])))

    def own(self):
        """Everything that is the user's alone, today."""
        more = loans.own_equity(self) if self.decided.count_property else ZERO
        return euro(Decimal(str(self.money())) + more)

    def wallet_value(self, wallet, month=None):
        """`wallet.days` holds (day, units) whenever the balance changed."""
        known = [units for day, units in wallet["days"] if month is None or day[:7] <= month]
        price, _ = self.price(wallet["currency"], month)
        return known[-1] * price if known and price is not None else ZERO

    def accounts(self):
        def held(rows):
            return [{"currency": c, "name": self.name_held(c), "icon": self.book.account_icon(c, self.name_held(c)),
                     "units": float(u), "cost": euro(cost) if cost else None,
                     "price": float(p) if p is not None else None, "priceDay": day, "value": euro(v)}
                    for c, u, cost, p, day, v in rows if c != BASE]
        out = []
        for account in self.account_names:
            parts = [p for p in account.split(":")[1:] if p != "Joint"]
            rows = self.holdings(account) if account in self.ledger.positions else []
            out.append({
                "id": account, "bank": spaced(parts[0]), "name": spaced(":".join(parts[1:]) or parts[0]),
                **self.look(account),
                "shared": is_shared(account), "atCost": any(h[0] != BASE and h[3] is None for h in rows),
                "invested": self.invested(account), "holdings": held(rows),
                "balance": euro(self.balance(account)),
                "closed": account in self.ledger.closed or account in self.live.closed,
                "inLedger": account in self.ledger.positions,
                "pending": euro(total(n for _, n in self.provisional.get(account, ()))),
                "unlisted": euro(self.live.unlisted.get(account, ZERO)),
                "first": self.first[account], "last": self.last[account]})
        for w in self.live.wallets:
            price, day = self.price(w["currency"])
            units, value = w["days"][-1][1], self.wallet_value(w)
            out.append({
                **self.look(w["id"], w["name"], w["currency"]), "id": w["id"], "bank": w["name"], "name": w["name"],
                "shared": False, "atCost": False, "invested": True,
                "holdings": held([(w["currency"], units, None, price, day, value)]), "balance": euro(value),
                "closed": False, "pending": 0, "unlisted": 0, "first": w["days"][0][0], "last": w["days"][-1][0]})
        return out

    def name_held(self, currency):
        """How a coin or share is called: the ledger may only repeat the short name."""
        name = self.ledger.names.get(currency)
        return name if name and name != currency else coin_name(currency) or currency

    def held_names(self):
        """Coins and shares there are now."""
        held = {h[0] for a in self.ledger.accounts for h in self.holdings(a)}
        held |= {w["currency"] for w in self.live.wallets}
        return [self.name_held(c) for c in sorted(held - {BASE}) if self.name_held(c) != c]

    def look(self, account, wallet=None, coin=""):
        """How an account is called and shown."""
        own = self.decided.accounts.get(account, {})
        parts = [p for p in account.split(":")[1:] if p != "Joint"]
        bank, name = spaced(parts[0]), spaced(":".join(parts[1:]))
        return {"title": own.get("name") or wallet or (f"{bank} {name}" if name and name != bank else bank),
                "given": own.get("name") or None, "logo": own.get("logo", ""), "picture": bool(own.get("picture")),
                "icon": self.book.account_icon(account, coin if wallet else bank)}

    # --- contacts ----------------------------------------------------------

    def who(self, b):
        """The other side of a booking. `bankName` is what the bank calls it."""
        contact, name = self.contacts.get(b.id), self.name_of(b)
        return {"payee": name, "bankName": b.payee, "contact": contact["id"] if contact else None,
                **({"cash": True, "icon": None} if b.id in self.cash and not contact else
                   {"icon": self.book.icon(b.payee, contact) or self.bank_icon(b, contact)})}

    def bank_icon(self, b, contact):
        """A loan or a fee is paid to the bank itself."""
        own = not contact and b.accounts and by_bank(b.payee or b.note)
        return self.look(b.accounts[0])["icon"] if own else None

    def contact_list(self):
        """Every contact with what it has, and the names no logo is looked for."""
        count, last = Counter(), {}
        for b in self.bookings:
            if contact := self.contacts.get(b.id):
                count[contact["id"]] += 1
                last.setdefault(contact["id"], b.day.isoformat())
        logos = self.book.logos
        unsure = sorted(payees(self)[1].items(), key=lambda n: -n[1][0]) if logos and logos.looks else []
        return {"logos": bool(logos and logos.shows), "search": bool(logos and logos.looks), "contacts": [
            {**c, "picture": bool(c["picture"]), "icon": self.book.icon(c["name"], c), "bookings": count[c["id"]],
             "last": last.get(c["id"])} for c in self.decided.contacts],
            "unsure": [{"name": name, "bookings": seen[0]} for name, seen in unsure[:100]]}

    def preview(self, matches, number=None):
        """What a contact with these matches gets, before it is saved."""
        book = Book([{"id": 0, "matches": matches}])
        hits = [b for b in self.bookings if book.find(b.payee or b.note, self.iban_of(b))]
        names = Counter(b.payee or b.note for b in hits)
        keys = {(m["kind"], match_key(m["kind"], m["value"])) for m in matches}
        others = [c["name"] for c in self.decided.contacts if c["id"] != number
                  and keys & {(m["kind"], match_key(m["kind"], m["value"])) for m in c["matches"]}]
        return {"bookings": len(hits), "names": [n for n, _ in names.most_common(6)], "allNames": len(names),
                "takenFrom": others}

    # --- bookings ----------------------------------------------------------

    @staticmethod
    def category_name(category):
        return "To shared account" if category == SHARED_CATEGORY else humanise(category)

    @staticmethod
    def main_category(b):
        main = max((s for s in b.splits if s.kind == b.kind), key=lambda s: abs(s.amount), default=None)
        return main.category if main else None

    @staticmethod
    def is_open(b):
        return b.kind in ("expense", "income") and any(s.category == UNCATEGORISED for s in b.splits)

    @staticmethod
    def counts(b):
        """How much of a booking is spending and how much income."""
        spent = total(s.amount for s in b.splits if s.kind != "income") - (b.amount if b.kind == "shared" else ZERO)
        return {SPENT: spent, EARNED: total(s.amount for s in b.splits if s.kind == "income")}

    def traded(self, b):
        """The one coin or share a booking bought or sold."""
        if b.kind != "invest" or len(b.units) != 1:
            return None
        (currency, units), = b.units.items()
        name = self.name_held(currency)
        return {"currency": currency, "name": name, "units": float(units),
                "icon": self.book.account_icon(currency, name)}

    def route(self, b):
        """From where to where money moved between the user's accounts. One side is None while nobody lists it."""
        if b.kind == "shared":
            joint = next((a for a in b.effect if is_shared(a)), None) or next(filter(is_shared, b.accounts), None)
            end = joint and {"name": "shared account", "icon": self.look(joint)["icon"]}
            return end and ({"from": None, "to": end} if b.amount < 0 else {"from": end, "to": None})
        if not b.own and b.kind != "transfer":
            return None
        ends = [max((a for a, n in b.effect.items() if n * sign > 0), key=lambda a: abs(b.effect[a]), default=None)
                for sign in (-1, 1)]
        if not any(ends):
            return None
        looks = [a and self.look(a) for a in ends]
        banks = [a and (self.decided.accounts.get(a, {}).get("name") or spaced(a.split(":")[1])) for a in ends]
        names = [k and k["title"] for k in looks] if banks[0] == banks[1] else banks
        return {side: k and {"name": name, "icon": k["icon"]}
                for side, k, name in zip(("from", "to"), looks, names, strict=True)}

    def as_json(self, b):
        category, counts = self.main_category(b), self.counts(b)
        # Only said where it is more than one thing: interest minus its tax, shares and their fee.
        mixed = (counts[SPENT] if b.kind not in ("expense", "shared") else ZERO) or (
            counts[EARNED] if b.kind != "income" else ZERO)
        return {
            "id": b.id, "date": b.day.isoformat(), **self.who(b), "note": b.note,
            "kind": b.kind, "amount": euro(b.amount), "shared": b.shared, "accounts": b.accounts,
            "amounts": {a: euro(n) for a, n in b.effect.items()},
            "category": category, "categoryName": self.category_name(category) if category else None,
            "changed": self.origin.get(b.id), "pending": b.pending, "own": b.own, "was": self.names_of(b)[1:],
            "units": {c: float(n) for c, n in b.units.items()},
            **({"comments": said} if (said := self.comments.get(b.id)) else {}),
            **({"linked": list(ids)} if (ids := self.links.get(b.id)) else {}),
            **({"route": route} if (route := self.route(b)) else {}),
            **({"traded": traded} if (traded := self.traded(b)) else {}),
            **({"counts": {k: euro(n) for k, n in counts.items()}} if mixed else {})}

    def find(self, *, text="", month=None, category=None, account=None, scope=None, kind=None, only_open=False,
             contact=None, since=None, until=None, least=None, most=None, name="",
             commented=False):
        words, named = text.lower().split(), name.lower().split()
        for b in self.by_month.get(month, ()) if month else self.bookings:
            if scope and b.shared != (scope == "shared"):
                continue
            if kind and not (self.counts(b)[kind] if kind in (SPENT, EARNED) else b.kind == kind):
                continue
            who = self.contacts.get(b.id)
            if contact is not None and (who is None or who["id"] != contact):
                continue
            if account and account not in b.accounts:
                continue
            if (since and b.day < since) or (until and b.day > until):
                continue
            if (least is not None and abs(b.amount) < least) or (most is not None and abs(b.amount) > most):
                continue
            if named and not self.is_named(b, named):
                continue
            if commented and b.id not in self.comments:
                continue
            if only_open and not self.is_open(b):
                continue
            if category == SHARED_CATEGORY:
                if b.kind != "shared":
                    continue
            elif category and not any(s.category == category for s in b.splits):
                continue
            if words:
                amount = f"{abs(b.amount):.2f}"
                known = who["name"] if who else ""
                traded = " ".join(map(self.name_held, b.units)) if b.kind == "invest" else ""
                said = " ".join(c["text"] for c in self.comments.get(b.id, ()))
                hay = f"{b.payee} {known} {traded} {b.note} {said} {amount} {amount.replace('.', ',')}".lower()
                if not all(word in hay or self.means(word, b) for word in words):
                    continue
            yield b

    def is_named(self, b, words):
        """Whether all words are in the name of the other side, as shown or as the bank writes it."""
        names = f"{self.name_of(b)} {b.payee} {' '.join(map(self.name_held, b.units)) if b.kind == 'invest' else ''}"
        return all(word in names.lower() for word in words)

    def means(self, word, b):
        """Whether a searched word is the booking's day, month, year or the start of a word in its category."""
        if word in MONTHS:
            return b.day.month == MONTHS.index(word) + 1
        if word[0].isdigit():
            iso, short = b.day.isoformat(), f"{b.day.day}.{b.day.month}."
            spoken = (short, f"{short}{iso[:4]}", f"{b.day:%d.%m.}", f"{b.day:%d.%m.%Y}")
            return iso == word or word in spoken or (len(word) in (4, 7) and iso.startswith(word))
        return len(word) > 2 and any(part.startswith(word) for s in b.splits
                                     for part in self.category_name(s.category).lower().split())

    def together(self, found, kind=None):
        """What these bookings are in total. Money that only moved between accounts does not count."""
        if kind in (SPENT, EARNED):
            return total(self.counts(b)[kind] for b in found) * (-1 if kind == SPENT else 1)
        return total(b.amount for b in found if b.kind != "transfer")

    def trend(self, count, **filters):
        """The total of a search month by month, own and shared money apart."""
        out, kind = [], filters.get("kind")
        for back in range(count - 1, -1, -1):
            month = shift(self.month, -back)
            found = list(self.find(**{**filters, "month": month}))
            own, joint = ([b for b in found if b.shared is side] for side in (False, True))
            out.append({"month": month, "own": euro(self.together(own, kind)),
                        "shared": euro(self.together(joint, kind))})
        return out

    def search(self, *, offset=0, limit=60, **filters):
        found = list(self.find(**filters))
        sums = self.together(found, filters.get("kind"))
        return {"bookings": [self.as_json(b) for b in found[offset:offset + limit]], "total": len(found),
                "sum": euro(sums),
                "next": offset + limit if len(found) > offset + limit else None}

    def copy(self, months=24):
        """All a device needs to show the app while the server is out of reach."""
        first = max(self.first_month, shift(self.month, 1 - months))
        listed = [first] if first <= self.month else []
        while listed and listed[-1] < self.month:
            listed.append(shift(listed[-1], 1))
        bookings = []
        for b in self.bookings:
            parts = sorted({s.category for s in b.splits})
            bookings.append(self.as_json(b) | ({"parts": parts} if len(parts) > 1 else {}))
        return {"month": self.month, "bookings": bookings, "overviews": {m: self.overview(m) for m in listed},
                "plan": self.plan(), "accounts": self.accounts(), "wealth": self.wealth(self.first_month),
                "categories": self.categories(), "loans": loans.listed(self),
                "regular": self.regular()}

    def overview(self, month):
        """Everything the first screen needs, in one answer."""
        return {"summary": self.summary(month), "months": self.months(12, month),
                "recent": self.search(month=month, limit=8)["bookings"], "own": self.own(), "money": self.money()}

    def booking(self, name):
        """By its id, or by one it had while it was provisional."""
        return self.by_id.get(name) or next((b for b in self.bookings if name in self.names_of(b)), None)

    def table(self, **filters):
        """The same bookings as CSV. A leading ' keeps a spreadsheet from running a name as a formula."""
        def safe(text):
            return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
        out = io.StringIO()
        rows = csv.writer(out)
        rows.writerow(["date", "amount", "currency", "payee", "note", "kind", "category", "shared", "accounts", "id",
                       "bank_name", "comments"])
        for b in self.find(**filters):
            name = self.name_of(b) if b.payee or b.id in self.contacts else ""
            rows.writerow([b.day, f"{b.amount:.2f}", BASE, safe(name), safe(b.note), b.kind,
                           self.main_category(b) or "", "yes" if b.shared else "", " ".join(b.accounts), b.id,
                           safe(b.payee), safe("\n".join(c["text"] for c in self.comments.get(b.id, ())))])
        return out.getvalue()

    def same_payee(self, booking):
        if contact := self.contacts.get(booking.id):
            return [b for b in self.bookings if b.kind == booking.kind and self.contacts.get(b.id) is contact]
        key = payee_key(booking.payee)
        return [b for b in self.bookings if b.kind == booking.kind and payee_key(b.payee) == key]

    def rules_used(self):
        """How many transactions each rule sorted, and one of them."""
        out = {}
        for b in self.bookings:
            if self.origin.get(b.id) != "rule":
                continue
            key = (b.kind, payee_key(b.payee))
            if key not in self.decided.rules:
                key = (b.kind, f"contact:{self.contacts[b.id]['id']}")
            count, _ = out.get(key, (0, None))
            out[key] = (count + 1, b)
        return out

    def rules(self):
        """The rules as people know them: with the name, the icon and the number of transactions."""
        used, out = self.rules_used(), []
        names = {f"contact:{i}": c["name"] for i, c in self.book.contacts.items()}
        for (kind, payee), category in sorted(self.decided.rules.items()):
            count, b = used.get((kind, payee), (0, None))
            contact = self.contacts.get(b.id) if b else None
            if payee.startswith("contact:"):
                contact = self.book.contacts.get(int(payee[8:]))
            out.append({"kind": kind, "payee": payee, "category": category, "count": count,
                        "categoryName": self.category_name(category),
                        "name": self.name_of(b) if b else names.get(payee, payee),
                        "contact": contact["id"] if contact else None,
                        "icon": self.who(b).get("icon") if b else None})
        return out

    def rule_keys(self, booking):
        """What a rule for all from here is stored under: every name of theirs, and the contact for new names."""
        contact = self.contacts.get(booking.id)
        keys = {payee_key(b.payee) for b in self.same_payee(booking)} if contact else {payee_key(booking.payee)}
        return sorted(keys - {""}) + ([f"contact:{contact['id']}"] if contact else [])

    @cached_property
    def guesser(self):
        return Guess(self.bookings, self.main_category)

    def regular(self):
        """Every series of regular payments, for a device without the server: how often, and the ids."""
        groups = {}
        for b in sorted(self.bookings, key=lambda b: (b.day, b.order)):
            contact, key = self.contacts.get(b.id), payee_key(b.payee)
            if b.amount and b.kind in ("expense", "income", "shared") and (contact or key):
                groups.setdefault((b.kind, b.shared, contact["id"] if contact else key), []).append(b)
        return [{"every": every, "ids": [b.id for b in found]}
                for group in groups.values() for every, found, _ in rhythms(group)]

    def history(self, b, same):
        """What a regular payment cost each time, None if this one is not regular."""
        if b.kind not in ("expense", "income", "shared"):
            return None
        group = sorted((x for x in same if x.amount and x.shared == b.shared), key=lambda x: (x.day, x.order))
        every, found = next(((e, c) for e, c, _ in rhythms(group) if any(x.id == b.id for x in c)), (None, ()))
        if not found:
            return None
        sign, year = 1 if b.kind == "income" else -1, add_months(self.today, -12)
        return {"every": every, "since": found[0].day.isoformat(), "count": len(found),
                "total": euro(sign * total(x.amount for x in found)),
                "lastYear": euro(sign * total(x.amount for x in found if x.day > year)),
                "payments": [{"id": x.id, "date": x.day.isoformat(), "amount": euro(sign * x.amount)} for x in found]}

    def details(self, b):
        same = self.same_payee(b) if payee_key(b.payee) or b.id in self.contacts else [b]
        year = [x for x in same if x.day.year == b.day.year]
        known = self.ledger.categories.get(b.kind, ())
        return {**self.as_json(b), "iban": self.iban_of(b) or None,
                "maybePerson": could_be_person(b.payee or b.note, b.note), "samePayee": len(same),
                "accountList": [{"id": a, **{k: v for k, v in self.look(a).items() if k in ("title", "icon")}}
                                for a in b.accounts],
                "sameYear": len(year),
                "sameYearSum": euro(total(x.amount for x in year)),
                "guesses": [{"id": c, "name": self.category_name(c)} for c in self.guesser.best(b) if c in known]
                if self.is_open(b) else [],
                "history": self.history(b, same), "bills": self.bills_of(b), "links": self.linked(b),
                "movable": b.kind in ("expense", "income") and len(b.splits) == 1,
                "splits": [{"kind": s.kind, "category": s.category, "name": self.category_name(s.category),
                            "amount": euro(s.amount)} for s in b.splits]}

    def categories(self):
        return {kind: [{"id": c, "name": self.category_name(c)} for c in sorted(names)]
                for kind, names in self.ledger.categories.items()}
