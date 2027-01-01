"""Bank accounts and coin wallets that Home Assistant already reads, from its sensors.

It understands the attributes of the FinTS, Enable Banking and Trade Republic
components: a balance as the state, and a list `transactions`. A sensor whose unit is a coin
is a wallet.
"""

import re
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

import httpx

from . import COINS as BOUGHT
from . import OWN, Failed, Field, Found, Price, Row, Source, Statement, Wallet
from .prices import COINS


def joined(value):
    """A text, or a list of its lines, as one line."""
    text = " ".join(map(str, value)) if isinstance(value, list) else str(value or "")
    return " ".join(text.split())


def row_of(entry):
    day = entry.get("booking_date") or entry.get("date") or entry.get("value_date")
    day, amount = date.fromisoformat(str(day)[:10]), Decimal(str(entry["amount"]))
    if entry.get("credit_debit_indicator"):
        amount = -abs(amount) if entry["credit_debit_indicator"] == "DBIT" else abs(amount)
    other = entry.get("debtor_account") if amount > 0 else entry.get("creditor_account")
    payee = joined(entry.get("counterparty") or entry.get("applicant_name"))
    note = joined(entry.get("remittance_information") or entry.get("purpose"))
    # Interest, tax and fees have nobody on the other side, only the bank's word for them.
    return Row(day=day, amount=amount, payee=payee or ("" if note else joined(entry.get("posting_text"))), note=note,
               iban=joined(entry.get("applicant_iban") or other).replace(" ", ""),
               pending=(entry.get("status") or "BOOK") != "BOOK")


def event_row(entry):
    """An event of a broker's timeline, as Trade Republic tells it, or None if it moved no cash."""
    kind, at = str(entry.get("event_type") or ""), Decimal(str(entry["timestamp"]))
    if "SAVEBACK" in kind:  # a present: it pays for the shares itself
        return None
    day = datetime.fromtimestamp(float(at / 1000 if at > 10**11 else at)).astimezone().date()
    title, isin = joined(entry.get("title")), joined(entry.get("isin"))
    # A dividend names a share too, but buys none.
    trade = isin and re.search("TRAD|SAVINGS|SPARE_CHANGE|ROUND", kind)
    return Row(day=day, amount=Decimal(str(entry["amount"])), payee=title,
               note=joined(entry.get("subtitle")) if isin else "",
               ref=joined(entry.get("id")), became=isin if trade else "")


def cash_row(entry):
    """A payment of the euro wallet at a coin exchange, or None if it does not count (yet)."""
    if (entry.get("status") or "completed") != "completed":
        return None
    kind = str(entry.get("type") or "")
    trade, moved = re.search("buy|sell|trade", kind), re.search("deposit|withdrawal", kind)
    said = kind.removeprefix("fiat_").replace("_", " ").capitalize()  # "fiat_deposit"
    return Row(day=datetime.fromisoformat(str(entry["created_at"])).astimezone().date(),
               amount=Decimal(str(entry["amount"])), note=joined(entry.get("description")) or said,
               ref=joined(entry.get("id")), became=BOUGHT if trade else OWN if moved else "")


def name_coins(payments, coins):
    """An exchange calls a purchase only "Buy" in its euro wallet. The coins came to another one at the same moment."""
    def when(entry):
        return datetime.fromisoformat(str(entry["created_at"])).timestamp()

    pairs = []
    for n, entry in enumerate(payments):
        paid = Decimal(str(entry.get("amount") or 0))
        if not re.search("buy|sell|trade", str(entry.get("type") or "")) or not paid:
            continue
        for m, (coin, other) in enumerate(coins):
            units, worth = Decimal(str(other.get("amount") or 0)), abs(Decimal(str(other.get("native_amount") or 0)))
            apart = abs(when(entry) - when(other))
            # The fee is the difference between what was paid and what the coins are worth.
            if apart <= 30 and units * paid < 0 and abs(paid) * Decimal(".8") <= worth <= abs(paid) * Decimal("1.2"):
                pairs.append((apart, n, m, coin, units))
    out, used = {}, set()
    for _, n, m, coin, units in sorted(pairs):
        if n not in out and m not in used:
            out[n] = (coin, units)
            used.add(m)
    return out


def coin_row(entry):
    """A payment of a wallet in coins, or None if it does not count (yet)."""
    if entry.get("type") in ("pending", "pool", "failed") or (entry.get("status") or "completed") != "completed":
        return None
    at, amount = entry.get("timestamp") or entry.get("created_at"), Decimal(str(entry["amount"]))
    day = datetime.fromtimestamp(at, UTC).date() if isinstance(at, int | float) else date.fromisoformat(str(at)[:10])
    if entry.get("type") in ("out", "pay"):
        amount = -abs(amount) - Decimal(str(entry.get("fee") or 0))
    return Row(day=day, amount=amount, note=joined(entry.get("note")), ref=joined(entry.get("txid") or entry.get("id")))


class HomeAssistant(Source):
    kind = "homeassistant"
    title = "Home Assistant"
    site = "home-assistant.io"
    about = ("Balance sensors for bank accounts (FinTS, Enable Banking, Trade Republic) and crypto wallets, "
             "and share prices. Needs a long-lived access token.")
    every = 10
    fields = (
        Field("url", "Address", hint="http://homeassistant.local:8123"),
        Field("token", "Access token", "secret"),
        Field("entities", "Sensors", "lines",
              "One per line, like sensor.checking_balance. You can also set the ledger account: "
              "sensor.checking_balance = Assets:Bank:Checking"),
    )

    def fetch(self, since, answer=None):
        found, notes, missing, states = Found(), [], [], []
        with httpx.Client(base_url=self.config["url"].rstrip("/"), timeout=30,
                          headers={"Authorization": f"Bearer {self.config['token']}"}) as client:
            for line in filter(str.strip, self.config["entities"].splitlines()):
                entity, _, account = map(str.strip, line.partition("="))
                try:
                    answer = client.get(f"/api/states/{entity}")
                except httpx.HTTPError as error:
                    raise Failed("Home Assistant is not responding.") from error
                if answer.status_code == 401:
                    raise Failed("Home Assistant rejected the access token.")
                if answer.status_code == 404:
                    missing.append(f"{entity} does not exist.")
                    continue
                answer.raise_for_status()
                states.append((entity, account, answer.json()))
            coins = [(unit, e) for _, _, state in states
                     if (unit := (state.get("attributes") or {}).get("unit_of_measurement")) in COINS
                     for e in state["attributes"].get("transactions") or [] if e.get("created_at")]
            for entity, account, state in states:
                if (state.get("attributes") or {}).get("unit_of_measurement") in COINS:
                    wallet = self.wallet(entity, state, notes, missing)
                    if wallet:
                        wallet.account = account
                        found.wallets.append(wallet)
                    continue
                if (state.get("attributes") or {}).get("isin"):
                    price = self.share(entity, state, missing)
                    if price:
                        found.prices.append(price)
                    continue
                statement = self.statement(entity, state, notes, missing, coins)
                if statement:
                    statement.account = account
                    found.statements.append(statement)
        found.missing = " ".join(missing)
        found.note = " ".join([*missing, *notes])
        return found

    def wallet(self, entity, state, notes, missing):
        attributes = state["attributes"]
        name = attributes.get("friendly_name") or entity
        try:
            units = Decimal(str(state["state"]))
        except InvalidOperation:
            missing.append(f"{name} is {state['state']}.")
            return None
        try:
            rows = [r for r in map(coin_row, attributes.get("transactions") or []) if r and r.amount]
        except (ValueError, KeyError, TypeError, InvalidOperation):
            notes.append(f"{name} has a payment without a date or amount.")
            rows = []
        if rows and sum(r.amount for r in rows) != units:
            # Only the newest payments are listed, so the oldest day may be cut in the middle.
            oldest = min(r.day for r in rows)
            rows = [r for r in rows if r.day > oldest]
        return Wallet(key=entity, name=name, currency=attributes["unit_of_measurement"], units=units, rows=rows)

    def share(self, entity, state, missing):
        """What one share costs. How many there are is the ledger's to say."""
        attributes = state["attributes"]
        try:
            price = Decimal(str(attributes.get("price")))
        except InvalidOperation:
            price = Decimal(0)
        if not price.is_finite() or price <= 0 or attributes.get("unit_of_measurement") != "EUR":
            missing.append(f"{attributes.get('friendly_name') or entity} has no price in euros.")
            return None
        return Price(joined(attributes["isin"]), price, date.today())

    def statement(self, entity, state, notes, missing, coins=()):
        attributes = state.get("attributes", {})
        name = attributes.get("friendly_name") or entity
        try:
            balance = Decimal(str(state["state"]))
        except InvalidOperation:
            missing.append(f"{name} is {state['state']}.")
            return None
        listed = attributes.get("transactions")
        try:
            first = listed[0] if listed else {}
            read = event_row if "event_type" in first else cash_row if "created_at" in first else row_of
            rows = list(map(read, listed or []))
            for n, (coin, units) in (name_coins(listed or [], coins) if read is cash_row else {}).items():
                if rows[n]:
                    rows[n] = replace(rows[n], became=f"{BOUGHT} {coin} {units.normalize():f}",
                                      note=f"{'Bought' if units > 0 else 'Sold'} {abs(units).normalize():f} {coin}")
            rows = [r for r in rows if r and r.amount and r.day <= date.today()]
        except (ValueError, KeyError, TypeError, InvalidOperation):
            notes.append(f"{name} has a transaction without a date or amount.")
            return None
        if attributes.get("stale"):
            missing.append(f"Home Assistant could not fetch {name}.")
        left = attributes.get("consent_days_remaining")
        if isinstance(left, int | float) and left < 14:
            notes.append(f"The consent for {name} expires in {left:.0f} days.")
        # FinTS also shows an empty list when it could not fetch, and both keep old lists on errors.
        good = bool(rows) and not attributes.get("stale")
        reference = attributes.get("reference_date")
        return Statement(
            key=joined(attributes.get("iban")).replace(" ", "") or entity, name=name, rows=rows,
            since=min(r.day for r in rows) if good else None,
            balance=None if attributes.get("stale") else balance,
            balance_day=date.fromisoformat(str(reference)[:10]) if reference else None,
            currency=attributes.get("unit_of_measurement") or "EUR")
