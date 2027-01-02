import json
import time
from dataclasses import replace
from datetime import date
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from starlette.testclient import TestClient

from fuffies import auth as auth_module
from fuffies.app import create_app
from fuffies.auth import Auth
from fuffies.ledger import Ledger, humanise
from fuffies.patterns import payee_key
from fuffies.store import Store
from fuffies.views import Views, shift

from .demo import ledger as demo

TODAY = date.today()
HOST = "fuffies.example"
ISSUER = "https://id.example/oauth2/openid/fuffies"


@pytest.fixture
def path(tmp_path):
    file = tmp_path / "main.beancount"
    file.write_text(demo(TODAY), encoding="utf-8")
    return file


@pytest.fixture
def client(path, tmp_path):
    store = Store(tmp_path / "db.sqlite")
    auth = Auth(store, issuer=ISSUER, client_id="fuffies", client_secret="s", hosts=[HOST], tokens=["t" * 40])
    app = create_app(path, auth=auth, database=tmp_path / "db.sqlite")
    app.state.auth.store = app.state.data.store
    with TestClient(app, base_url=f"https://{HOST}", follow_redirects=False) as client:
        client.headers["Authorization"] = "Bearer " + "t" * 40
        yield client


def test_names():
    assert humanise("FlowersAndGifts") == "Flowers and gifts"
    assert humanise("DKB:Visa") == "DKB visa"
    assert payee_key("VISA Corner Market 0421 Berlin") == payee_key("corner market 77 berlin")
    assert shift("2026-01", -1) == "2025-12" and shift("2026-12", 1) == "2027-01"


def test_every_euro_is_accounted_for(path):
    ledger = Ledger(path)
    views = Views(ledger)
    assert not ledger.errors and len(ledger.by_id) == len(ledger.bookings)
    # own cash at the end = opening + in - out - invested + what came from unknown places
    months = views.months(40)
    start = sum(float(b.amount) for b in ledger.bookings if b.kind in ("opening", "unmatched") and not b.shared)
    flow = sum(m["income"] - m["spent"] - m["invested"] for m in months)
    # fees of a purchase are spending and part of the money that left
    fees = sum(float(s.amount) for b in ledger.bookings if b.kind == "invest" for s in b.splits)
    cash = sum(a["balance"] for a in views.accounts() if not a["shared"] and not a["invested"])
    assert cash == pytest.approx(start + flow + fees, abs=0.05)


def test_overview_and_cache(client):
    first = client.get("/api/v1/overview")
    assert first.status_code == 200 and first.json()["summary"]["month"] == TODAY.strftime("%Y-%m")
    again = client.get("/api/v1/overview", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and not again.content


def test_category_for_one_and_for_all(client):
    found = client.get("/api/v1/bookings?q=QX-4471").json()
    assert found["total"] > 10 and found["bookings"][0]["category"] == "Uncategorized"
    one = found["bookings"][0]["id"]
    assert client.patch(f"/api/v1/bookings/{one}", json={"category": "Transport"}).json()["changed"] == "you"
    assert client.get("/api/v1/bookings?q=QX-4471&open=1").json()["total"] == found["total"] - 1
    always = {"category": "Fees", "always": True}
    assert client.patch(f"/api/v1/bookings/{one}", json=always).json()["changed"] == "rule"
    assert client.get("/api/v1/bookings?q=QX-4471&open=1").json()["total"] == 0
    client.patch(f"/api/v1/bookings/{one}", json={"category": None, "always": True})
    assert client.get("/api/v1/bookings?q=QX-4471&open=1").json()["total"] == found["total"]


def test_choice_survives_a_rebuilt_ledger(client, path):
    booking = client.get("/api/v1/bookings?q=QX-4471").json()["bookings"][0]["id"]
    client.patch(f"/api/v1/bookings/{booking}", json={"category": "Transport"})
    path.write_text(path.read_text() + f'\n{TODAY} * "New" "One"\n  id: "new-1"\n'
                    "  Assets:Fernbank:Checking  -5.00 EUR\n  Expenses:Fees  5.00 EUR\n")
    client.portal.call(client.app.state.data.refresh)
    assert client.get("/api/v1/bookings/new-1").status_code == 200
    assert client.get(f"/api/v1/bookings/{booking}").json()["category"] == "Transport"


def test_refuses_nonsense(client):
    booking = client.get("/api/v1/bookings?q=QX-4471").json()["bookings"][0]["id"]
    moved = client.get("/api/v1/bookings?kind=transfer").json()["bookings"][0]
    transfer = moved["id"]
    assert [moved["amounts"][a] for a in moved["accounts"]] == [-moved["amount"], moved["amount"]]
    assert client.patch(f"/api/v1/bookings/{booking}", json={"category": "Salary"}).status_code == 400
    assert client.patch(f"/api/v1/bookings/{transfer}", json={"category": "Fees"}).status_code == 409
    assert client.get("/api/v1/overview?month=2026-13").status_code == 400
    assert client.patch("/api/v1/settings", json={"allowance": -1}).status_code == 400
    assert client.get("/s/x/../../etc/passwd").status_code in (200, 404)


def test_nothing_without_sign_in(client):
    del client.headers["Authorization"]
    for path in ("overview", "bookings", "accounts", "settings", "openapi.json", "me"):
        assert client.get(f"/api/v1/{path}").status_code == 401
    assert client.get("/api/v1/overview", headers={"Authorization": "Bearer nope"}).status_code == 401
    page = client.get("/")
    assert page.status_code == 200 and "default-src 'none'" in page.headers["content-security-policy"]


class Provider:
    """A small OpenID provider; `claims` overrides what its ID token says."""

    def __init__(self):
        self.key, self.claims, self.nonce, self.sign_with = ec.generate_private_key(ec.SECP256R1()), {}, None, None

    def __call__(self, request):
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={
                "issuer": ISSUER, "authorization_endpoint": "https://id.example/authorise",
                "token_endpoint": "https://id.example/token", "jwks_uri": "https://id.example/jwks"})
        if request.url.path == "/jwks":
            key = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(self.key.public_key()))
            return httpx.Response(200, json={"keys": [{**key, "kid": "k", "alg": "ES256", "use": "sig"}]})
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": "fuffies", "sub": "1", "name": "Robin", "iat": now, "exp": now + 60,
                  "nonce": self.nonce, **self.claims}
        token = jwt.encode(claims, self.sign_with or self.key, algorithm="ES256", headers={"kid": "k"})
        return httpx.Response(200, json={"id_token": token, "access_token": "a"})


@pytest.fixture
def provider(monkeypatch):
    provider, real = Provider(), httpx.AsyncClient
    monkeypatch.setattr(auth_module.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(provider), **kw))
    return provider


def sign_in(client, provider, **query):
    del client.headers["Authorization"]
    start = client.get("/auth/login")
    asked = {k: v[0] for k, v in parse_qs(urlsplit(start.headers["location"]).query).items()}
    assert asked["code_challenge_method"] == "S256" and asked["redirect_uri"] == f"https://{HOST}/auth/callback"
    provider.nonce = asked["nonce"]
    return client.get("/auth/callback", params={"state": asked["state"], "code": "c", **query})


def test_sign_in_and_out(client, provider):
    assert sign_in(client, provider).headers["location"] == "/"
    assert client.get("/api/v1/me").json()["name"] == "Robin"
    crossed = client.patch("/api/v1/settings", json={"allowance": 5}, headers={"Sec-Fetch-Site": "cross-site"})
    assert crossed.status_code == 403
    assert client.post("/api/v1/logout").status_code == 204
    assert client.get("/api/v1/me").status_code == 401


@pytest.mark.parametrize("claims", [
    {"aud": "other"}, {"iss": "https://evil.example"}, {"exp": 1}, {"nonce": "other"}])
def test_refuses_a_wrong_id_token(client, provider, claims):
    provider.claims = claims
    assert sign_in(client, provider).headers["location"] == "/?signin=failed"
    assert client.get("/api/v1/me").status_code == 401


def test_refuses_a_foreign_signature_state_and_host(client, provider):
    provider.sign_with = ec.generate_private_key(ec.SECP256R1())
    assert sign_in(client, provider).headers["location"] == "/?signin=failed"
    client.headers["Authorization"] = "x"
    provider.sign_with = None
    assert sign_in(client, provider, state="forged").headers["location"] == "/?signin=failed"
    assert client.get("/auth/login", headers={"Host": "evil.example"}).status_code == 400


def test_the_figures_of_a_month_open_their_bookings(client):
    for month in [m["month"] for m in client.get("/api/v1/months?count=6").json()]:
        found = client.get(f"/api/v1/summary?month={month}").json()
        for scope, kind, figure in (("own", "earned", found["income"]), ("own", "spent", -found["spent"]),
                                    ("own", "invest", -found["invested"]),
                                    ("own", "shared", -found["shared"]["youPaidIn"]),
                                    ("shared", "spent", -found["shared"]["spent"]),
                                    ("shared", "earned", found["shared"]["othersPaidIn"])):
            listed = client.get(f"/api/v1/bookings?month={month}&scope={scope}&kind={kind}").json()
            assert listed["sum"] == figure, (month, scope, kind)


def test_transfers_say_from_where_to_where(client):
    found = client.get("/api/v1/bookings", params={"kind": "transfer"}).json()["bookings"]
    both = [b["route"] for b in found if b["route"]["from"] and b["route"]["to"]]
    assert both and all(r["from"]["name"] != r["to"]["name"] for r in both)
    spent = client.get("/api/v1/bookings", params={"kind": "expense"}).json()["bookings"]
    assert spent and all("route" not in b for b in spent)


def test_the_chart_of_a_search_is_what_its_list_adds_up_to(client):
    for more in ({}, {"scope": "shared"}, {"scope": "own"}, {"kind": "spent"}, {"q": "card"}):
        for category in ("Groceries", "Housing", "Salary"):
            filters = {"category": category, **more}
            for m in client.get("/api/v1/bookings/months", params={**filters, "count": 3}).json():
                listed = client.get("/api/v1/bookings", params={**filters, "month": m["month"]}).json()["sum"]
                assert round(m["own"] + m["shared"], 2) == listed
    both = client.get("/api/v1/bookings/months", params={"category": "Groceries"}).json()
    assert len(both) == 12 and any(m["own"] for m in both) and any(m["shared"] for m in both)


def test_a_payment_can_be_a_transfer_between_the_own_accounts(client):
    one = client.get("/api/v1/bookings?category=Salary").json()["bookings"][0]
    month, path = one["date"][:7], f"/api/v1/bookings/{one['id']}"
    before = client.get(f"/api/v1/summary?month={month}").json()["income"]
    assert client.get(path).json()["movable"]
    now = client.patch(path, json={"category": "Transfer"}).json()
    assert (now["kind"], now["own"], now["changed"], now["category"]) == ("unmatched", True, "own", None)
    assert client.get(f"/api/v1/summary?month={month}").json()["income"] == round(before - one["amount"], 2)
    assert client.patch(path, json={"category": "Transfer", "always": True}).status_code == 400
    assert client.patch(path, json={"category": None}).json()["category"] == "Salary"
    assert client.get(f"/api/v1/summary?month={month}").json()["income"] == before


def test_money_back_has_a_category(client):
    assert {"id": "Reimbursements", "name": "Reimbursements"} in client.get("/api/v1/categories").json()["income"]
    one = client.get("/api/v1/bookings?category=Salary").json()["bookings"][0]["id"]
    now = client.patch(f"/api/v1/bookings/{one}", json={"category": "Reimbursements"}).json()
    assert (now["kind"], now["categoryName"]) == ("income", "Reimbursements")


def test_cash_withdrawals(client):
    views = client.app.state.data.views
    some = next(b for b in views.bookings if b.kind == "expense" and len(b.splits) == 1 and b.payee)
    taken = replace(some, id="cash-1", payee="RETRAIT DAB 0512 PINEWOOD", note="", splits=[
        replace(some.splits[0], category="Uncategorized")])
    views.ledger.bookings.append(taken)
    fresh = Views(views.ledger, views.decided, today=views.today)
    shown = fresh.as_json(fresh.by_id["cash-1"])
    assert (shown["payee"], shown["category"], shown["categoryName"], shown["cash"], shown["icon"]) == (
        "Cash withdrawal", "CashWithdrawals", "Cash withdrawals", True, None)
    loose = replace(taken, id="cash-2", kind="unmatched", splits=[], accounts=taken.accounts[:1])
    views.ledger.bookings.append(loose)
    fresh = Views(views.ledger, views.decided, today=views.today)
    assert fresh.by_id["cash-2"].kind == "expense" and fresh.by_id["cash-2"].splits[0].amount == -loose.amount


def test_filters(client):
    def ask(query):
        answer = client.get(f"/api/v1/bookings?limit=500&{query}")
        return answer.json()["bookings"] if answer.status_code == 200 else answer.status_code
    everything = ask("")
    day, amount = everything[5]["date"], abs(everything[5]["amount"])
    assert {b["date"] for b in ask(f"since={day}&until={day}")} == {day}
    same = ask(f"min={amount}&max={amount}")
    assert same and all(abs(b["amount"]) == amount for b in same)
    assert all(abs(b["amount"]) >= 500 for b in ask("min=500"))
    assert all(abs(b["amount"]) <= 20 for b in ask("max=20"))
    assert {b["payee"] for b in ask("name=harbour")} == {b["payee"] for b in ask("q=harbour")}
    assert ask("name=harbour&since=2100-01-01") == []
    assert ask("since=yesterday") == 400 and ask("min=-5") == 400 and ask("max=many") == 400
