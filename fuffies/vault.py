"""Logins from an rbw vault, read when a source needs them and kept nowhere.

This is a client of rbw-agent's remote API (https://github.com/pschmitt/rbw/blob/main/docs/remote-api.md)
with a certificate of its own. rbw's policy for that certificate says which fields it may read.
"""

import os
import ssl
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from .sources import Failed


class Locked(Failed):
    """The vault is locked, or its agent is not running. Nothing is wrong with the source."""

    soon = 15


@dataclass(frozen=True)
class Entry:
    """One field of an item, as the configuration names it: { rbw = "<item id>", field = "password" }."""

    item: str
    field: str = "password"


def entry_of(value):
    """An Entry if the value of a setting is one, else None."""
    if isinstance(value, dict) and "rbw" in value and set(value) <= {"rbw", "field"}:
        return Entry(str(value["rbw"]), str(value.get("field", "password")))
    return None


class Vault:
    def __init__(self, url, ca, cert, key, account="", transport=None):
        """`ca`, `cert` and `key` are paths, read again for each run: rbw may have issued a new certificate."""
        self.url, self.account, self.transport = url.rstrip("/"), account, transport
        self.files = [os.path.expandvars(p["file"] if isinstance(p, dict) else p) for p in (ca, cert, key)]

    def fill(self, config):
        """The settings of a source with every Entry replaced by what the vault says.

        A one-time code is only good for seconds: it becomes a function that reads it when the bank asks."""
        wanted = {name: value for name, value in config.items() if isinstance(value, Entry)}
        codes = {name: value for name, value in wanted.items() if value.field == "totp"}
        now = self._values({name: value for name, value in wanted.items() if name not in codes})
        return config | now | {name: lambda e=entry: self._values({"code": e})["code"] for name, entry in codes.items()}

    def _values(self, wanted):
        if not wanted:
            return {}
        try:
            if self.transport:
                trust = True
            else:
                trust = ssl.create_default_context(cafile=self.files[0])
                trust.load_cert_chain(self.files[1], self.files[2])
        except (OSError, ssl.SSLError):
            raise Failed("The certificate for the rbw vault cannot be read.") from None
        headers = {"X-Rbw-Account": self.account} if self.account else {}
        with httpx.Client(verify=trust, headers=headers, timeout=20, transport=self.transport,
                          trust_env=False) as client:
            return {name: self._read(client, entry) for name, entry in wanted.items()}

    def _read(self, client, entry):
        item, field = quote(entry.item, safe=""), quote(entry.field, safe="")
        try:
            answer = client.get(f"{self.url}/v1/items/{item}/fields/{field}")
        except httpx.HTTPError:
            raise Locked("The rbw vault is not responding. Fuffies will try again soon.") from None
        if answer.status_code == 423:
            raise Locked("The rbw vault is locked. Fuffies will try again soon.")
        if answer.status_code in (401, 403, 404):
            raise Failed(f"The rbw vault did not allow access to “{entry.field}”. Check the policy.")
        if answer.status_code != 200:
            raise Locked(f"The rbw vault returned an error ({answer.status_code}). Fuffies will try again soon.")
        try:
            value = answer.json()["value"]
        except (ValueError, KeyError, TypeError):
            value = None
        if not isinstance(value, str) or not value:
            raise Failed(f"The rbw vault has no “{entry.field}” for this login.")
        return value
