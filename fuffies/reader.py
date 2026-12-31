# SPDX-License-Identifier: GPL-2.0-or-later
"""Print a Beancount ledger as JSON: `python -m fuffies.reader LEDGER`.

A program of its own. Beancount is GPL-2.0-only and the rest of Fuffies is
GPL-3.0-or-later, so nothing else imports it. It also keeps the loading out of
the server process, which goes on answering meanwhile.
"""

import json
import os
import sys

BASE = "EUR"


def value(posting):
    """What a posting is worth in the base currency; None when the ledger does not say."""
    units, cost, price = posting.units, posting.cost, posting.price
    if units.currency == BASE:
        return units.number
    if cost is not None and getattr(cost, "currency", None) == BASE and cost.number is not None:
        return units.number * cost.number
    if price is not None and price.currency == BASE and price.number is not None:
        return units.number * price.number
    return None


def read(path):
    # The ledger's folder may be read-only, and stays without our files anyway.
    os.environ["BEANCOUNT_DISABLE_LOAD_CACHE"] = "1"
    from beancount import loader
    from beancount.core import data

    entries, errors, options = loader.load_file(path)
    out = {"errors": [str(getattr(e, "message", e)) for e in errors], "files": options.get("include") or [path],
           "opened": [], "closed": [], "prices": [], "names": {}, "transactions": []}
    for entry in entries:
        day = entry.date.isoformat()
        if isinstance(entry, data.Transaction):
            meta = entry.meta or {}
            out["transactions"].append([
                day, entry.payee, entry.narration, meta.get("id"), meta.get("was"),
                str(meta.get("pending", "")).lower() == "true",
                [[p.account, str(p.units.number), p.units.currency, None if value(p) is None else str(value(p))]
                 for p in entry.postings], str(meta.get("iban") or "")])
        elif isinstance(entry, data.Open):
            out["opened"].append(entry.account)
        elif isinstance(entry, data.Close):
            out["closed"].append(entry.account)
        elif isinstance(entry, data.Commodity) and (entry.meta or {}).get("name"):
            out["names"][entry.currency] = str(entry.meta["name"])
        elif isinstance(entry, data.Price) and entry.amount.currency == BASE:
            out["prices"].append([day, entry.currency, str(entry.amount.number)])
    return out


if __name__ == "__main__":
    json.dump(read(sys.argv[1]), sys.stdout, separators=(",", ":"), default=str)
