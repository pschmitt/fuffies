"""Runs one module of Woob for woob.py, in a process and with a Python of its own. Fuffies never imports this.

    python -I woob_driver.py MODULES < question > answer

The question is one JSON object: `module`, `config` (the login; codes the user gave), `proxy`, `state` (what Woob
kept of the last run) and `since`. The answer has `accounts`, or `needs` (a person), or `error`, each as one word.
No text of the bank or of an exception is passed on. Nothing is written to disk, and nothing is updated: Woob gets
the modules of the folder it is given.
"""

import json
import logging
import os
import sys
from datetime import date, datetime, timedelta

SLACK = timedelta(days=10)  # how far out of order a bank may list its transactions


def main():
    question = json.load(sys.stdin)
    answer = os.fdopen(os.dup(1), "w", encoding="utf-8")
    # Whatever Woob, a library or a stack trace prints may hold account data.
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.dup2(nowhere, 2)
    logging.disable(logging.CRITICAL)
    try:
        out = run(sys.argv[1], question)
    except Exception:
        out = {"error": "woob"}
    json.dump(out, answer)
    answer.close()


def run(modules, question):
    from woob.core import WoobBase

    memory = storage(question["state"])
    config = {**question["config"], "request_information": "1"}  # the bank may ask the user something
    if question["proxy"]:
        only_through(question["proxy"])
        config |= {"_proxy": question["proxy"], "_proxy_ssl": question["proxy"]}
    bank = WoobBase(modules).load_backend(question["module"], "fuffies", config, memory)
    try:
        out = accounts(bank, date.fromisoformat(question["since"]))
    except Exception as error:
        out = said(error)
    try:
        if bank._browser is not None:
            bank.dump_state()
        json.dumps(memory.kept)
        out["state"] = memory.kept
    except Exception:
        out["state"] = {}
    return out


def storage(state):
    from woob.tools.storage import IStorage

    class Storage(IStorage):
        """Woob's session in memory. Fuffies keeps it."""

        def __init__(self):
            self.kept = dict(state)

        def load(self, what, name, default=None):
            self.kept = {**(default or {}), **self.kept}

        def save(self, what, name):
            pass

        def set(self, what, name, key, value):
            self.kept[key] = value

        def delete(self, what, name, key):
            self.kept.pop(key, None)

        def get(self, what, name, key, default=None):
            return self.kept.get(key, default)

    return Storage()


class Direct(Exception):  # noqa: N818
    """A request was about to leave by another way than the proxy."""


def only_through(proxy):
    """Refuse every request that would not use the proxy, whoever makes it."""
    from requests.adapters import HTTPAdapter
    from requests.utils import select_proxy
    send = HTTPAdapter.send

    def guarded(self, request, *args, **more):
        if args or select_proxy(request.url, more.get("proxies")) != proxy:
            raise Direct
        return send(self, request, **more)
    HTTPAdapter.send = guarded


# --- what the bank has -----------------------------------------------------

def accounts(bank, since):
    from woob.capabilities.bank import Account
    # Cards are left out: their sum is a transaction of the account they belong to.
    cash = {Account.TYPE_CHECKING, Account.TYPE_SAVINGS, Account.TYPE_DEPOSIT}
    listed = list(bank.iter_accounts())
    return {"accounts": [account(bank, a, since) for a in listed if a.type in cash],
            "unknown": sum(a.type == Account.TYPE_UNKNOWN for a in listed)}


def account(bank, found, since):
    rows, complete = booked(bank, found, since)
    return {"id": str(found.id), "iban": text(found.iban), "name": text(found.label),
            "currency": text(found.currency) or "EUR", "balance": number(found.balance),
            "rows": rows + waiting(bank, found), "complete": complete}


def booked(bank, found, since):
    """(rows, whether the list went back to `since`)"""
    rows, complete, marked = [], False, []
    for one in bank.iter_history(found):
        day = day_of(one)
        if day is None or number(one.amount) is None:
            raise ValueError("a transaction without a day or an amount")
        if day < since:
            complete = True
            if day < since - SLACK:
                break
            continue
        rows.append(row(one, day, False))
        marked.append(getattr(one, "_is_accounted", None) is False)
    # LCL marks what it has booked. No mark at all means that it does not say.
    if not all(marked):
        for one, open_ in zip(rows, marked, strict=True):
            one["pending"] = open_
    return rows, complete


def waiting(bank, found):
    try:
        coming = [one for one in bank.iter_coming(found) if one.coming is True]
    except NotImplementedError:
        return []
    # What is only announced for a later day has not happened yet.
    return [row(one, day_of(one), True) for one in coming
            if day_of(one) and day_of(one) <= date.today() and number(one.amount) is not None]


def row(one, day, pending):
    return {"day": day.isoformat(), "amount": number(one.amount), "label": text(one.label), "raw": text(one.raw),
            "pending": pending}


def day_of(one):
    from woob.capabilities.base import empty
    if empty(one.date):
        return None
    return one.date.date() if isinstance(one.date, datetime) else one.date


def text(value):
    from woob.capabilities.base import empty
    return "" if empty(value) else " ".join(str(value).split())


def number(value):
    from woob.capabilities.base import empty
    return None if empty(value) else str(value)


# --- what went wrong -------------------------------------------------------

def said(error):
    """One word for what Woob raised, and what the user has to do."""
    import requests
    from woob import exceptions as e
    from woob.capabilities.bank import NoAccountsException

    if isinstance(error, e.BrowserUserBanned):
        return {"error": "locked"}
    if isinstance(error, e.BrowserIncorrectPassword):
        return {"needs": "again"} if set(error.bad_fields or ()) & {"code", "email_code"} else {"error": "password"}
    if isinstance(error, e.BrowserPasswordExpired):
        return {"error": "expired"}
    if isinstance(error, e.SentOTPQuestion):
        return {"needs": "code", "field": error.fields[0].id,
                "by": error.medium_type if error.medium_type in ("sms", "email") else ""}
    if isinstance(error, e.DecoupledValidation):
        return {"needs": "approve"}
    if isinstance(error, e.AuthMethodNotImplemented):
        return {"error": "method"}
    if isinstance(error, e.ActionNeeded):
        mfa = getattr(error, "action_type", None) == e.ActionType.PERFORM_MFA
        return {"needs": "mfa" if mfa else "visit"}
    if isinstance(error, NoAccountsException):
        return {"accounts": [], "unknown": 0}
    cause = error
    while cause is not None:  # requests has no name of its own for a SOCKS proxy that is away
        if type(cause).__module__ == "socks":
            return {"error": "proxy"}
        cause = cause.__cause__ or cause.__context__
    words = (
        ((Direct, requests.exceptions.ProxyError), "proxy"),
        (e.AppValidationExpired, "late"),
        (e.AppValidationError, "cancelled"),
        ((e.BrowserInteraction, e.NeedInteractive, e.CaptchaQuestion), "method"),
        (e.ScrapingBlocked, "blocked"),
        ((e.BrowserUnavailable, requests.exceptions.ConnectionError, requests.exceptions.Timeout), "away"),
    )
    return {"error": next((word for kinds, word in words if isinstance(error, kinds)), "changed")}


if __name__ == "__main__":
    main()
