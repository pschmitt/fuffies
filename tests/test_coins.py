"""Coins and prices, without a network: published test vectors and invented wallets."""

import base64
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

from fuffies.feed import Feed
from fuffies.sources import Failed, bitcoin, coinbase, monero, prices
from fuffies.store import Store

LONG_AGO = date(2020, 1, 1)
# BIP32, test vector 2: the master key and its child 0.
MASTER = ("xpub661MyMwAqRbcFW31YEwpkMuc5THy2PSt5bDMsktWQcFF8syAmRUapSCGu8ED9W6oDMSgv6Zz8idoc4a6mr8BDzTJY47LJhkJ8UB7"
          "WEGuduB")
CHILD = ("xpub69H7F5d8KSRgmmdJg2KhpAK8SR3DjMwAdkxj3ZuxV27CprR9LgpeyGmXUbC6wb7ERfvrnKZjXoUmmDznezpbZb7ap6r1D3tgFxHmwM"
         "kQTPH")
# BIP84, and the first account of the same words after BIP44.
ZPUB = ("zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868RvUUkgDKf31mGDtKsAYz2oz2AGu"
        "tZYs")
RECEIVE = ["bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu", "bc1qnjg0jd8228aq7egyzacy8cys3knf9xvrerkf9g"]
CHANGE = "bc1q8c6fshw2dlwun7ekn9qwf37cu2rn755upcp6el"
LEGACY = ("xpub6BosfCnifzxcFwrSzQiqu2DBVTshkCXacvNsWGYJVVhhawA7d4R5WSWGFNbi8Aw6ZRc1brxMyWMzG3DSSSSoekkudhUd9yLb6qx39"
          "T9nMdj")
TAPROOT = "bc1p5cyxnuxmeuwuvkwfem96lqzszd02n6xdcjrs20cac6yqjjwudpxqkedrcr"  # BIP86
GENESIS = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"
STRANGER = "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"  # BIP173


def stamp(day):
    return int(datetime.fromisoformat(f"{day}T12:00").timestamp())


def leaf(key, change, index):
    kinds, public, code = bitcoin.extended(key)
    return bitcoin.make(kinds[-1], bitcoin.child(*bitcoin.child(public, code, change), index)[0])


# --- keys and addresses ----------------------------------------------------------


def test_child_keys_match_bip32():
    _, key, code = bitcoin.extended(MASTER)
    assert bitcoin.child(key, code, 0) == bitcoin.extended(CHILD)[1:]


def test_addresses_match_the_published_ones():
    assert [leaf(ZPUB, 0, 0), leaf(ZPUB, 0, 1), leaf(ZPUB, 1, 0)] == [*RECEIVE, CHANGE]
    kinds, key, code = bitcoin.extended(LEGACY)
    first = bitcoin.child(*bitcoin.child(key, code, 0), 0)[0]
    assert kinds[0] == "legacy" and bitcoin.make("legacy", first) == "1LqBGSKuX5yYUonjxT5qGfpUsXKYYWeabA"
    # BIP49 has a testnet address; its script hash is the same on the main net.
    nested = bitcoin.make("nested", bytes.fromhex("03a1af804ac108a8a51782198c2d034b28bf90c8803f5a53f76276fa69a4eae77f"))
    assert nested[0] == "3" and bitcoin.unbase58(nested)[1:].hex() == "336caa13e08b96080a32b5d818d59b4ab3b36742"


def test_adding_points():
    g = bitcoin._point(ec.derive_private_key(1, ec.SECP256K1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.CompressedPoint))
    total = g
    for n in range(2, 8):
        total = bitcoin._add(total, g)
        there = ec.derive_private_key(n, ec.SECP256K1()).public_key().public_numbers()
        assert total == (there.x, there.y)
    assert bitcoin._add(g, (g[0], bitcoin.P - g[1])) is None


@pytest.mark.parametrize("text", [GENESIS, TAPROOT, *RECEIVE, "3P14159f73E4gFr7JterCCQh9QjiTjiZrG",
                                  "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqzk5jj0"])
def test_good_addresses(text):
    assert bitcoin.address(text) == text


@pytest.mark.parametrize("text", [
    "", "bc1", GENESIS[:-1] + "b", TAPROOT[:-1] + "q", RECEIVE[0][:-1] + "x", "Bc1" + RECEIVE[0][3:],
    "tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx", "mipcBbFg9gMiCh81Kj8tqqdgoZub1ZJRfn",
    "bc1p38j9r5y49hruaue7wxjce0updqjuyyx0kh56v8s25huc6995vvpql3jow4",  # BIP350: a character that does not exist
    "BC1QR508D6QEJXTDG4Y5R3ZARVARYV98GJ9P", "bc1pw5dgrnzv"])  # BIP173 and BIP350: wrong lengths
def test_bad_addresses(text):
    assert bitcoin.address(text) is None


def test_capital_letters_are_the_same_address():
    assert bitcoin.address(RECEIVE[0].upper()) == RECEIVE[0]


SEED = "abandon " * 11 + "about"
SECRETS = [
    # All published: BIP32 vector 2, the Bitcoin wiki's WIF example, the BIP39 words.
    "xprv9s21ZrQH143K31xYSDQpPDxsXRTUcvj2iNHm5NUtrGiGG5e2DtALGdso3pGz6ssrdK4PFmM8NSpSBHNqPqm55Qn3LqFtT2emdEXVYsCzC2U",
    "5HueCGU8rMjxEXxiPuD5BDku4MkFqeZyd4dZ1jvhTVqvbTLvyTJ",
    "0C28FCA386C7A227600B2FE50B7CAE11EC86D3BF1FBE471BE89827E19D72AA1D",
    SEED, SEED.replace(" ", "\n"), GENESIS + "\n" + SEED, "\n".join(f"{n}. {w}" for n, w in enumerate(SEED.split(), 1))]


@pytest.mark.parametrize("secret", SECRETS)
def test_secrets_are_refused_and_not_repeated(secret):
    source = bitcoin.Bitcoin({"keys": secret}, {})
    source.transport = httpx.MockTransport(lambda r: pytest.fail("asked the server"))
    for act in (source.check, lambda: source.fetch(LONG_AGO)):
        with pytest.raises(Failed) as error:
            act()
        text = str(error.value)
        assert "Never share" in text and not any(w in text for w in secret.split() if len(w) > 4)
    assert source.memory == {}


def test_lines_with_names():
    assert bitcoin.read(f"\n {GENESIS}  Old  paper \n{ZPUB}\n{GENESIS}\n") == [(GENESIS, "Old paper"), (ZPUB, "")]
    for text in ("", "hello", GENESIS + "\nwhat"):
        with pytest.raises(Failed):
            bitcoin.read(text)
    with pytest.raises(Failed):
        bitcoin.Bitcoin({"keys": GENESIS, "server": "file:///etc"}, {}).check()


# --- a small Esplora server ------------------------------------------------------


class Chain:
    """Payments as (txid, day or None, [(address, value) spent], [(address, value) got])."""

    def __init__(self, *payments):
        self.payments, self.asked = list(payments), []

    def __call__(self, request):
        path = request.url.path.split("/")
        assert path[:3] == ["", "api", "address"]
        where, rest = path[3], path[4:]
        self.asked.append(where)
        mine = [p for p in self.payments if where in [a for a, _ in p[2] + p[3]]]
        mine.sort(key=lambda p: p[1] or "9999", reverse=True)
        if not rest:
            return httpx.Response(200, json={"address": where, "chain_stats": self.stats(where, mine, True),
                                             "mempool_stats": self.stats(where, mine, False)})
        sure = [p for p in mine if p[1]]
        if rest[1:]:
            at = [p[0] for p in sure].index(rest[2]) + 1
            return httpx.Response(200, json=[self.show(p) for p in sure[at:at + 25]])
        return httpx.Response(200, json=[self.show(p) for p in mine if not p[1]] + [self.show(p) for p in sure[:25]])

    @staticmethod
    def stats(where, mine, sure):
        mine = [p for p in mine if bool(p[1]) == sure]
        return {"tx_count": len(mine), "funded_txo_sum": sum(v for p in mine for a, v in p[3] if a == where),
                "spent_txo_sum": sum(v for p in mine for a, v in p[2] if a == where)}

    @staticmethod
    def show(p):
        status = {"confirmed": True, "block_time": stamp(p[1])} if p[1] else {"confirmed": False}
        return {"txid": p[0], "status": status,
                "vin": [{"prevout": {"scriptpubkey_address": a, "value": v}} for a, v in p[2]] or [{"prevout": None}],
                "vout": [{"scriptpubkey_address": a, "value": v} for a, v in p[3]] + [{"value": 0}] * (not p[2])}


def wallet(chain, keys, memory=None):
    source = bitcoin.Bitcoin({"keys": keys}, json.loads(json.dumps(memory or {})))
    source.transport, source.pause = httpx.MockTransport(chain), 0
    chain.asked.clear()
    return source, source.fetch(LONG_AGO)


def moves(w):
    return [(r.ref, r.day.isoformat(), r.amount, r.pending) for r in w.rows]


def test_a_wallet_from_an_extended_key():
    chain = Chain(("a", "2026-01-05", [], [(RECEIVE[0], 100_000)]),
                  ("b", "2026-02-05", [(RECEIVE[0], 100_000)], [(STRANGER, 30_000), (CHANGE, 69_000)]),
                  ("c", None, [], [(RECEIVE[1], 5_000)]))
    source, found = wallet(chain, ZPUB + " Savings")
    w = found.wallets[0]
    assert (w.name, w.currency, w.units) == ("Savings", "BTC", D("0.00074"))
    assert moves(w)[:2] == [("a", "2026-01-05", D("0.001"), False), ("b", "2026-02-05", D("-0.00031"), False)]
    assert moves(w)[2][2:] == (D("0.00005"), True)
    assert sum(r.amount for r in w.rows) == w.units
    assert len(set(chain.asked)) == 2 + 20 + 1 + 20  # used ones and the gap, on both chains
    assert ZPUB not in json.dumps(source.memory) and ZPUB not in w.key + w.name

    # Again: the same rows, without a question about the emptied address.
    _, again = wallet(chain, ZPUB + " Savings", source.memory)
    assert again == found and RECEIVE[0] not in chain.asked

    # The pending payment is replaced by another one, then that is confirmed.
    chain.payments[2] = ("d", None, [], [(RECEIVE[1], 4_000)])
    source, found = wallet(chain, ZPUB, source.memory)
    assert [m[0] for m in moves(found.wallets[0])] == ["a", "b", "d"] and found.wallets[0].units == D("0.00073")
    chain.payments[2] = ("d", "2026-03-01", [], [(RECEIVE[1], 4_000)])
    source, found = wallet(chain, ZPUB, source.memory)
    assert moves(found.wallets[0])[2] == ("d", "2026-03-01", D("0.00004"), False)

    # Somebody pays to the emptied address: seen when everything is asked again.
    chain.payments.append(("e", "2026-04-01", [], [(RECEIVE[0], 1_000)]))
    source, found = wallet(chain, ZPUB, source.memory)
    assert len(found.wallets[0].rows) == 3
    next(iter(source.memory["wallets"].values()))["full"] -= 8 * 86400
    source, found = wallet(chain, ZPUB, source.memory)
    assert moves(found.wallets[0])[-1][0] == "e" and found.wallets[0].units == D("0.00074")


def test_a_chain_that_was_rewritten():
    chain = Chain(("a", "2026-01-05", [], [(GENESIS, 1_000)]), ("b", "2026-01-06", [], [(GENESIS, 500)]))
    source, _ = wallet(chain, GENESIS)
    chain.payments = [("a", "2026-01-05", [], [(GENESIS, 1_000)]), ("x", "2026-01-06", [], [(GENESIS, 700)])]
    _, found = wallet(chain, GENESIS, source.memory)
    assert [m[0] for m in moves(found.wallets[0])] == ["a", "x"]


def test_an_xpub_whose_wallet_uses_new_addresses():
    kinds, key, code = bitcoin.extended(LEGACY)
    native = bitcoin.make("native", bitcoin.child(*bitcoin.child(key, code, 0), 19)[0])  # the last one of the gap
    chain = Chain(("a", "2026-01-05", [], [(native, 1_000)]))
    source, found = wallet(chain, LEGACY)
    assert found.wallets[0].units == D("0.00001") and found.note == ""
    assert next(iter(source.memory["wallets"].values()))["kinds"] == ["native"]
    _, found = wallet(chain, LEGACY, source.memory)
    assert not [a for a in chain.asked if a[0] in "13"]


def test_plain_addresses_and_long_lists():
    many = [(f"t{n:03}", f"2026-01-{n % 28 + 1:02}", [], [(TAPROOT, 10)]) for n in range(120)]
    chain = Chain(*many, ("s", "2026-02-01", [(TAPROOT, 500)], [(TAPROOT, 400)]))
    _, found = wallet(chain, f"{TAPROOT}\n{GENESIS}")
    one, two = found.wallets
    assert len(one.rows) == 121 and one.units == D("0.000011") == sum(r.amount for r in one.rows)
    assert one.rows[-1].amount == D("-0.000001") and "fee" in one.rows[-1].note
    assert (two.units, two.rows) == (0, []) and "has no payments" in found.note


def test_an_address_with_too_many_payments(monkeypatch):
    monkeypatch.setattr(bitcoin, "MOST", 2)
    chain = Chain(*[(f"t{n}", "2026-01-01", [], [(GENESIS, 10)]) for n in range(3)])
    _, found = wallet(chain, GENESIS)
    assert found.wallets[0].units == D("0.0000003") and not found.wallets[0].rows and "too many" in found.note


@pytest.mark.parametrize(("answer", "text"), [
    (httpx.Response(429), "Too many requests"), (httpx.Response(500), r"error \(500"),
    (httpx.Response(200, text="<html>"), "not an Esplora")])
def test_server_trouble(answer, text):
    with pytest.raises(Failed, match=text):
        wallet(Broken(answer), GENESIS)


class Broken:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def __call__(self, request):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_the_feed_takes_a_wallet(tmp_path):
    chain = Chain(("a", "2026-01-05", [], [(RECEIVE[0], 100_000)]),
                  ("b", "2026-02-05", [(RECEIVE[0], 100_000)], [(STRANGER, 30_000), (CHANGE, 69_000)]))
    feed = Feed(Store(tmp_path / "f.db"))
    number = feed.add_source("bitcoin", "Bitcoin", {})
    memory = {}
    for _ in range(2):
        source, found = wallet(chain, ZPUB, memory)
        memory = source.memory
        feed.take(number, found, date(2026, 3, 1))
    stream = feed.streams()[0]
    assert len(feed.rows(number, stream["key"])) == 2
    assert feed._wallet(stream, date(2026, 3, 1))["days"] == [("2026-01-05", D("0.001")), ("2026-02-05", D("0.00069"))]


# --- Monero ----------------------------------------------------------------------

XMR = 10**12


class Rpc:
    """monero-wallet-rpc with its login: two challenges, as the real one sends them."""

    def __init__(self, user=None, **answers):
        self.user, self.answers, self.asked = user, answers, []

    def __call__(self, request):
        assert request.url.path == "/json_rpc"
        login = request.headers.get("authorization", "")
        if self.user and f'username="{self.user}"' not in login:
            return httpx.Response(401, headers=[
                ("WWW-authenticate", f'Digest qop="auth",algorithm={a},realm="monero-rpc",nonce="abc",stale=false')
                for a in ("MD5", "MD5-sess")])
        ask = json.loads(request.content)
        self.asked.append(ask["method"])
        answer = self.answers[ask["method"]]
        if callable(answer):
            answer = answer(ask["params"])
        if "code" in answer:
            return httpx.Response(200, json={"id": "0", "error": answer})
        return httpx.Response(200, json={"id": "0", "result": answer})


def transfer(txid, day, amount, **more):
    return {"txid": txid, "timestamp": stamp(day), "amount": amount, "fee": 0, "type": "in", **more}


def xmr(rpc, **config):
    source = monero.Monero({"server": "wallet.example:18083", **config}, {})
    source.transport = httpx.MockTransport(rpc)
    return source.fetch(LONG_AGO)


def account(balance, number=0, label=""):
    return {"account_index": number, "balance": balance, "unlocked_balance": 0, "label": label,
            "base_address": f"invented{number}"}


def test_monero():
    lists = {"in": [transfer("m", "2026-01-02", XMR // 100, type="block"), transfer("a", "2026-01-03", 2 * XMR),
                    transfer("a", "2026-01-03", XMR)],
             "out": [transfer("o", "2026-01-04", XMR, fee=XMR // 1000, note="Lunch",
                              destinations=[{"address": "somebody", "amount": XMR}]),
                     transfer("self", "2026-01-05", XMR, fee=XMR // 1000,
                              destinations=[{"address": "mine1", "amount": XMR}])],
             "pending": [transfer("p", "2026-01-06", XMR // 2, fee=XMR // 1000)],
             "pool": [transfer("q", "2026-01-07", XMR // 4)]}
    booked = XMR // 100 + 3 * XMR - XMR - XMR // 1000 - XMR // 1000 - XMR // 2 - XMR // 1000
    rpc = Rpc("me", get_accounts={"subaddress_accounts": [account(booked), account(0, 1), account(XMR, 2, "Rent")]},
              get_transfers=lambda p: lists if p["account_index"] == 0 else {},
              get_address={"addresses": [{"address": "mine0"}, {"address": "mine1"}]})
    found = xmr(rpc, user="me", password="invented")
    one, two = found.wallets
    assert (one.name, two.name, two.units) == ("Monero", "Monero, Rent", 1)
    assert {r.ref: r.amount for r in one.rows} == {
        "m": D("0.01"), "a": 3, "o": D("-1.001"), "self": D("-0.001"), "p": D("-0.501"), "q": D("0.25")}
    assert one.units == sum(r.amount for r in one.rows)
    assert [r.ref for r in one.rows if r.pending] == ["p", "q"]
    assert one.rows[0].payee == "Mining" and next(r for r in one.rows if r.ref == "o").note == "Lunch"
    assert xmr(rpc, user="me", password="invented") == found
    # A wallet that counts the arriving coins already.
    rpc.answers["get_accounts"] = {"subaddress_accounts": [account(booked + XMR // 4)]}
    assert xmr(rpc, user="me").wallets[0].units == one.units


def test_monero_trouble():
    with pytest.raises(Failed, match="user name or password") as error:
        xmr(Rpc("me"), user="other", password="invented-word")
    assert "invented-word" not in str(error.value)
    with pytest.raises(Failed, match="no wallet open"):
        xmr(Rpc(get_accounts={"code": -13, "message": "No wallet file"}))
    with pytest.raises(Failed, match="not responding"):
        xmr(Broken(httpx.ConnectError("no")))
    with pytest.raises(Failed, match="not a monero-wallet-rpc"):
        xmr(Broken(httpx.Response(200, text="hello")))
    with pytest.raises(Failed):
        monero.Monero({"server": ""}, {}).check()


# --- Coinbase --------------------------------------------------------------------

EC_KEY = ec.generate_private_key(ec.SECP256R1())
PEM = EC_KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                           serialization.NoEncryption()).decode()
ED_KEY = ed25519.Ed25519PrivateKey.generate()
RAW = base64.b64encode(ED_KEY.private_bytes_raw() + ED_KEY.public_key().public_bytes_raw()).decode()


@pytest.mark.parametrize(("name", "text", "public"), [
    ("key", PEM, EC_KEY), ("key", PEM.replace("\n", ""), EC_KEY), ("key", PEM.replace("\n", "\\n"), EC_KEY),
    ("", json.dumps({"name": "key", "privateKey": PEM}), EC_KEY),
    ("", json.dumps({"id": "key", "privateKey": RAW}), ED_KEY), ("key", RAW, ED_KEY)])
def test_every_way_to_paste_a_key(name, text, public):
    got = coinbase.read_key(name, text)
    assert got[0] == "key" and got[1].public_key() == public.public_key()


@pytest.mark.parametrize("text", ["", "invented", PEM[:90], "{broken", RAW[:40],
                                  ec.generate_private_key(ec.SECP256K1()).private_bytes(
                                      serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()).decode()])
def test_bad_keys_are_not_repeated(text):
    with pytest.raises(Failed) as error:
        coinbase.Coinbase({"name": "key", "key": text}, {}).check()
    assert not text or text not in str(error.value)


def coin(key, currency, amount, kind="wallet"):
    return {"id": key, "name": f"{currency} Wallet", "type": kind, "balance": {"amount": amount, "currency": currency}}


def move(key, day, amount, status="completed"):
    return {"id": key, "status": status, "created_at": f"{day}T12:00:00Z",
            "amount": {"amount": amount, "currency": "BTC"}, "details": {"title": "Bought"}}


@pytest.mark.parametrize(("text", "public", "how"), [(PEM, EC_KEY, "ES256"), (RAW, ED_KEY, "EdDSA")])
def test_coinbase(text, public, how):
    second = "/v2/accounts?limit=100&starting_after=1"
    pages = {"/v2/accounts": [coin("1", "BTC", "0.5"), coin("2", "DOGE", "0")],
             "/v2/accounts/1/transactions": [move("t2", "2026-02-01", "-0.1"), move("t1", "2026-01-01", "0.6"),
                                             move("t3", "2026-02-02", "9", "pending")],
             "/v2/accounts/3/transactions": [move("u", "2026-01-01", "1")]}
    rights = {"can_view": True, "can_trade": True}

    def answer(request):
        path = request.url.path
        assert request.url.host == "api.coinbase.com" and request.method == "GET"
        token = request.headers["authorization"].removeprefix("Bearer ")
        claims = jwt.decode(token, public.public_key(), algorithms=[how])
        assert claims["uri"] == f"GET api.coinbase.com{path}" and jwt.get_unverified_header(token)["kid"] == "key"
        if path == "/api/v3/brokerage/key_permissions":
            return httpx.Response(200, json=rights)
        if b"starting_after" in request.url.query:
            return httpx.Response(200, json={"data": [coin("3", "ETH", "2"), coin("4", "EUR", "12.50", "fiat")]})
        more = {"pagination": {"next_uri": second}} if path == "/v2/accounts" else {}
        return httpx.Response(200, json={"data": pages[path], **more})

    source = coinbase.Coinbase({"name": "key", "key": text}, {})
    source.transport = httpx.MockTransport(answer)
    found = source.fetch(LONG_AGO)
    btc, eth = found.wallets
    assert (btc.key, btc.name, btc.units, eth.units) == ("1", "Coinbase BTC Wallet", D("0.5"), 2)
    assert [(r.ref, r.amount, r.note) for r in btc.rows] == [("t1", D("0.6"), "Bought"), ("t2", D("-0.1"), "Bought")]
    assert eth.rows == []  # its history does not explain the balance
    assert [(s.key, s.balance, s.currency) for s in found.statements] == [("4", D("12.50"), "EUR")]
    assert "view-only" in found.note
    # What is sold is reported as nothing, not left out.
    pages["/v2/accounts"][0]["balance"]["amount"] = "0"
    rights["can_trade"] = False
    found = source.fetch(LONG_AGO)
    assert [w.units for w in found.wallets] == [0, 2] and found.note == ""


@pytest.mark.parametrize(("status", "text"), [(401, "rejected"), (403, "cannot view"), (500, r"error \(500")])
def test_coinbase_trouble(status, text):
    source = coinbase.Coinbase({"name": "key", "key": PEM}, {})
    source.transport = httpx.MockTransport(lambda r: httpx.Response(status))
    with pytest.raises(Failed, match=text):
        source.fetch(LONG_AGO)


# --- prices ----------------------------------------------------------------------

TODAY = datetime.now(UTC).date()


def midnight(day):
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())


class Market:
    """Kraken knows BTC since 2000 at 100 euros a day, CoinGecko knows XMR."""

    def __init__(self):
        self.asked, self.kraken, self.gecko = [], True, True

    def __call__(self, request):
        ask = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        self.asked.append((request.url.host, ask))
        if request.url.host == "api.kraken.com":
            if not self.kraken:
                return httpx.Response(520, text="down")
            if ask["pair"] != "XBTEUR":
                return httpx.Response(200, json={"error": ["EQuery:Unknown asset pair"]})
            step = int(ask["interval"]) // 1440
            days = [TODAY - timedelta(days=n * step) for n in range(720)][::-1]
            price = {1: "100.10", 7: "70.70"}[step]
            return httpx.Response(200, json={"error": [], "result": {"last": 1, "XXBTZEUR": [
                [midnight(d), "1", "1", "1", price, "1", "1", 1] for d in days if midnight(d) > int(ask["since"])]}})
        if not self.gecko or "/monero/" not in request.url.path:
            return httpx.Response(429, text="slow down")
        days = [TODAY - timedelta(days=n) for n in range(int(ask["days"]))][::-1]
        return httpx.Response(200, json={"prices": [[midnight(d) * 1000, 300 + n] for n, d in enumerate(days)]
                                         + [[midnight(TODAY) * 1000 + 7_200_000, 333.123456789]]})


def quotes(market, currencies, since, memory=None):
    source = prices.Prices({"currencies": currencies}, memory if memory is not None else {})
    source.transport = httpx.MockTransport(market)
    market.asked.clear()
    return source.fetch(since)


def test_prices_from_both():
    market, memory, since = Market(), {}, TODAY - timedelta(days=10)
    found = quotes(market, ["BTC", "XMR", "VWCE", "EUR", "BTC"], since, memory)
    by = {(p.currency, p.day): p.price for p in found.prices}
    assert len(found.prices) == len(by) == 22 and not found.note
    assert by["BTC", since] == by["BTC", TODAY] == D("100.10")
    assert by["XMR", TODAY] == D("333.12345679") and by["XMR", TODAY - timedelta(days=1)] == 310
    assert "VWCE" not in str(market.asked)
    # Later only the last day, as it was not over.
    found = quotes(market, ["BTC", "XMR"], since, memory)
    assert {p.day for p in found.prices} == {TODAY} and len(found.prices) == 2
    # Asked to go further back: all of it.
    assert len(quotes(market, ["BTC"], since - timedelta(days=5), memory).prices) == 16


def test_prices_of_many_years():
    found = quotes(Market(), ["BTC"], TODAY - timedelta(days=1500))
    days = [p.day for p in found.prices]
    assert days == sorted(set(days)) and (days[0] - (TODAY - timedelta(days=1500))).days < 7
    weekly = [p for p in found.prices if p.price == D("70.70")]
    assert len(found.prices) - len(weekly) == 720 and 100 < len(weekly) < 120


def test_prices_go_back_to_when_a_coin_was_first_held():
    market, memory, since = Market(), {}, TODAY - timedelta(days=10)
    first = {"BTC": (TODAY - timedelta(days=30)).isoformat(), "XMR": TODAY.isoformat()}

    def fetch():
        source = prices.Prices({"currencies": ["BTC", "XMR"], "first": first}, memory)
        source.transport = httpx.MockTransport(market)
        return [p.day for p in source.fetch(since).prices if p.currency == "BTC"]

    assert min(fetch()) == TODAY - timedelta(days=30)
    assert fetch() == [TODAY]  # the old ones are there


def test_every_drawn_coin_has_its_picture():
    folder = Path(__file__).parent.parent / "web" / "icons" / "coins"
    assert {f.stem.upper() for f in folder.glob("*.svg")} == prices.DRAWN <= set(prices.COINS)
    assert prices.coin_picture("Bitcoin") == prices.coin_picture("BTC") == "/s/-/icons/coins/btc.svg"
    assert prices.coin_picture("Fernbank") is None


def test_prices_when_a_market_is_down():
    market = Market()
    market.kraken = False
    found = quotes(market, ["BTC", "XMR"], TODAY)
    assert [p.currency for p in found.prices] == ["XMR"] and "BTC" in found.note
    market.gecko = False
    memory = {}
    with pytest.raises(Failed):
        quotes(market, ["BTC", "XMR"], TODAY, memory)
    assert memory == {"coins": {}}
    assert quotes(market, [], TODAY).prices == []
