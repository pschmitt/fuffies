"""Transactions that belong together, such as a purchase with PayPal and the money that came from the bank for it."""

from collections import defaultdict
from datetime import timedelta

from .matching import Item, pair, without, words
from .patterns import payee_key

AGO = timedelta(days=180)  # how far apart two transactions are that are offered for a link


def funded(bookings):
    """[(purchase, the money that came in for it)] on accounts that take in what they pay: PayPal and its like.

    An ordinary account gets money for no purchase in particular. There most of what comes in finds none.
    """
    ins, outs, found = defaultdict(list), defaultdict(list), []
    for b in bookings:
        for account, amount in b.effect.items():
            if amount > 0 and b.kind in ("transfer", "shared", "unmatched"):
                ins[account].append(Item(b.day, amount, words(b.payee, b.note), b))
            elif amount < 0 and b.kind == "expense":
                outs[account].append(Item(b.day, -amount, words(b.payee, b.note), b))
    for account, came in ins.items():
        paid = outs[account]
        both = pair(paid, came, 1)
        if len(both) < 5 or len(both) < .8 * len(came):
            continue
        # The balance paid a part of it: the only purchase of that day that is left, and the only money.
        days = by_day(without(came, [c for _, c in both]))
        for day, left in by_day(without(paid, [p for p, _ in both])).items():
            money = days.get(day, [])
            if len(left) == len(money) == 1 and money[0].amount < left[0].amount:
                both.append((left[0], money[0]))
        found += [(one.of, other.of) for one, other in both]
    return found


def by_day(items):
    out = defaultdict(list)
    for item in items:
        out[item.day].append(item)
    return out


def likely(booking, bookings, taken, limit=6):
    """What may belong to a transaction: the same amount, or money back from the same side. Likest first."""
    key, out = payee_key(booking.payee), []
    for b in bookings:
        apart = abs(b.day - booking.day)
        if b.id == booking.id or b.id in taken or apart > AGO or not b.amount:
            continue
        same = abs(b.amount) == abs(booking.amount)
        side = bool(key) and payee_key(b.payee) == key
        back = (b.amount > 0) != (booking.amount > 0)
        if same and (back or not side) or side and back:
            out.append((not (same and back), not same, not side, apart, b.order, b.id, b))
    return [one[-1] for one in sorted(out, key=lambda o: o[:-1])[:limit]]
