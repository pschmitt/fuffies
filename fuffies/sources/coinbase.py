"""Balances and movements of the user's own Coinbase account, with an API key that can only view."""

import base64
import binascii
import json
import re
import secrets
import time
from datetime import datetime
from decimal import Decimal

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from . import Failed, Field, Found, Row, Source, Statement, Wallet

HOST = "api.coinbase.com"
PAGES = 20  # of 100 movements; more than that is not listed
BAD_KEY = "The private key is incomplete. Copy it from the file you downloaded from Coinbase."


def read_key(name, text):
    """(name, private key) from the two fields, or from Coinbase's JSON file in the second one."""
    text = (text or "").strip()
    if text.startswith("{"):
        try:
            data = json.loads(text, strict=False)
            name, text = name or data.get("name") or data.get("id"), str(data.get("privateKey") or "")
        except ValueError:
            raise Failed(BAD_KEY) from None
    name = (name or "").strip()
    if not name:
        raise Failed("The name of the API key is missing.")
    pem = re.search(r"-----BEGIN ([A-Z ]+)-----(.*?)-----END", text, re.DOTALL)
    try:
        if pem:  # a form may have eaten the line breaks
            body = re.sub(r"\\n|\s", "", pem[2])
            lines = "\n".join(body[i:i + 64] for i in range(0, len(body), 64))
            key = load_pem_private_key(f"-----BEGIN {pem[1]}-----\n{lines}\n-----END {pem[1]}-----\n".encode(), None)
        else:
            raw = base64.b64decode(re.sub(r"\\n|\s", "", text), validate=True)
            if len(raw) != 64:
                raise ValueError
            key = ed25519.Ed25519PrivateKey.from_private_bytes(raw[:32])
    except (ValueError, TypeError, binascii.Error):
        raise Failed(BAD_KEY) from None
    if not isinstance(key, ed25519.Ed25519PrivateKey) and getattr(getattr(key, "curve", 0), "name", "") != "secp256r1":
        raise Failed("This is not a Coinbase API key.")
    return name, key


class Coinbase(Source):
    kind = "coinbase"
    title = "Coinbase"
    site = "coinbase.com"
    about = "Balances of your Coinbase account. Needs a view-only API key from the Coinbase Developer Platform."
    fields = (
        Field("name", "API key name", needed=False,
              hint="organizations/…/apiKeys/…, not needed if you paste the whole JSON file below"),
        Field("key", "Private key", "secret", "The key or the whole JSON file. Only the “View” permission is needed."),
    )
    transport = None  # tests put theirs here

    def check(self):
        """Raises Failed if the values are no good."""
        read_key(self.config.get("name"), self.config.get("key"))

    def _get(self, path):
        now = int(time.time())
        token = jwt.encode(
            {"sub": self.name, "iss": "cdp", "nbf": now, "exp": now + 120, "uri": f"GET {HOST}{path.split('?')[0]}"},
            self.key, algorithm="ES256" if isinstance(self.key, ec.EllipticCurvePrivateKey) else "EdDSA",
            headers={"kid": self.name, "nonce": secrets.token_hex(16)})
        try:
            answer = self.client.get(f"https://{HOST}{path}", headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError:
            raise Failed("Coinbase is not responding.") from None
        if answer.status_code == 401:
            raise Failed("Coinbase rejected the API key. It may have been deleted or restricted to another IP address.")
        if answer.status_code == 403:
            raise Failed("The API key cannot view the account. Give it the “View” permission.")
        if answer.status_code == 429:
            raise Failed("Too many requests to Coinbase. Fuffies will try again at the next update.")
        if answer.status_code != 200:
            raise Failed(f"Coinbase returned an error ({answer.status_code}).")
        try:
            return answer.json()
        except ValueError:
            raise Failed("Unexpected response from Coinbase.") from None

    def _pages(self, path, most):
        """All entries of a list; None if there are more than `most` pages."""
        out = []
        for _ in range(most):
            data = self._get(path)
            out += data.get("data") or []
            path = (data.get("pagination") or {}).get("next_uri")
            if not path:
                return out
            if not path.startswith("/v2/"):
                raise Failed("Unexpected response from Coinbase.")
        return None

    def fetch(self, since, answer=None):
        self.name, self.key = read_key(self.config.get("name"), self.config.get("key"))
        found, seen = Found(), set(self.memory.get("seen", []))
        with httpx.Client(transport=self.transport, timeout=30) as self.client:
            accounts = self._pages("/v2/accounts?limit=100", PAGES)
            if accounts is None:
                raise Failed("Unexpected response from Coinbase: too many accounts.")
            for a in accounts:
                units, currency, key = Decimal(a["balance"]["amount"]), a["balance"]["currency"], a["id"]
                if not units and key not in seen:
                    continue  # Coinbase lists every currency it knows
                seen.add(key)
                name = a.get("name") or currency
                name = name if "coinbase" in name.lower() else f"Coinbase {name}"
                if a.get("type") == "fiat":
                    found.statements.append(Statement(key, name, balance=units, currency=currency))
                else:
                    found.wallets.append(Wallet(key, name, currency, units, self._rows(key, units)))
            try:
                rights = self._get("/api/v3/brokerage/key_permissions")
            except Failed:
                rights = {}
        if rights.get("can_trade") or rights.get("can_transfer"):
            found.note = "This API key can do more than view. A view-only key is safer."
        self.memory["seen"] = sorted(seen)
        return found

    def _rows(self, key, units):
        """The movements, but only if they explain the balance: half a history would show wrong amounts."""
        rows = []
        for t in self._pages(f"/v2/accounts/{key}/transactions?limit=100", PAGES) or []:
            if t.get("status") != "completed":
                continue
            details = t.get("details") or {}
            rows.append(Row(datetime.fromisoformat(t["created_at"]).astimezone().date(), Decimal(t["amount"]["amount"]),
                            note=t.get("description") or details.get("title") or "", ref=t["id"]))
        rows.sort(key=lambda r: (r.day, r.ref))
        return rows if sum(r.amount for r in rows) == units else []
