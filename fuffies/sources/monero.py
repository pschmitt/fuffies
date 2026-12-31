"""Monero, through a monero-wallet-rpc server that has the wallet open. Only questions, never a payment."""

import hashlib
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

import httpx

from . import Failed, Field, Found, Row, Source, Wallet


def coins(atomic):
    return Decimal(atomic).scaleb(-12)


class Monero(Source):
    kind = "monero"
    title = "Monero wallet"
    site = "getmonero.org"
    about = ("Balance and payments from a monero-wallet-rpc server with an open wallet. "
             "A view-only wallet does not show outgoing payments.")
    every = 60
    fields = (
        Field("server", "monero-wallet-rpc address", hint="For example http://localhost:18083"),
        Field("user", "User", needed=False),
        Field("password", "Password", "secret", needed=False),
        Field("name", "Wallet name", needed=False, hint="Shown in Fuffies", default="Monero"),
    )
    transport = None  # tests put theirs here

    def _server(self):
        server = (self.config.get("server") or "").strip().rstrip("/")
        if server and "://" not in server:
            server = "http://" + server
        return server if server.endswith("/json_rpc") else server + "/json_rpc"

    def check(self):
        """Raises Failed if the values are no good."""
        if not re.match(r"https?://[^/\s]", self._server()):
            raise Failed("The monero-wallet-rpc address is missing or not a valid URL.")

    def _ask(self, method, **params):
        try:
            answer = self.client.post(self._server(), json={"jsonrpc": "2.0", "id": "0", "method": method,
                                                            "params": params})
        except httpx.HTTPError:
            raise Failed("The Monero wallet server is not responding.") from None
        if answer.status_code == 401:
            raise Failed("The Monero wallet server rejected the user name or password.")
        if answer.status_code != 200:
            raise Failed(f"The Monero wallet server returned an error ({answer.status_code}).")
        try:
            data = answer.json()
        except ValueError:
            raise Failed("This is not a monero-wallet-rpc server.") from None
        if "result" not in data:
            code = (data.get("error") or {}).get("code")
            if code == -13:
                raise Failed("The Monero wallet server has no wallet open.")
            raise Failed(f"The Monero wallet server returned an error ({code}).")
        return data["result"]

    def fetch(self, since, answer=None):
        self.check()
        user = self.config.get("user")
        auth = httpx.DigestAuth(user, self.config.get("password") or "") if user else None
        found, title = Found(), self.config.get("name") or "Monero"
        with httpx.Client(transport=self.transport, auth=auth, timeout=60) as self.client:
            for account in self._ask("get_accounts").get("subaddress_accounts", []):
                number = account["account_index"]
                units, rows = self._account(number, account["balance"])  # locked coins are in it
                if number and not units and not rows:
                    continue
                key = "xmr-" + hashlib.sha256(account["base_address"].encode()).hexdigest()[:16]
                label = account.get("label") or f"account {number}"
                found.wallets.append(Wallet(key, f"{title}, {label}" if number else title, "XMR", coins(units), rows))
        return found

    def _account(self, number, balance):
        """(units, rows) of one account, one row per transaction."""
        listed = self._ask("get_transfers", account_index=number, **{"in": True}, out=True, pending=True, pool=True)
        change, about, arriving = defaultdict(int), {}, 0
        own = None
        for where in ("in", "out", "pending", "pool"):
            for t in listed.get(where) or []:
                txid, amount = t["txid"], t["amount"]
                if where in ("out", "pending"):
                    if own is None and t.get("destinations"):
                        own = {a["address"] for a in self._ask("get_address", account_index=number)["addresses"]}
                    if t.get("destinations") and all(d["address"] in own for d in t["destinations"]):
                        amount = 0  # to oneself: only the fee is gone
                    amount = -amount - t.get("fee", 0)
                elif where == "pool":
                    arriving += amount
                change[txid] += amount
                about.setdefault(txid, (datetime.fromtimestamp(t["timestamp"]).date(), where in ("pending", "pool"),
                                        "Mining" if t.get("type") == "block" else "", t.get("note") or ""))
        # The wallet counts coins that are on their way in only once they are in a block.
        if sum(change.values()) != balance:
            balance += arriving
        rows = [Row(day, coins(change[txid]), payee, note, txid, pending=pending)
                for txid, (day, pending, payee, note) in about.items() if change[txid]]
        return balance, sorted(rows, key=lambda r: (r.day, r.ref))
