"""What repeats: fixed costs, and the category a new booking probably has."""

import calendar
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta

from .ledger import UNCATEGORISED

# name: shortest and longest gap in days, months until the next one, how many are needed
CADENCES = {"month": (24, 37, 1, 3), "quarter": (80, 102, 3, 3), "half": (165, 200, 6, 3), "year": (345, 385, 12, 2)}


def payee_key(payee):
    """Same shop, same key: card numbers, branch numbers and case do not matter."""
    text = re.sub(r"^visa ", "", payee.lower())
    return " ".join(re.sub(r"[^a-zà-ÿ&.' ]+", " ", text).split())


def add_months(day, count):
    index = day.year * 12 + day.month - 1 + count
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def cadence(bookings):
    """The rhythm of bookings in order of time, or None. Only the last seven count."""
    recent = bookings[-7:]
    gaps = [(b.day - a.day).days for a, b in zip(recent, recent[1:], strict=False)]
    for name, (low, high, _, needed) in CADENCES.items():
        if len(recent) >= needed and sum(low <= gap <= high for gap in gaps) >= max(len(gaps) * .75, 1):
            return name
    return None


def alike(bookings, spread):
    amounts = [abs(float(b.amount)) for b in bookings[-7:]]
    middle = statistics.median(amounts)
    return middle > 0 and sum(abs(a - middle) <= middle * spread for a in amounts) >= len(amounts) * .7


def by_amount(bookings):
    """Several contracts with one company: groups of nearly the same amount."""
    groups = []
    for b in sorted(bookings, key=lambda b: abs(b.amount)):
        if groups and abs(float(b.amount)) <= abs(float(groups[-1][-1].amount)) * 1.03:
            groups[-1].append(b)
        else:
            groups.append([b])
    return [sorted(g, key=lambda b: b.day) for g in groups]


def rhythms(group):
    """The regular payments among all with one name, in order of time: (how often, which, is it the whole group)."""
    rhythm = cadence(group)
    steady = bool(rhythm and alike(group, .35 if rhythm in ("month", "quarter") else .15))
    for candidate in ([group] if steady else by_amount(group)):
        every = cadence(candidate)
        # In a shop used all the time some amounts repeat by chance.
        if every is not None and (steady or len(candidate) >= 6 or len(group) <= 4 * len(candidate)):
            yield every, candidate, steady


def recurring(bookings, today):
    """Regular payments and income that are still running, with the day the next one is due."""
    payees = defaultdict(list)
    for b in sorted(bookings, key=lambda b: (b.day, b.order)):
        key = payee_key(b.payee)
        if key and not b.shared and b.amount and b.kind in ("expense", "income", "shared"):
            payees[b.kind, key].append(b)
    out = []
    for (kind, key), group in payees.items():
        for every, candidate, steady in rhythms(group):
            last = candidate[-1]
            _, longest, months, _ = CADENCES[every]
            if today > last.day + timedelta(days=longest + 8):
                continue  # it stopped
            # The price before a rise or fall; a very different amount was something else.
            step = abs(last.amount) / 100
            earlier = next((b for b in reversed(candidate) if step <= abs(b.amount - last.amount) <= 35 * step), None)
            # A bonus is no raise: income counts with its usual amount.
            amount = statistics.median(abs(b.amount) for b in candidate[-6:]) if kind == "income" else abs(last.amount)
            if kind == "income" or not steady:
                earlier = None
            out.append({
                "key": key, "payee": last.payee, "kind": kind, "every": every, "amount": amount,
                "perYear": amount * 12 / months, "before": abs(earlier.amount) if earlier else None,
                "last": last.day, "next": add_months(last.day, months), "since": candidate[0].day,
                "count": len(candidate), "booking": last})
    return sorted(out, key=lambda r: -r["perYear"])


class Guess:
    """Learns from the bookings that have a category which words belong to which one."""

    def __init__(self, bookings, category):
        self.words = defaultdict(Counter)
        for b in bookings:
            name = category(b)
            if name and name != UNCATEGORISED:
                for word in self.of(b):
                    self.words[b.kind, word][name] += 1

    @staticmethod
    def of(b):
        text = f"{payee_key(b.payee)} {b.note.lower()}"
        return set(re.findall(r"[a-zà-ÿ]{3,}", text)) | {f"={payee_key(b.payee)}"}

    def best(self, b, count=3):
        score = Counter()
        for word in self.of(b):
            seen = self.words.get((b.kind, word))
            if not seen:
                continue
            total = sum(seen.values())
            # A word that means one category says a lot, one that is everywhere nothing.
            certain = max(seen.values()) / (total + 1)
            weight = certain ** 3 * (4 if word.startswith("=") else 1)
            for name, times in seen.items():
                score[name] += weight * times / total
        return [name for name, points in score.most_common(count) if points > .25]
