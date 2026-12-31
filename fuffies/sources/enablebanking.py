"""Accounts of any bank that Enable Banking reaches, over its API.

The user gives consent at the bank: `fetch` raises `NeedsYou` with a link, and
the address the bank sends the user back to carries a code for a session. Its
end is known, and until then nobody is asked again. Banks allow four requests a
day for each account and show about 90 days.
"""

import difflib
import hmac
import re
import secrets
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs

import httpx
import jwt

from . import Failed, Field, Found, NeedsYou, Row, Source, Statement
from .fints import clean_iban, clean_note, doubtful, split_name

API = "https://api.enablebanking.com"
DAYS = 89
LINK_SECONDS = 45 * 60  # after that a new link is made
CONSENT = timedelta(days=180)
WARN = timedelta(days=14)
PAGES = 200
BOOKED, PENDING = {"BOOK"}, {"PDNG", "HOLD"}


class Over(Failed):
    """The session has ended, or the user took the consent back."""


class EnableBanking(Source):
    kind = "enablebanking"
    title = "Bank (Enable Banking)"
    about = ("Bookings and balances of a bank in Europe, with your consent given at the bank. "
             "You need a free application of your own at enablebanking.com.")
    every = 360
    fields = (
        Field("application", "Application id", hint="From the control panel of Enable Banking"),
        Field("key", "Private key", "secret", hint="The whole PEM file, from BEGIN to END"),
        Field("country", "Country", hint="Two letters", default="DE"),
        Field("bank", "Bank", hint="Its name as Enable Banking lists it"),
        Field("psu", "Kind of customer", "choice", default="personal",
              choices=(("personal", "Personal"), ("business", "Business"))),
    )

    def check(self):
        for field in self.fields:
            if field.needed and not str(self.config.get(field.name) or field.default).strip():
                raise Failed(f"{field.label} is missing.")
        self._token()

    def fetch(self, since, answer=None):
        self.check()
        self.bank = str(self.config["bank"]).strip()
        with httpx.Client(base_url=API, timeout=60, headers={"Authorization": f"Bearer {self._token()}"}) as client:
            self.client = client
            if answer:
                self._take_answer(answer)
            session = self.memory.get("session")
            if not session or session["of"] != self._whose() or self._ends() <= datetime.now(UTC):
                self._ask_consent()
            try:
                return self._found(since)
            except Over:
                self._ask_consent()

    # --- talking to Enable Banking -----------------------------------------

    def _token(self):
        now = int(time.time())
        claims = {"iss": "enablebanking.com", "aud": "api.enablebanking.com", "iat": now, "exp": now + 3600}
        try:
            return jwt.encode(claims, pem(str(self.config["key"])), algorithm="RS256",
                              headers={"kid": str(self.config["application"]).strip()})
        except Exception:  # its text may show a part of the key
            raise Failed("The private key cannot be read. It must be the whole PEM file.") from None

    def _call(self, method, path, **more):
        try:
            answer = self.client.request(method, path, **more)
        except httpx.HTTPError:
            raise Failed("Enable Banking could not be reached.") from None
        try:
            data = answer.json()
        except ValueError:
            data = None
        data = data if isinstance(data, dict) else {}
        if answer.is_success and data:
            return data
        error = data.get("error")
        error = error if isinstance(error, str) and re.fullmatch(r"[A-Z_]{3,60}", error) else ""
        if answer.status_code == 429:
            raise Failed("The bank allows only a few requests a day, and they are used up. The next run tries again.")
        if "SESSION" in error or answer.status_code == 404:
            raise Over("The bank's consent is over.")
        if answer.status_code in (401, 403):
            raise Failed("Enable Banking does not accept the application id or the private key.")
        raise Failed(f"The bank did not answer properly ({error or answer.status_code}).")

    # --- consent -----------------------------------------------------------

    def _whose(self):
        """What a session belongs to. After a change of these the user is asked again."""
        return [str(self.config.get(k) or "").strip() for k in ("application", "country", "bank", "psu")]

    def _ends(self):
        return datetime.fromisoformat(self.memory["session"]["until"])

    def _forget(self):
        for key in ("asked", "states"):
            self.memory.pop(key, None)

    def _ask_consent(self):
        for key in ("session", "accounts"):
            self.memory.pop(key, None)
        text = f"Give your consent at {self.bank}, so that Fuffies can read your accounts there."
        asked = self.memory.get("asked")
        if asked and asked["of"] == self._whose() and time.time() - asked["at"] < LINK_SECONDS:
            raise NeedsYou(text, kind="link", link=asked["link"])
        if not self.config.get("redirect_url"):
            raise Failed("Fuffies does not know its own address, so the bank could not send you back.")
        country, psu = str(self.config.get("country") or "DE").strip().upper(), self.config.get("psu") or "personal"
        try:
            bank = self._find_bank(country, psu)
            longest = bank.get("maximum_consent_validity")
            length = min(CONSENT, timedelta(seconds=longest)) if isinstance(longest, int) and longest > 0 else CONSENT
            state = secrets.token_urlsafe(24)
            link = self._call("POST", "/auth", json={
                "access": {"valid_until": (datetime.now(UTC) + length - timedelta(minutes=5)).isoformat(),
                           "balances": True, "transactions": True},
                "aspsp": {"name": bank["name"], "country": country}, "psu_type": psu, "state": state,
                "redirect_url": self.config["redirect_url"]}).get("url")
        except Over:
            raise Failed("Enable Banking could not start the consent.") from None
        if not str(link or "").startswith("https://"):
            raise Failed("Enable Banking gave no link to the bank.")
        # An older link may still be open in the browser, so its state stays good.
        self.memory["states"] = [*self.memory.get("states", [])[-2:], state]
        self.memory["asked"] = {"link": link, "at": int(time.time()), "of": self._whose()}
        raise NeedsYou(text, kind="link", link=link)

    def _find_bank(self, country, psu):
        banks = self._call("GET", "/aspsps", params={"country": country, "psu_type": psu}).get("aspsps") or []
        names = {b["name"].casefold(): b for b in banks if isinstance(b, dict) and b.get("name")}
        if self.bank.casefold() in names:
            return names[self.bank.casefold()]
        close = [n for n in names if self.bank.casefold() in n][:5] or difflib.get_close_matches(
            self.bank.casefold(), names, 5)
        close = ", ".join(names[n]["name"] for n in close)
        raise Failed(f"Enable Banking knows no bank “{self.bank}” in {country}."
                     + (f" Did you mean: {close}?" if close else ""))

    def _take_answer(self, answer):
        given = parse_qs(answer.split("#")[0].split("?", 1)[-1])
        state, code = given.get("state", [""])[0], given.get("code", [""])[0]
        states = [hmac.compare_digest(state.encode(), s.encode()) for s in self.memory.get("states", [])]
        if not any(states):
            raise Failed("This answer does not belong to a request of Fuffies. Start again with the link.")
        self._forget()
        if not code:
            raise Failed("The bank did not get your consent. The next run asks again.")
        try:
            data = self._call("POST", "/sessions", json={"code": code})
        except Over:
            raise Failed("The consent came too late. The next run asks again.") from None
        until = (data.get("access") or {}).get("valid_until")
        try:
            until = datetime.fromisoformat(until)
            until = until if until.tzinfo else until.replace(tzinfo=UTC)
        except (TypeError, ValueError):
            until = datetime.now(UTC) + CONSENT
        accounts = self._accounts(data.get("accounts") or [])
        if not data.get("session_id") or not accounts:
            raise Failed("The bank gave its consent for no account. The next run asks again.")
        self.memory["session"] = {"id": data["session_id"], "until": until.isoformat(), "of": self._whose()}
        self.memory["accounts"] = accounts

    # --- accounts ----------------------------------------------------------

    def _accounts(self, listed):
        """What is kept about each account. The bank's uid changes with every consent, the key does not."""
        out = []
        for about in listed:
            about = about if isinstance(about, dict) else {"uid": about}
            uid = about.get("uid")
            if not isinstance(uid, str) or not re.fullmatch(r"[\w-]+", uid):
                continue
            if not iban_of(about):
                try:
                    about = {**self._call("GET", f"/accounts/{uid}/details"), **{k: v for k, v in about.items() if v}}
                except Failed:
                    pass  # the account works without it
            iban, currency = iban_of(about), about.get("currency") or "EUR"
            key = iban or str(about.get("identification_hash") or uid)
            title = next((about[k] for k in ("product", "details") if isinstance(about.get(k), str) and about[k]),
                         self.bank)
            out.append({"uid": uid, "key": key, "name": f"{title} {iban[-4:]}".strip(), "currency": currency})
        # One IBAN for several currencies: the euros keep it.
        keys = [a["key"] for a in out]
        for a in out:
            if keys.count(a["key"]) > 1 and a["currency"] != "EUR":
                a["key"], a["name"] = f"{a['key']} {a['currency']}", f"{a['name']} {a['currency']}"
        seen = {}
        for a in out:
            seen.setdefault(a["key"], a)
        return list(seen.values())

    def _found(self, since):
        start = max(since, date.today() - timedelta(days=DAYS))
        found, notes, failures = Found(), [], []
        for account in self.memory["accounts"]:
            try:
                found.statements.append(self._statement(account, start, notes))
            except Over:
                raise
            except Failed as error:
                failures.append(error)
                notes.append(f"{account['name']} is missing: {error}")
        if failures and not found.statements:
            raise failures[0]
        ends = self._ends()
        if ends - datetime.now(UTC) <= WARN:
            notes.append(f"{self.bank} wants a new consent by {ends.day} {ends:%B %Y}.")
        found.note = " ".join(notes)
        return found

    def _statement(self, account, start, notes):
        rows, complete = self._rows(account, start)
        name = account["name"]
        doubt = doubtful(self.memory, account["key"], [r.day for r in rows if not r.pending], start)
        if doubt or not complete:
            notes.append(f"The bank did not send all bookings of {name}; that is probably its error.")
        try:
            listed = self._call("GET", f"/accounts/{account['uid']}/balances").get("balances") or []
        except Over:
            raise
        except Failed as error:
            listed = []
            notes.append(f"The balance of {name} is missing: {error}")
        balance, day = booked_balance(listed, account["currency"], any(r.pending for r in rows))
        # Some banks repeat old data when something is wrong. Then an undated balance is old too.
        if balance is not None and (doubtful(self.memory, f"balance {account['key']}", [day], date.min) if day
                                    else doubt):
            balance = day = None
        return Statement(account["key"], name, rows, since=start if complete and not doubt else None,
                         balance=balance, balance_day=day, currency=account["currency"])

    def _rows(self, account, start):
        """(rows, whether these are all of them)"""
        path, params = f"/accounts/{account['uid']}/transactions", {"date_from": start.isoformat()}
        rows, complete, keys, before = [], True, set(), set()
        while True:
            data, page = self._call("GET", path, params=params), []
            for entry in data.get("transactions") or []:
                row = row_of(entry, account["currency"])
                if row:
                    page.append(row)
                elif row is None:
                    complete = False
            # Pages may overlap. Two equal bookings on one page are two bookings.
            rows += [r for r in page if not (r.ref and r in before)]
            before.update(page)
            key = data.get("continuation_key")
            if not key:
                break
            if key in keys or len(keys) >= PAGES:
                complete = False
                break
            keys.add(key)
            params["continuation_key"] = key
        # An id that several bookings share is none.
        refs = [r.ref for r in rows if r.ref]
        shared = {r for r in refs if refs.count(r) > 1} if len(set(refs)) < len(refs) else set()
        return [Row(r.day, r.amount, r.payee, r.note, "", r.iban, r.pending) if r.ref in shared else r
                for r in rows], complete


def pem(text):
    """A PEM key as it was meant: a form field may have eaten its line breaks."""
    text = text.replace("\\n", "\n").strip()
    parts = re.fullmatch(r"(-----BEGIN [A-Z ]+-----)([A-Za-z0-9+/=\s]+)(-----END [A-Z ]+-----)", text)
    if not parts:
        return text
    body = re.sub(r"\s", "", parts[2])
    return "\n".join([parts[1], *(body[i:i + 64] for i in range(0, len(body), 64)), parts[3], ""])


def part(value):
    return value if isinstance(value, dict) else {}


def iban_of(about):
    return clean_iban(part(about.get("account_id")).get("iban") or about.get("iban"))


def number(value):
    try:
        value = Decimal(str(value))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def day_of(value):
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def row_of(entry, currency):
    """A booking as a row. None: it cannot be read, False: it is not one that counts."""
    entry = part(entry)
    status = entry.get("status") or ("BOOK" if entry.get("booking_date") else "PDNG")
    if status not in BOOKED | PENDING:
        return False  # refused, planned, only for information
    amount = part(entry.get("transaction_amount"))
    value, side = number(amount.get("amount")), entry.get("credit_debit_indicator")
    day = next(filter(None, (day_of(entry.get(k)) for k in ("booking_date", "value_date", "transaction_date"))), None)
    if value is None or day is None or (amount.get("currency") or currency) != currency:
        return None
    if side not in ("CRDT", "DBIT"):
        if value >= 0:
            return None  # money in or out? Nobody says.
        side = "DBIT"
    other = "debtor" if side == "CRDT" else "creditor"
    payee, iban = split_name(part(entry.get(other)).get("name"), part(entry.get(f"{other}_account")).get("iban"))
    text = entry.get("remittance_information") or []
    text = [text] if isinstance(text, str) else [t for t in text if isinstance(t, str)]
    pending = status in PENDING
    # entry_reference stays the same for good. transaction_id does not, by the documentation.
    ref = "" if pending else str(entry.get("entry_reference") or "")
    value = abs(value) if side == "CRDT" else -abs(value)
    return Row(day, value, payee, clean_note(" ".join(text)), ref, iban, pending)


def booked_balance(listed, currency, pending):
    """(balance of booked rows, its day or None for now). The other kinds count a credit line or pending rows."""
    kinds = ("ITBD", "CLBD") if pending else ("ITBD", "CLBD", "XPCD")
    best = None
    for entry in listed:
        entry = part(entry)
        amount, kind = part(entry.get("balance_amount")), entry.get("balance_type")
        value, day = number(amount.get("amount")), day_of(entry.get("reference_date"))
        if value is None or kind not in kinds or (amount.get("currency") or currency) != currency:
            continue
        rank = (kind != "XPCD", day or date.max, kind == "ITBD")
        if best is None or rank > best[0]:
            best = (rank, value, day)
    return best[1:] if best else (None, None)
