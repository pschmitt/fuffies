"""Which of two lists' bookings are the same one: one to one, same amount, near in time, likest text."""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

NEAR = 3  # banks and their exports date the same booking up to three days apart
WIDE = 14  # beyond that only the balance can tell


@dataclass(frozen=True)
class Item:
    day: date
    amount: Decimal
    words: frozenset
    of: object


def words(*texts):
    return frozenset(re.findall(r"[^\W_]{3,}", " ".join(texts).casefold()))


def assign(cost):
    """Pairs {i: j} of cost[i][j]: as many as possible, and among those the cheapest."""
    left, right = {}, {}
    while True:
        # Cheapest way from any free i to any free j, moving earlier pairs aside where that helps.
        dist, reached, changed = {i: 0.0 for i in cost if i not in left}, {}, True
        while changed:
            changed = False
            for i in list(dist):
                for j, price in cost[i].items():
                    total = dist[i] + price
                    if left.get(i) == j or (j in reached and total >= reached[j][0] - 1e-9):
                        continue
                    reached[j], changed = (total, i), True
                    if j in right:
                        dist[right[j]] = total - cost[right[j]][j]
        free = [(total, j) for j, (total, _) in reached.items() if j not in right]
        if not free:
            return left
        j = min(free)[1]
        while j is not None:
            i = reached[j][1]
            left[i], right[j], j = j, i, left.get(i)


def pair(some, others, days=NEAR):
    """[(one, other)] of two lists of Items."""
    by_amount = defaultdict(list)
    for j, other in enumerate(others):
        by_amount[other.amount].append(j)
    groups = defaultdict(dict)
    for i, one in enumerate(some):
        for j in by_amount.get(one.amount, ()):
            apart = abs((one.day - others[j].day).days)
            if apart <= days:
                least = min(len(one.words), len(others[j].words))
                alike = len(one.words & others[j].words) / least if least else 0
                groups[one.amount].setdefault(i, {})[j] = 10 * (1 - alike) + apart
    return [(some[i], others[j]) for cost in groups.values() for i, j in sorted(assign(cost).items())]


def without(items, taken):
    gone = {id(x) for x in taken}
    return [x for x in items if id(x) not in gone]
