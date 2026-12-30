"""Bitcoin, watch-only: addresses and extended public keys, looked up on an Esplora server.

An extended public key never leaves this machine, only the addresses made from
it do. Private keys and seed words are refused. All arithmetic here is on public
data, so it does not have to take the same time for every input.
"""

import hashlib
import hmac
import re
import time
from datetime import date, datetime
from decimal import Decimal

import httpx
from cryptography.hazmat.primitives.asymmetric import ec

from . import Failed, Field, Found, Row, Source, Wallet

SERVER = "https://mempool.space/api"
GAP = 20  # that many unused addresses in a row end a chain
MOST = 2000  # payments per address; more than that is no personal wallet
FULL = 7 * 86400  # seconds until emptied addresses are asked again
CONFIRMED = 25  # payments per page

# --- encodings ---------------------------------------------------------------

BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BECH32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _twice(data):
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def _hash160(data):
    return hashlib.new("ripemd160", hashlib.sha256(data).digest()).digest()


def base58(data):
    data += _twice(data)[:4]
    number, out = int.from_bytes(data), ""
    while number:
        number, rest = divmod(number, 58)
        out = BASE58[rest] + out
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + out


def unbase58(text):
    """The bytes without their checksum; None if it is not valid."""
    if not text or len(text) > 120 or any(c not in BASE58 for c in text):
        return None
    number = 0
    for c in text:
        number = number * 58 + BASE58.index(c)
    zeros = len(text) - len(text.lstrip("1"))
    data = b"\0" * zeros + number.to_bytes((number.bit_length() + 7) // 8)
    return data[:-4] if len(data) > 4 and _twice(data[:-4])[:4] == data[-4:] else None


def _polymod(values):
    check = 1
    for v in values:
        top, check = check >> 25, (check & 0x1FFFFFF) << 5 ^ v
        for i, part in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            check ^= part if top >> i & 1 else 0
    return check


SPREAD = [3, 3, 0, 2, 3]  # "bc" the way the checksum wants it


def segwit(version, program):
    number, bits = int.from_bytes(program), len(program) * 8
    pad = -bits % 5
    number, count = number << pad, (bits + pad) // 5
    values = [version] + [number >> 5 * (count - 1 - i) & 31 for i in range(count)]
    check = _polymod([*SPREAD, *values, 0, 0, 0, 0, 0, 0]) ^ (0x2BC830A3 if version else 1)
    return "bc1" + "".join(BECH32[v] for v in values + [check >> 5 * (5 - i) & 31 for i in range(6)])


def address(text):
    """The address the way everybody writes it; None if it is not a Bitcoin address."""
    data = unbase58(text)
    if data is not None:
        return text if len(data) == 21 and data[0] in (0, 5) else None
    if text not in (text.lower(), text.upper()):
        return None
    text = text.lower()
    values = [BECH32.find(c) for c in text[3:]]
    if not text.startswith("bc1") or not 14 <= len(text) <= 90 or -1 in values or values[0] > 16:
        return None
    version, count = values[0], len(values) - 7
    size, pad = divmod(count * 5, 8)
    number = 0
    for v in values[1:-6]:
        number = number << 5 | v
    if pad > 4 or number & (1 << pad) - 1 or not 2 <= size <= 40 or (version == 0 and size not in (20, 32)):
        return None
    return text if _polymod(SPREAD + values) == (0x2BC830A3 if version else 1) else None


# --- extended public keys (BIP32) ----------------------------------------------

P = 2**256 - 2**32 - 977
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
KINDS = {  # version bytes -> how its addresses may look
    "0488b21e": ("legacy", "nested", "native"),  # xpub; many wallets write it for every kind
    "049d7cb2": ("nested",),  # ypub
    "04b24746": ("native",),  # zpub
}


def _point(key):
    """A compressed key as a point; None if it is not on the curve."""
    x = int.from_bytes(key[1:])
    square = (pow(x, 3, P) + 7) % P
    y = pow(square, (P + 1) // 4, P)
    if key[0] not in (2, 3) or x >= P or y * y % P != square:
        return None
    return x, y if y % 2 == key[0] % 2 else P - y


def _add(a, b):
    """The sum of two points; None is infinity."""
    if a[0] == b[0]:
        if (a[1] + b[1]) % P == 0:
            return None
        slope = 3 * a[0] * a[0] * pow(2 * a[1], -1, P)
    else:
        slope = (b[1] - a[1]) * pow(b[0] - a[0], -1, P)
    x = (slope * slope - a[0] - b[0]) % P
    return x, (slope * (a[0] - x) - a[1]) % P


def child(key, chain, index):
    """The public child (key, chain code); None for the one in 2^127 that does not exist."""
    mixed = hmac.digest(chain, key + index.to_bytes(4), "sha512")
    left = int.from_bytes(mixed[:32])
    if not 0 < left < N:
        return None
    step = ec.derive_private_key(left, ec.SECP256K1()).public_key().public_numbers()
    point = _add((step.x, step.y), _point(key))
    return point and (bytes([2 + point[1] % 2]) + point[0].to_bytes(32), mixed[32:])


def extended(text):
    """(kinds, key, chain code) of an xpub, ypub or zpub; None if it is something else."""
    data = unbase58(text)
    if data is None or len(data) != 78 or data[:4].hex() not in KINDS or _point(data[45:]) is None:
        return None
    return KINDS[data[:4].hex()], data[45:], data[13:45]


def make(kind, key):
    if kind == "legacy":
        return base58(b"\0" + _hash160(key))
    if kind == "nested":
        return base58(b"\5" + _hash160(b"\0\x14" + _hash160(key)))
    return segwit(0, _hash160(key))


# --- what the user typed -------------------------------------------------------

B58 = "[1-9A-HJ-NP-Za-km-z]"
PRIVATE = re.compile(rf"[a-zA-Z]prv{B58}{{50,}}"
                     rf"|(?<!\w)([5KL]{B58}{{50,51}}|6P{B58}{{56}}|(0x)?[0-9a-fA-F]{{64}})(?!\w)")


def read(text):
    """[(word, label)] of the lines. Refuses secrets, and never repeats what was typed."""
    out, strange, first = [], [], None
    for n, line in enumerate(text.splitlines(), 1):
        words = line.split()
        if not words:
            continue
        word = address(words[0]) or (words[0] if extended(words[0]) else None)
        if any(PRIVATE.search(w) for w in words[word is not None:]):
            raise Failed(f"Line {n} looks like a private key. Never give it to anybody, this app only needs addresses "
                         "or the extended public key (xpub, ypub, zpub).")
        if word is None:
            strange += words
            first = first or n
        elif word not in [w for w, _ in out]:
            out.append((word, " ".join(words[1:])[:40]))
    if sum(bool(re.fullmatch(r"[a-zA-Z]{3,8}", w)) for w in strange) >= 12:
        raise Failed("These look like the seed words of a wallet. Never give them to anybody, this app only needs "
                     "addresses or the extended public key (xpub, ypub, zpub).")
    if first:
        raise Failed(f"Line {first} is neither a Bitcoin address nor an extended public key (xpub, ypub, zpub).")
    if not out:
        raise Failed("There is no address and no extended public key yet.")
    return out


def coins(satoshi):
    return Decimal(satoshi).scaleb(-8)


class Bitcoin(Source):
    kind = "bitcoin"
    title = "Bitcoin wallet"
    about = "Balance and payments of a wallet, from its addresses or its extended public key. It can never spend."
    every = 60
    fields = (
        Field("keys", "Addresses or extended public keys", "lines",
              "One per line: an address, or an xpub, ypub or zpub. A name may follow after a space. "
              "Never a private key or seed words."),
        Field("server", "Esplora server", needed=False, default=SERVER,
              hint="This server gets to see your addresses, never the extended key. With one of your own they stay "
                   "private."),
    )
    transport = None  # tests put theirs here
    pause = 2.0  # seconds, when the server says "not so fast"

    def check(self):
        """Raises Failed if the values are no good. To be called before they are stored."""
        read(self.config.get("keys") or "")
        if not re.match(r"https?://[^/\s]", self._server()):
            raise Failed("The address of the server has to start with https:// or http://.")

    def _server(self):
        return (self.config.get("server") or SERVER).strip().rstrip("/")

    def fetch(self, since, answer=None):
        self.check()
        found, notes = Found(), []
        old, new = self.memory.get("wallets", {}), {}
        with httpx.Client(transport=self.transport, timeout=30) as self.client:
            for word, label in read(self.config["keys"]):
                key = "btc-" + hashlib.sha256(word.encode()).hexdigest()[:16]
                name = label or f"Bitcoin {word[:4]}…{word[-4:]}"
                state = old.get(key) or {}
                units = self._scan(word, state)
                if state["whole"] and units != sum(t[1] for t in state["txs"].values()):
                    state = {}  # the chain was rewritten, or a payment slipped through: once more from the start
                    units = self._scan(word, state)
                new[key] = state
                if not state["whole"]:
                    notes.append(f"{name} has too many payments to list, so only its balance is shown.")
                elif not state["txs"]:
                    notes.append(f"Nothing was ever paid to {name}. For a Taproot wallet, give its addresses instead.")
                rows = [Row(date.fromisoformat(day), coins(change), note=note, ref=txid, pending=pending)
                        for txid, (day, change, note, pending) in state["txs"].items() if change]
                rows.sort(key=lambda r: (r.day, r.ref))
                found.wallets.append(Wallet(key, name, "BTC", coins(units), rows if state["whole"] else []))
        self.memory["wallets"] = new
        found.note = " ".join(notes)
        return found

    # --- the server ----------------------------------------------------------

    def _get(self, path):
        for attempt in range(4):
            try:
                answer = self.client.get(f"{self._server()}/{path}")
            except httpx.HTTPError:
                raise Failed("The Bitcoin server does not answer.") from None
            if answer.status_code not in (429, 502, 503, 504):
                break
            if attempt < 3:
                time.sleep(self.pause * 2**attempt)
        if answer.status_code == 429:
            raise Failed("The Bitcoin server got too many questions. The next run tries again.")
        if answer.status_code != 200:
            raise Failed(f"The Bitcoin server answers with error {answer.status_code}.")
        try:
            return answer.json()
        except ValueError:
            raise Failed("This is not an Esplora server. Its address often ends in /api.") from None

    def _payments(self, where, count):
        """All payments of an address."""
        page = self._get(f"address/{where}/txs")
        out = {t["txid"]: t for t in page}
        while page and sum(t["status"]["confirmed"] for t in out.values()) < count:
            last = [t["txid"] for t in page if t["status"]["confirmed"]]
            if len(last) < CONFIRMED:
                break
            page = [t for t in self._get(f"address/{where}/txs/chain/{last[-1]}") if t["txid"] not in out]
            out |= {t["txid"]: t for t in page}
        return out

    # --- one wallet ------------------------------------------------------------

    def _scan(self, word, state):
        """Brings `state` up to date and returns the balance in satoshi.

        state: "asked" address -> [payments, unconfirmed ones, balance], "txs" txid -> [day, change, note, pending],
        "kinds" the address types in use, "full" when everything was asked, "whole" if the list is complete.
        """
        asked, txs = state.setdefault("asked", {}), state.setdefault("txs", {})
        state["whole"] = True
        everything = time.time() - state.get("full", 0) > FULL
        waiting = {txid: t[0] for txid, t in txs.items() if t[3]}
        for txid in waiting:  # confirmed or replaced by now; if not, it is listed again
            del txs[txid]
        fresh, own = {}, set()

        def look(where, always=False):
            """Asks about one address; True if it was ever used."""
            own.add(where)
            before = asked.get(where)
            if before and before[0] and not (before[1] or before[2] or always or everything):
                return True  # used and emptied, wallets do not take such an address again
            stats = self._get(f"address/{where}")
            chain, pool = stats["chain_stats"], stats["mempool_stats"]
            now = [chain["tx_count"], pool["tx_count"],
                   sum(s["funded_txo_sum"] - s["spent_txo_sum"] for s in (chain, pool))]
            if now[0] > MOST:
                state["whole"] = False
            elif (now != before or now[1]) and (now[0] or now[1]):
                fresh.update(self._payments(where, now[0]))
            asked[where] = now
            return bool(now[0] or now[1])

        parts = extended(word)
        if parts is None:
            look(word, always=True)
        else:
            kinds, key, code = parts
            used = [k for k in state.get("kinds") or kinds if self._chain(key, code, k, 0, look)]
            for k in used:
                self._chain(key, code, k, 1, look)
            state["kinds"] = used
        for txid, t in fresh.items():
            spent = sum(i["prevout"]["value"] for i in t["vin"]
                        if i.get("prevout") and i["prevout"].get("scriptpubkey_address") in own)
            got = [o["value"] for o in t["vout"] if o.get("scriptpubkey_address") in own]
            sure = t["status"]["confirmed"]
            day = (datetime.fromtimestamp(t["status"]["block_time"]).date().isoformat() if sure
                   else waiting.get(txid) or date.today().isoformat())
            within = spent and all(o.get("scriptpubkey_address") in own for o in t["vout"])
            txs[txid] = [day, sum(got) - spent, "Moved within the wallet, only the fee is gone" if within else "",
                         not sure]
        if everything:
            state["full"] = time.time()
        return sum(asked[a][2] for a in own)

    @staticmethod
    def _chain(key, code, kind, change, look):
        """Goes along the receive (0) or change (1) addresses; True if one was ever used."""
        branch, unused, index, used = child(key, code, change), 0, 0, False
        while branch and unused < GAP:
            leaf = child(*branch, index)
            index += 1
            if leaf is None:
                continue
            if look(make(kind, leaf[0])):
                unused, used = 0, True
            else:
                unused += 1
        return used
