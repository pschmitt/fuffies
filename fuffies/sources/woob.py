"""French banks through Woob, a program that uses a bank's web site like a customer does. https://woob.tech

Woob (LGPL) is not part of Fuffies. FUFFIES_WOOB names a folder with its Python as bin/python and its bank modules
in modules/. Without it this source does not exist.

- Woob runs as a process of its own (woob_driver.py) with an almost empty environment. The login goes there on its
  standard input. What it prints is thrown away, what it reports are single words.
- Its session is kept, so that the bank does not need an approval each day. Codes and approvals are asked for here.
- What a bank has refused is not sent again until the user changes it.
- With a proxy set, a request that would leave without it is refused inside that process.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..documents import read
from . import Failed, Field, Found, NeedsYou, Paper, Row, Source, Statement
from .fints import clean_iban, doubtful

HOME = os.environ.get("FUFFIES_WOOB")
if not HOME:
    raise ImportError("FUFFIES_WOOB is not set")

DRIVER = Path(__file__).with_name("woob_driver.py")
RUN = 900  # seconds: BoursoBank shows each transaction on a page of its own
AGAIN = 60  # days that every later run covers again, for late and corrected transactions
PAPERS = {"most": 12, "days": 3 * 365}  # statements for one run, and how far back they go
PATIENCE = 600  # seconds a bank waits for a code or an approval
KEPT = ("SSL_CERT_FILE", "NIX_SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "LOCALE_ARCHIVE", "TZDIR", "TZ")
PROXIES = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")


@dataclass(frozen=True)
class Bank:
    title: str
    longest: int  # days the first run goes back
    user: str
    password: str
    rule: str


BANKS = {
    "boursorama": Bank("BoursoBank", 180, r"\d+", r"[A-Za-z0-9]+",
                       "The customer number has digits only, the password letters and digits."),
    "lcl": Bank("LCL", 400, r"\d{10}", r"\d{6}", "The customer number has 10 digits, the personal code 6."),
}


class Woob(Source):
    kind = "woob"
    title = "BoursoBank or LCL (Woob)"
    about = "Signs in to the bank's website once a day through Woob and reads your accounts there."
    every = 1440
    rare = True
    address = ("bank",)
    fields = (
        Field("bank", "Bank", kind="choice", choices=tuple((k, b.title) for k, b in BANKS.items())),
        Field("user", "Customer number"),
        Field("password", "Password or personal code", kind="secret"),
        Field("proxy", "Proxy", needed=False, hint="For example socks5h://192.0.2.1:1080. The bank is then only "
                                                   "contacted through it."),
    )

    def check(self):
        bank = BANKS.get(self.config.get("bank"))
        if bank is None:
            raise Failed("Choose a bank.")
        if not (re.fullmatch(bank.user, str(self.config.get("user") or ""), re.ASCII)
                and re.fullmatch(bank.password, str(self.config.get("password") or ""), re.ASCII)):
            raise Failed(bank.rule)
        proxy = self.config.get("proxy") or ""
        if proxy and not re.fullmatch(r"(socks5h|https?)://([\w.-]+|\[[0-9a-fA-F:]+\]):\d{1,5}", proxy):
            raise Failed("The proxy must look like socks5h://192.0.2.1:1080 or http://192.0.2.1:3128.")

    def fetch(self, since, answer=None):
        self.check()
        bank = BANKS[self.config["bank"]]
        self._check_refused(bank, answer)
        whose = hashlib.sha256(f"{self.config['bank']}\0{self.config['user']}".encode()).hexdigest()[:16]
        if self.memory.get("whose", whose) != whose:
            self.memory.clear()  # another login: nothing of the old one counts
        self.memory["whose"] = whose
        waits, given = self.memory.get("waits"), (answer or "").strip()
        if waits and (answer is None or waits["needs"] == "code" and not given):
            raise question(bank, waits)  # a run by the clock must not send one request after the other
        reply = {}
        if waits and time.time() - waits["at"] < PATIENCE:
            reply = {"code": {waits.get("field"): given}, "approve": {"resume": "1"}}.get(waits["needs"], {})
        self.memory.pop("waits", None)
        start = self._start(since, bank)
        out = self._drive(start, reply)
        if isinstance(out.get("state"), dict):
            self.memory["state"] = out["state"]
        if out.get("needs"):
            self.memory["waits"] = self._waits(out, waits, reply)
            raise question(bank, self.memory["waits"])
        if "accounts" not in out:
            raise self._trouble(bank, str(out.get("error")))
        try:
            return self._found(bank, out, start)
        except (KeyError, TypeError, ValueError, InvalidOperation):
            raise Failed("Unexpected response from Woob.") from None

    def _start(self, since, bank):
        """The first day to ask for: far back the first time, then enough to find late transactions."""
        today = date.today()
        first = max(since, today - timedelta(days=bank.longest))
        last = self.memory.get("last")
        if not last:
            return first
        return max(first, min(today - timedelta(days=AGAIN), date.fromisoformat(last) - timedelta(days=14)))

    # --- the other process -------------------------------------------------

    def _drive(self, start, reply):
        proxy = self.config.get("proxy") or ""
        asked = {"module": self.config["bank"], "proxy": proxy, "state": self.memory.get("state") or {},
                 "since": start.isoformat(), "papers": self._papers_wanted(),
                 "config": {"login": self.config["user"], "password": self.config["password"], **reply}}
        with tempfile.TemporaryDirectory(prefix="fuffies-woob-") as place:
            kept = KEPT if proxy else (*KEPT, *PROXIES, *(p.upper() for p in PROXIES))
            env = {k: os.environ[k] for k in kept if k in os.environ}
            env |= {"HOME": place, "TMPDIR": place, "LANG": "C.UTF-8", "PATH": ""}
            try:
                done = subprocess.run(  # noqa: S603
                    [f"{HOME}/bin/python", "-I", str(DRIVER), f"{HOME}/modules"], input=json.dumps(asked).encode(),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, cwd=place, timeout=RUN, check=False)
                out = json.loads(done.stdout)
            except subprocess.TimeoutExpired:
                raise Failed("The bank's website took too long.") from None
            except (OSError, ValueError):
                raise Failed("Woob could not be started. Check its installation.") from None
        if not isinstance(out, dict):
            raise Failed("Unexpected response from Woob.")
        return out

    def _papers_wanted(self):
        """Nothing for a week after it went wrong: nobody should have to approve anything for it."""
        mine, today = self.memory.setdefault("papers", {"known": []}), date.today()
        if mine.get("lost") and today - date.fromisoformat(mine["lost"]) < timedelta(days=7):
            return None
        return {"known": mine["known"], "most": PAPERS["most"],
                "since": (today - timedelta(days=PAPERS["days"])).isoformat()}

    def _papers(self, bank, out):
        mine, found = self.memory.setdefault("papers", {"known": []}), []
        mine.pop("lost", None)
        if out.get("lost"):
            mine["lost"] = date.today().isoformat()
        for p in out.get("papers") or ():
            content, day = base64.b64decode(p["content"]), date.fromisoformat(p["day"])
            since, until = period(content, day)
            found.append(Paper(self.memory["keys"][p["account"]], f"{bank.title} {until:%Y-%m-%d}.pdf", content,
                               since, until))
            mine["known"].append(p["id"])
        return found

    @staticmethod
    def _waits(out, before, reply):
        waits = {"needs": out["needs"], "at": time.time()}
        if out["needs"] == "again":  # the code was wrong; the bank still waits for the right one
            return {**(before or {}), **waits, "needs": "code", "wrong": True}
        return {**waits, "field": out.get("field"), "by": out.get("by"),
                "late": bool(before and not reply and before["needs"] in ("code", "approve"))}

    # --- what it brought ---------------------------------------------------

    def _found(self, bank, out, start):
        statements, notes, missing = [], [], []
        names, keys = self.memory.setdefault("names", {}), self.memory.setdefault("keys", {})
        listed = {a["id"] for a in out["accounts"]}
        for a in out["accounts"]:
            # The IBAN page fails at times: an account keeps the key it had first.
            key = keys.setdefault(a["id"], clean_iban(a["iban"]) or f"{self.config['bank']}:{a['id']}")
            names[a["id"]] = name = a["name"] or bank.title
            rows = [Row(date.fromisoformat(r["day"]), Decimal(r["amount"]), r["label"] or r["raw"],
                        "" if r["raw"] == r["label"] else r["raw"], pending=bool(r["pending"])) for r in a["rows"]]
            days = [r.day for r in rows if not r.pending]
            # BoursoBank cuts a list without saying so: only the days up to its oldest transaction are certain then.
            since = start if a["complete"] else min(days, default=None)
            balance = None if a["balance"] is None else Decimal(a["balance"])
            if doubtful(self.memory, key, days, start):
                since = balance = None
                notes.append(f"{bank.title} did not send all transactions for {name}.")
            statements.append(Statement(key, name, rows, since=since, balance=balance, currency=a["currency"]))
        if out.get("unknown"):
            notes.append(f"Accounts of an unknown type were left out: {out['unknown']}.")
        since_when, today = self.memory.setdefault("gone", {}), date.today()
        for i in listed:
            since_when.pop(i, None)
        gone = [names[i] for i in keys if i not in listed  # after two weeks it is taken for closed
                and today - date.fromisoformat(since_when.setdefault(i, today.isoformat())) < timedelta(days=14)]
        if gone:
            missing.append(f"{bank.title} did not list: {', '.join(gone)}.")
        self.memory["last"] = today.isoformat()
        return Found(statements=statements, papers=self._papers(bank, out), note=" ".join([*notes, *missing]),
                     missing=" ".join(missing))

    # --- what went wrong ---------------------------------------------------

    def _digest(self, salt):
        text = "\0".join(str(self.config[k]) for k in ("bank", "user", "password"))
        return hashlib.scrypt(text.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()

    def _check_refused(self, bank, answer):
        old = self.memory.get("refused")
        if not old:
            return
        same = hmac.compare_digest(old["digest"], self._digest(old["salt"]))
        if same and (old["why"] == "password" or answer is None):
            raise refusal(bank, old["why"])
        del self.memory["refused"]

    def _trouble(self, bank, word):
        if word in ("password", "locked", "expired"):
            salt = secrets.token_hex(16)
            self.memory["refused"] = {"salt": salt, "digest": self._digest(salt), "why": word}
            return refusal(bank, word)
        if word in ("cancelled", "late", "changed"):
            self.memory.pop("state", None)  # perhaps the old session is the reason
        return Failed({
            "away": f"{bank.title} is not responding. Fuffies will try again at the next update.",
            "blocked": f"{bank.title} blocked the request as automated.",
            "cancelled": f"The sign-in was rejected in the {bank.title} app.",
            "late": f"The sign-in was not approved in the {bank.title} app in time.",
            "method": f"{bank.title} asks for a kind of approval that Woob does not support.",
            "proxy": "The proxy is not responding. The bank was not contacted without it.",
            "woob": "Woob could not be started. Check its installation.",
        }.get(word, f"The {bank.title} website has changed, or Woob cannot read it."))


def period(content, day):
    """The days a statement is about: as it says, else the month before it was issued."""
    try:
        said = read("statement.pdf", content).statements
    except Failed:
        said = []
    since = min((s.since or min((r.day for r in s.rows), default=day) for s in said), default=None)
    until = max((s.until or max((r.day for r in s.rows), default=day) for s in said), default=None)
    if since and until and since <= until and abs(until - day) < timedelta(days=45):
        return since, until
    end = day.replace(day=1) - timedelta(days=1) if day.day <= 10 else day
    return end.replace(day=1), end


def refusal(bank, why):
    if why == "locked":
        return NeedsYou(f"{bank.title} has locked this access. Unlock it with the bank, then continue.")
    if why == "expired":
        return NeedsYou(f"{bank.title} requires a new password. Change it on its website and update it in the "
                        "settings, then continue.")
    return Failed(f"{bank.title} rejected the customer number or password. Fuffies will not try again until you "
                  "update them, because banks lock access after a few failed attempts.")


def question(bank, waits):
    late = "The last request has expired. " if waits.get("late") else ""
    if waits["needs"] == "code":
        wrong = "That code was not accepted. " if waits.get("wrong") else ""
        by = {"sms": " by SMS", "email": " by email"}.get(waits.get("by"), "")
        return NeedsYou(f"{late}{wrong}Enter the code that {bank.title} sent you{by}.", kind="code")
    if waits["needs"] == "approve":
        return NeedsYou(f"{late}Approve the sign-in in the {bank.title} app, then continue.")
    if waits["needs"] == "mfa":
        return NeedsYou(f"{bank.title} requires strong authentication, which Woob cannot do. Sign in once on the "
                        "bank's website and approve it there, then continue.")
    return NeedsYou(f"{bank.title} has a message or a request for you. Sign in on its website and deal with it, "
                    "then continue.")
