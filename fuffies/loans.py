"""Loans: the schedule, what the ledger says about it, and what a change would bring.

Amounts are whole cents and rates whole millionths of a percent, so nothing is lost on the way.
web/loan.js follows the same rules in the browser; tests/test_loans.py compares the two.
The rules are explained in docs/loans.md.
"""

import re
import statistics
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from .patterns import add_months, alike, cadence

LONGEST = 1200  # instalments
MILLION = 10**6
SCALE = 10**30
MORTGAGE = re.compile(r"mortgage|loan|hypothe|baufinanz|darlehen|emprunt|pr[eê]t(?![a-z])", re.IGNORECASE)


def rounded(top, bottom):
    """Half a cent counts as a whole one."""
    return (2 * top + bottom) // (2 * bottom)


def cents(value):
    return int((Decimal(str(value)) * 100).to_integral_value("ROUND_HALF_UP"))


def micro(rate):
    return int((Decimal(str(rate)) * MILLION).to_integral_value("ROUND_HALF_UP"))


def euros(value):
    return value / 100


def monthly(debt, rate):
    """Interest for one month: a twelfth of the year's, whatever the month's length (30/360)."""
    return rounded(debt * rate, 1200 * MILLION)


def annuity(debt, rate, count):
    """The equal instalment that pays a debt back in `count` months."""
    count = max(count, 1)
    if not rate:
        return rounded(debt, count)
    step = rate * SCALE // (1200 * MILLION)
    growth, power, left = SCALE, SCALE + step, count
    while left:
        if left & 1:
            growth = growth * power // SCALE
        power, left = power * power // SCALE, left >> 1
    return rounded(debt * step * growth, SCALE * (growth - SCALE))


def needed(debt, rate, payment):
    """How many instalments of this size a debt takes."""
    count = 0
    while debt > 0 and count < LONGEST:
        interest = monthly(debt, rate)
        if payment <= interest:
            raise ValueError("The instalment does not cover the interest.")
        debt, count = debt - (payment - interest), count + 1
    return count


def legal_charge(repaid, debt, rate):
    """France: at most six months' interest on what is repaid, and at most 3 % of the debt before."""
    return min(rounded(repaid * rate, 200 * MILLION), rounded(debt * 3, 100))


def charge_of(charge, repaid, debt, rate):
    return legal_charge(repaid, debt, rate) if charge == "france" else cents(charge or 0)


def occurrences(extra, first, last):
    """The days of an extra repayment from `first` until before `last`."""
    day, step = date.fromisoformat(extra["day"]), {"once": 0, "month": 1, "year": 12}[extra["every"]]
    until = date.fromisoformat(extra["until"]) if extra.get("until") else date.max
    if not step:
        return [day] if first <= day < last else []
    number = max((first.year - day.year) * 12 + first.month - day.month - 1, 0) // step
    out = []
    while (one := add_months(day, number * step)) < last and one <= until:
        if one >= first:
            out.append(one)
        number += 1
    return out


class Schedule:
    """Every instalment of a loan, from its terms as `clean` returns them."""

    def __init__(self, terms):
        self.terms = terms
        self.rows, self.events = [], []
        self.amount = self.debt = cents(terms["amount"])
        self.rate = micro(terms["rate"])
        self.only = terms["interestOnly"]
        self.end = terms["months"]
        self.payment = (annuity(self.debt, self.rate, self.end - self.only) if self.end
                        else cents(terms["payment"]))
        self.first = date.fromisoformat(terms["first"])
        usual = add_months(self.first, -1)
        start = date.fromisoformat(terms["paidOut"]) if terms["paidOut"] else usual
        self.steps = [(start, self.debt)]
        self.owed = 0  # interest on what was repaid between two instalments
        self.rates = sorted(terms["rates"], key=lambda r: r["from"])
        self.known = sorted(terms["known"], key=lambda k: k["day"])
        fees = cents(terms["fees"])
        before, number = start, 0
        self._between(start, self.first)
        while (self.debt > 0 or self.owed) and number < LONGEST:
            due = add_months(self.first, number)
            self._change_rate(before, number)
            number += 1
            usually = monthly(self.debt, self.rate)
            interest = usually
            if number == 1 and start != usual:
                interest = self._first_period(start)
            if number <= self.only:
                principal = 0
            else:
                if self.debt and self.payment <= usually:
                    raise ValueError("The instalment does not cover the interest.")
                principal = min(self.payment - usually - self.owed, self.debt)
                principal = max(principal, 0)
                rest = self.debt - principal
                # The last instalment takes what rounding left over.
                if self.end and number >= self.end and rest <= self.payment:
                    principal = self.debt
            interest += self.owed
            self.owed = 0
            self.debt -= principal
            self.rows.append({"n": number, "day": due, "interest": interest, "principal": principal,
                              "insurance": self._premium(due), "fees": fees, "rest": self.debt})
            self.steps.append((due, self.debt))
            before = due
            self._between(due, add_months(self.first, number))
        if self.debt > 0:
            raise ValueError("With this instalment the loan is never repaid.")

    def _first_period(self, start):
        """From the payout to the first instalment, when that is not a month."""
        if self.terms["days"] == "360":
            days = ((self.first.year - start.year) * 360 + (self.first.month - start.month) * 30
                    + min(self.first.day, 30) - min(start.day, 30))
            return rounded(self.debt * self.rate * days, 36000 * MILLION)
        return rounded(self.debt * self.rate * (self.first - start).days, 36500 * MILLION)

    def _premium(self, due):
        """The insurance of one month. An insurer may ask another amount every year."""
        past = [p for p in self.terms["premiums"] if p["from"] <= due.isoformat()]
        return cents(max(past, key=lambda p: p["from"])["amount"] if past else self.terms["insurance"])

    def _left(self, done):
        """How many instalments are still to come after `done`, as things stand."""
        if self.end:
            return max(self.end - max(done, self.only), 1)
        return needed(self.debt, self.rate, self.payment)

    def _change_rate(self, before, done):
        while self.rates and date.fromisoformat(self.rates[0]["from"]) <= before:
            new = self.rates.pop(0)
            left = self._left(done) if not new["payment"] and new["keep"] == "end" else None
            self.rate = micro(new["rate"])
            if new["payment"]:
                self.payment, self.end = cents(new["payment"]), None
            elif left:
                self.payment, self.end = annuity(self.debt, self.rate, left), max(done, self.only) + left
            else:
                self.end = None

    def _between(self, first, last):
        """Extra repayments and the bank's own figures from one instalment until the next."""
        happens = [(day, 0, index) for index, extra in enumerate(self.terms["extras"])
                   for day in occurrences(extra, first, last)]
        while self.known and date.fromisoformat(self.known[0]["day"]) < last:
            happens.append((date.fromisoformat(self.known[0]["day"]), 1, self.known.pop(0)))
        for day, kind, what in sorted(happens, key=lambda h: h[:2]):
            if kind:
                debt = cents(what["debt"])
                self.events.append({"day": day, "kind": "known", "amount": debt, "charge": 0,
                                    "off": self.debt - debt})
                self.debt = debt
                if not debt:
                    self.owed = 0
            elif self.debt > 0:
                extra = self.terms["extras"][what]
                done = len(self.rows)
                left = self._left(done) if extra["effect"] == "lower" else None
                amount = min(cents(extra["amount"]), self.debt)
                self.events.append({"day": day, "kind": "extra", "amount": amount, "off": 0,
                                    "charge": charge_of(extra["charge"], amount, self.debt, self.rate)})
                self.debt -= amount
                self.owed += rounded(amount * self.rate * (day - first).days, 1200 * MILLION * (last - first).days)
                if left:
                    self.payment, self.end = annuity(self.debt, self.rate, left), max(done, self.only) + left
                else:
                    self.end = None
            self.steps.append((day, self.debt))

    def debt_on(self, day):
        return next((debt for when, debt in reversed(self.steps) if when <= day), self.amount)

    def costs(self):
        """What the loan costs beyond the debt itself, with the day it is paid."""
        once = cents(self.terms["costs"])
        return ([(self.steps[0][0], once)] if once else []) + [
            (r["day"], r["interest"] + r["insurance"] + r["fees"]) for r in self.rows] + [
            (e["day"], e["charge"]) for e in self.events if e["charge"]]

    def instalment(self, row):
        """What the bank collects."""
        return (row["interest"] + row["principal"] + row["fees"]
                + (0 if self.terms["insuranceApart"] else row["insurance"]))

    def table(self):
        return [{"n": r["n"], "date": r["day"].isoformat(), "payment": euros(self.instalment(r)),
                 "interest": euros(r["interest"]), "principal": euros(r["principal"]),
                 "insurance": euros(r["insurance"]), "fees": euros(r["fees"]), "debt": euros(r["rest"])}
                for r in self.rows]

    def happened(self):
        return [{"date": e["day"].isoformat(), "kind": e["kind"], "amount": euros(e["amount"]),
                 "charge": euros(e["charge"]), "off": euros(e["off"])} for e in self.events]

    def summary(self, today):
        debt = self.debt_on(today)
        coming = [r for r in self.rows if r["day"] > today]
        following = coming[0] if coming else None
        change = next((r["from"] for r in sorted(self.terms["rates"], key=lambda r: r["from"])
                       if r["from"] > today.isoformat()), None)
        value = property_value(self.terms, today)
        return {
            "debt": euros(debt), "paid": euros(self.amount - debt),
            "share": round((self.amount - debt) / self.amount, 4),
            "next": {"date": following["day"].isoformat(), "payment": euros(self.instalment(following)),
                     "interest": euros(following["interest"]), "principal": euros(following["principal"])}
            if following else None,
            "end": self.rows[-1]["day"].isoformat() if self.rows else today.isoformat(),
            "monthsLeft": len(coming),
            "interest": euros(sum(r["interest"] for r in self.rows)),
            "interestLeft": euros(sum(r["interest"] for r in coming)),
            "insurance": euros(sum(r["insurance"] for r in self.rows)),
            "cost": euros(sum(amount for _, amount in self.costs())),
            "fixedUntil": change,
            "debtThen": euros(self.debt_on(date.fromisoformat(change))) if change else None,
            "property": euros(value) if value is not None else None}


def property_value(terms, day):
    """The latest known value, or None. It says nothing about the time before it."""
    known = [v for v in terms["property"] if v["day"] <= day.isoformat()]
    return cents(max(known, key=lambda v: v["day"])["value"]) if known else None


# --- what if ----------------------------------------------------------------

def compare(now, then, once=()):
    """What a change saves, and from which day on it has paid for itself."""
    costs, others = now.costs(), [*then.costs(), *once]
    balance, behind, ahead = 0, False, None
    days = defaultdict(int)
    for day, amount in costs:
        days[day] += amount
    for day, amount in others:
        days[day] -= amount
    for day in sorted(days):
        balance += days[day]
        if balance < 0:
            behind, ahead = True, None
        elif behind and ahead is None:
            ahead = day
    interest = sum(r["interest"] for r in now.rows) - sum(r["interest"] for r in then.rows)
    charges = sum(e["charge"] for e in then.events) - sum(e["charge"] for e in now.events) + sum(a for _, a in once)
    ends = [s.rows[-1]["day"] for s in (now, then)]
    return {"interestSaved": euros(interest), "saved": euros(balance), "charges": euros(charges),
            "monthsSaved": (ends[0].year - ends[1].year) * 12 + ends[0].month - ends[1].month,
            "end": ends[1].isoformat(), "pays": ahead.isoformat() if ahead else None}


class Joined:
    """An old loan until the switch, and the new one from there."""

    def __init__(self, old, day, new):
        self.old, self.day, self.new = old, day, new
        self.rows = [r for r in old.rows if r["day"] <= day] + new.rows
        self.events = [e for e in old.events if e["day"] <= day] + new.events

    def costs(self):
        return [c for c in self.old.costs() if c[0] <= self.day] + self.new.costs()


def what_if(terms, change):
    """`change` is an extra repayment, another rate, or another loan; see docs/loans.md."""
    now = Schedule(terms)
    kind = change["kind"]
    if kind == "extra":
        then = Schedule({**terms, "extras": [*terms["extras"], change["extra"]]})
        first, payment = change["extra"]["day"], None
    elif kind == "rate":
        first = change["rate"]["from"]
        then = Schedule({**terms, "rates": [r for r in terms["rates"] if r["from"] < first] + [change["rate"]]})
    else:
        wanted = date.fromisoformat(change["day"])
        index = next((i for i, r in enumerate(now.rows) if r["day"] >= wanted), None)
        if index is None or index + 1 >= len(now.rows):
            raise ValueError("The loan is already repaid by then.")
        day = now.rows[index]["day"]
        debt = now.debt_on(day)
        rate = now_rate(terms, day)
        charge = charge_of(change["charge"], debt, debt, rate)
        once = [(day, charge + cents(change["costs"]))]
        first = day.isoformat()
        new = Schedule({**terms, "amount": euros(debt), "paidOut": None, "costs": 0, "days": "365", "rates": [],
                        "first": now.rows[index + 1]["day"].isoformat(), "rate": change["rate"],
                        "months": change["months"], "payment": change["payment"], "interestOnly": 0, "extras": [],
                        "known": [], **({} if change["insurance"] is None else
                                        {"insurance": change["insurance"], "premiums": []})})
        then = Joined(now, day, new)
        return {**compare(now, then, once), "from": first, "debt": euros(debt), "charge": euros(charge),
                "payment": euros(new.instalment(new.rows[0])), "paymentNow": euros(now.instalment(now.rows[index + 1]))}
    payment, usual = ([euros(s.instalment(r)) for r in s.rows if r["day"].isoformat() > first] for s in (then, now))
    return {**compare(now, then), "from": first, "debt": euros(now.debt_on(date.fromisoformat(first))),
            "charge": euros(sum(e["charge"] for e in then.events if e["day"].isoformat() == first)),
            "payment": payment[0] if payment else None, "paymentNow": usual[0] if usual else None}


def now_rate(terms, day):
    """The rate in force on a day, in millionths of a percent."""
    past = [r for r in terms["rates"] if r["from"] <= day.isoformat()]
    return micro(max(past, key=lambda r: r["from"])["rate"] if past else terms["rate"])


# --- what the user enters ---------------------------------------------------

def amount_in(value, what, *, low=Decimal(0), needed_=True, high=10**8):
    if value in (None, "") and not needed_:
        return None
    try:
        amount = Decimal(str(value)) if not isinstance(value, bool) else None
    except InvalidOperation:
        amount = None
    if amount is None or not amount.is_finite() or not low <= amount <= high:
        raise ValueError(f"{what}: enter a valid amount.")
    return float(amount)


def day_in(value, what, needed_=True):
    if value in (None, "") and not needed_:
        return None
    try:
        day = date.fromisoformat(value)
        if 1950 <= day.year <= 2150:
            return day.isoformat()
    except (TypeError, ValueError):
        pass
    raise ValueError(f"{what}: enter a date like 2027-06-30.")


def count_in(value, what, low=1, needed_=True):
    if value in (None, "") and not needed_:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= LONGEST:
        raise ValueError(f"{what}: enter a valid number of months.")
    return value


def one_of(value, choices, what):
    value = value or choices[0]
    if value not in choices:
        raise ValueError(f"{what}: this choice is not valid.")
    return value


def list_in(data, name, make):
    rows = data.get(name) or []
    if not isinstance(rows, list) or len(rows) > 200 or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"{name}: a list is needed.")
    return [make(r) for r in rows]


def charge_in(value):
    return "france" if value == "france" else amount_in(value, "Fee", needed_=False)


def extra_in(data):
    return {"day": day_in(data.get("day"), "Extra repayment"),
            "amount": amount_in(data.get("amount"), "Extra repayment", low=Decimal("0.01")),
            "every": one_of(data.get("every"), ("once", "month", "year"), "Extra repayment"),
            "until": day_in(data.get("until"), "Extra repayment", False),
            "effect": one_of(data.get("effect"), ("shorter", "lower"), "Extra repayment"),
            "charge": charge_in(data.get("charge"))}


def rate_in(data):
    return {"from": day_in(data.get("from"), "New rate"), "rate": amount_in(data.get("rate"), "Rate", high=50),
            "keep": one_of(data.get("keep"), ("end", "payment"), "New rate"),
            "payment": amount_in(data.get("payment"), "Instalment", low=Decimal("0.01"), needed_=False),
            "assumed": bool(data.get("assumed"))}


def match_in(data):
    """How to find the instalments in the ledger. Nothing given means: not linked."""
    if not isinstance(data, dict):
        return None
    text = {k: str(data.get(k) or "").strip()[:100] or None for k in ("category", "account", "text")}
    if not any(text.values()):
        return None
    return {**text, "low": amount_in(data.get("low"), "From", needed_=False),
            "high": amount_in(data.get("high"), "To", needed_=False)}


def clean(data):
    """The terms as they are stored. Raises ValueError with a sentence for the user."""
    name = str(data.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("Enter a name for the loan.")
    terms = {
        "name": name, "lender": str(data.get("lender") or "").strip()[:80] or None,
        "amount": amount_in(data.get("amount"), "Loan amount", low=Decimal(1)),
        "paidOut": day_in(data.get("paidOut"), "Payout date", False),
        "first": day_in(data.get("first"), "First instalment"),
        "days": one_of(data.get("days"), ("365", "360"), "Days"),
        "rate": amount_in(data.get("rate"), "Rate", high=50),
        "months": count_in(data.get("months"), "Term", needed_=False),
        "payment": amount_in(data.get("payment"), "Instalment", low=Decimal("0.01"), needed_=False),
        "interestOnly": count_in(data.get("interestOnly") or 0, "Interest only", 0),
        "insurance": amount_in(data.get("insurance") or 0, "Insurance"),
        "premiums": list_in(data, "premiums", lambda p: {
            "from": day_in(p.get("from"), "Insurance"), "amount": amount_in(p.get("amount"), "Insurance")}),
        "insuranceApart": bool(data.get("insuranceApart")),
        "fees": amount_in(data.get("fees") or 0, "Fees"), "costs": amount_in(data.get("costs") or 0, "Costs"),
        "rates": list_in(data, "rates", rate_in), "extras": list_in(data, "extras", extra_in),
        "known": list_in(data, "known", lambda k: {
            "day": day_in(k.get("day"), "Remaining debt"), "debt": amount_in(k.get("debt"), "Remaining debt")}),
        "property": list_in(data, "property", lambda v: {
            "day": day_in(v.get("day"), "Property"), "value": amount_in(v.get("value"), "Property")}),
        "match": match_in(data.get("match"))}
    if (terms["months"] is None) == (terms["payment"] is None):
        raise ValueError("Enter either the term or the instalment. The other one is calculated.")
    if terms["months"] and terms["months"] <= terms["interestOnly"]:
        raise ValueError("The term must be longer than the interest-only months.")
    if terms["paidOut"] and terms["paidOut"] >= terms["first"]:
        raise ValueError("The first instalment must be after the payout date.")
    Schedule(terms)  # says so when the terms do not work out
    return terms


def change_in(given):
    """A what-if from the query string."""
    def whole(name):
        value = given.get(name)
        if value and not value.isdigit():
            raise ValueError(f"{name} must be a number.")
        return int(value) if value else None
    kind = one_of(given.get("kind"), ("extra", "rate", "refinance"), "kind")
    if kind == "extra":
        return {"kind": kind, "extra": extra_in(given)}
    if kind == "rate":
        return {"kind": kind, "rate": rate_in(given)}
    change = {"kind": kind, "day": day_in(given.get("day"), "Switch"),
              "rate": amount_in(given.get("rate"), "Rate", high=50),
              "months": count_in(whole("months"), "Term", needed_=False),
              "payment": amount_in(given.get("payment"), "Instalment", low=Decimal("0.01"), needed_=False),
              "costs": amount_in(given.get("costs") or 0, "Costs"), "charge": charge_in(given.get("charge")),
              "insurance": amount_in(given.get("insurance"), "Insurance", needed_=False)}
    if (change["months"] is None) == (change["payment"] is None):
        raise ValueError("Enter either the term or the instalment. The other one is calculated.")
    return change


# --- the ledger -------------------------------------------------------------

def matching(views, match):
    """The bookings that fit, oldest first, each with what it paid."""
    out = []
    for b in views.bookings:
        if b.kind != "expense" or (match["account"] and match["account"] not in b.accounts):
            continue
        parts = [s.amount for s in b.splits if s.category == match["category"]] if match["category"] else [-b.amount]
        paid = cents(sum(parts, Decimal(0)))
        if paid <= 0 or (match["text"] and match["text"].lower() not in f"{b.payee} {b.note}".lower()):
            continue
        if ((match["low"] is None or paid >= cents(match["low"]))
                and (match["high"] is None or paid <= cents(match["high"]))):
            out.append((b, paid))
    return out[::-1]


def check(views, schedule):
    """Planned against paid. Nothing is guessed: what fits no instalment is listed as such."""
    match = schedule.terms["match"]
    if match is None:
        return None
    found, paid, other, rows = matching(views, match), defaultdict(list), [], {}
    extras = [e for e in schedule.events if e["kind"] == "extra"]
    for b, amount in found:
        near = min(schedule.rows, key=lambda r: abs((r["day"] - b.day).days), default=None)
        special = next((e for e in extras if abs((e["day"] - b.day).days) <= 7
                        and abs(e["amount"] + e["charge"] - amount) <= 100), None)
        if special:
            extras.remove(special)
            rows[b.id] = "extra"
        elif near and abs((near["day"] - b.day).days) <= 15:
            paid[near["n"]].append((b, amount))
        else:
            other.append((b, amount))
    since = found[0][0].day - timedelta(days=15) if found else None
    fits, different, missing = 0, [], []
    for r in schedule.rows if found else ():
        planned, bookings = schedule.instalment(r), paid.get(r["n"], [])
        if bookings:
            amount = sum(a for _, a in bookings)
            if amount == planned:
                fits += 1
                if len(bookings) == 1:
                    rows[bookings[0][0].id] = r
            else:
                different.append({"n": r["n"], "date": r["day"].isoformat(), "planned": euros(planned),
                                  "paid": euros(amount), "bookings": [b.id for b, _ in bookings]})
        elif since <= r["day"] < views.today - timedelta(days=7):
            missing.append({"n": r["n"], "date": r["day"].isoformat(), "planned": euros(planned)})

    def payment(b, amount):
        row = rows.get(b.id)
        named = ("principal", "interest", "insurance", "fees") if isinstance(row, dict) else ()
        parts = {k: euros(row[k]) for k in named}
        return {"id": b.id, "date": b.day.isoformat(), "paid": euros(amount), "extra": row == "extra", **parts}
    return {"payments": [payment(b, a) for b, a in reversed(found)],
            "found": len(found), "fits": fits, "different": different[::-1], "missing": missing[::-1],
            "other": [{"id": b.id, "date": b.day.isoformat(), "paid": euros(a)} for b, a in other[::-1]],
            "since": found[0][0].day.isoformat() if found else None,
            "paid": euros(sum(a for _, a in found))}


def suggestions(views, loans):
    """Regular monthly payments in a category that sounds like a loan, and belong to none yet."""
    taken = {b.id for terms in loans if terms["match"] for b, _ in matching(views, terms["match"])}
    groups = defaultdict(list)
    for b in reversed(views.bookings):
        category = views.main_category(b) if b.kind == "expense" else None
        if category and MORTGAGE.search(category) and b.id not in taken and b.accounts:
            groups[category, b.accounts[0]].append(b)
    out = []
    for (category, account), group in groups.items():
        last = group[-1]
        if cadence(group) != "month" or not alike(group, .1) or (views.today - last.day).days > 45:
            continue
        amount = statistics.median(-b.amount for b in group[-7:])
        out.append({"category": category, "categoryName": views.category_name(category), "account": account,
                    "payee": last.payee or last.note, "amount": float(amount), "count": len(group),
                    "since": group[0].day.isoformat(), "last": last.day.isoformat()})
    return sorted(out, key=lambda s: -s["amount"])


def details(views, loan):
    schedule = Schedule(loan["terms"])
    return {"id": loan["id"], "terms": loan["terms"], "today": views.today.isoformat(),
            **schedule.summary(views.today), "events": schedule.happened(), "check": check(views, schedule)}


def listed(views):
    loans = views.decided.loans
    rows = [details(views, loan) for loan in loans]
    return {"loans": rows, "suggestions": suggestions(views, [loan["terms"] for loan in loans]),
            "counted": views.decided.count_property, **equity(rows)}


def equity(rows):
    debt, value = sum(cents(r["debt"]) for r in rows), sum(cents(r["property"] or 0) for r in rows)
    return {"debt": euros(debt), "property": euros(value), "equity": euros(value - debt)}


def own_equity(views):
    """Property minus debt today, for the total when the user wants it counted."""
    out = 0
    for loan in views.decided.loans:
        out += (property_value(loan["terms"], views.today) or 0) - Schedule(loan["terms"]).debt_on(views.today)
    return Decimal(out) / 100
