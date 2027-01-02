"""Plan, transfers, files and tokens."""

from datetime import date, timedelta

import pytest

from fuffies.inbox import Inbox
from fuffies.patterns import cadence, payee_key, recurring
from fuffies.pay import clean_iban

from .demo import INSTALMENT
from .test_app import client, path  # noqa: F401

API = "/api/v1"
IBAN = "DE89 3704 0044 0532 0130 00"  # the usual example, nobody's account


def test_plan_finds_fixed_costs(client):  # noqa: F811
    plan = client.get(f"{API}/plan").json()
    found = {r["payee"]: r for r in plan["fixed"]["items"]}
    assert found["Harbour Homes"]["amount"] == 890 and found["Harbour Homes"]["every"] == "month"
    assert found["Example Works"]["kind"] == "income"
    assert "Corner Market" not in found and "City Transit" not in found
    assert plan["fixed"]["perMonth"] == pytest.approx(890 + 400 + 19.9 + INSTALMENT)


def test_a_regular_payment_shows_what_it_cost(client):  # noqa: F811
    def one(name):
        found = client.get(f"{API}/bookings", params={"q": name, "limit": 1}).json()["bookings"][0]
        return found, client.get(f"{API}/bookings/{found['id']}").json()["history"]
    rent, past = one("Harbour Homes")
    assert past["every"] == "month" and past["count"] == len(past["payments"]) > 12
    assert past["payments"][-1] == {"id": rent["id"], "date": rent["date"], "amount": 890}
    assert past["total"] == pytest.approx(890 * past["count"]) and past["since"] == past["payments"][0]["date"]
    assert past["lastYear"] in (890 * 12, 890 * 13)
    assert one("Example Works")[1]["payments"][-1]["amount"] > 0
    assert one("Corner Market")[1] is None


def test_limits_and_goals(client):  # noqa: F811
    assert client.put(f"{API}/limits/Groceries", json={"limit": 250}).status_code == 204
    assert client.put(f"{API}/limits/Nonsense", json={"limit": 250}).status_code == 404
    assert client.put(f"{API}/limits/Groceries", json={"limit": -1}).status_code == 400
    limits = {b["id"]: b["limit"] for b in client.get(f"{API}/plan").json()["budgets"]}
    assert limits["Groceries"] == 250
    due = (date.today() + timedelta(days=300)).isoformat()
    made = client.post(f"{API}/goals", json={"name": "Bicycle", "target": 10**6, "due": due})
    assert made.status_code == 201
    goal = client.get(f"{API}/plan").json()["goals"][0]
    assert goal["saved"] > 0 and goal["perMonth"] > 0
    assert client.put(f"{API}/goals/99", json={"name": "x", "target": 1}).status_code == 404
    assert client.post(f"{API}/goals", json={"name": "x", "target": 1, "due": "soon"}).status_code == 400
    assert client.delete(f"{API}/goals/{goal['id']}").status_code == 204
    assert client.get(f"{API}/plan").json()["goals"] == []


def test_transfer(client):  # noqa: F811
    order = {"name": "Robin Example", "iban": IBAN, "amount": 12.5, "text": "Pizza", "remember": True}
    answer = client.post(f"{API}/transfers", json=order).json()
    assert answer["iban"] == clean_iban(IBAN) and len(answer["code"]) == len(answer["code"][0])
    assert client.get(f"{API}/recipients").json() == [
        {"iban": clean_iban(IBAN), "name": "Robin Example", "contact": None, "icon": None}]
    assert client.delete(f"{API}/recipients/{clean_iban(IBAN)}").status_code == 204
    for wrong in ({"iban": IBAN[:-1] + "1"}, {"amount": 0}, {"amount": True}, {"name": " "}, {"text": "x" * 141}):
        assert client.post(f"{API}/transfers", json={**order, **wrong}).status_code == 400


def test_table_is_safe_for_spreadsheets(client):  # noqa: F811
    rows = client.get(f"{API}/bookings.csv?category=Housing").text.splitlines()
    assert rows[0].startswith("date,amount") and len(rows) > 20 and all("Harbour Homes" in r for r in rows[1:])


def test_a_token_is_for_people_to_make(client):  # noqa: F811
    assert client.get(f"{API}/tokens").status_code == 403
    store = client.app.state.data.store
    reads = {"Authorization": f"Bearer {store.add_token('reads', False)}"}
    writes = {"Authorization": f"Bearer {store.add_token('writes', True)}"}
    assert client.get(f"{API}/overview", headers=reads).status_code == 200
    assert client.patch(f"{API}/settings", json={}, headers=reads).status_code == 403
    assert client.patch(f"{API}/settings", json={}, headers=writes).status_code == 200
    store.drop_token(1)
    assert client.get(f"{API}/overview", headers=reads).status_code == 401


def test_inbox(tmp_path):
    inbox = Inbox(tmp_path / "in")
    name = inbox.add("../../evil/June 2026.csv", b"a;b")
    assert [f.name for f in inbox.waiting()] == [name] and name.endswith("June 2026.csv")
    for wrong, content in (("x.exe", b"a"), ("x.csv", b""), ("x.pdf", b"no")):
        with pytest.raises(ValueError):
            inbox.add(wrong, content)
    inbox.finish(inbox.waiting()[0], "done", "3 bookings")
    assert inbox.waiting() == [] and inbox.list()[0]["message"] == "3 bookings"


def test_rhythm():
    class B:
        def __init__(self, day, amount=-10, payee="Gym"):
            self.day, self.amount, self.payee, self.order = day, amount, payee, 0
            self.kind, self.shared = "expense", False
    months = [B(date(2026, m, 3)) for m in range(1, 7)]
    assert cadence(months) == "month" and cadence(months[:2]) is None
    assert recurring(months, date(2026, 6, 20))[0]["next"] == date(2026, 7, 3)
    assert recurring(months, date(2026, 9, 1)) == []
    dearer = [*months, B(date(2026, 7, 3), -12)]
    assert recurring(dearer, date(2026, 7, 20))[0]["before"] == 10
    assert payee_key("12345") == ""


def test_reading_token_makes_a_code_but_remembers_nobody(client):  # noqa: F811
    client.headers["Authorization"] = "Bearer " + client.app.state.data.store.add_token("reader", False)
    order = {"name": "Kim", "iban": "DE89370400440532013000", "amount": 5, "text": ""}
    assert client.post("/api/v1/transfers", json=order).status_code == 200
    assert client.post("/api/v1/transfers", json=order | {"remember": True}).status_code == 403
    assert client.get("/api/v1/me").json()["writes"] is False


def test_copy_for_a_device_without_a_connection(client):  # noqa: F811
    copy = client.get(f"{API}/copy").json()
    month = copy["month"]
    assert copy["overviews"][month] == client.get(f"{API}/overview").json()
    listed = client.get(f"{API}/bookings?limit=500").json()
    assert len(copy["bookings"]) == listed["total"]
    assert [b["id"] for b in copy["bookings"][:500]] == [b["id"] for b in listed["bookings"]]
    assert copy["wealth"][-1] == client.get(f"{API}/wealth").json()[-1]
    # Regular payments keep their chart.
    assert len(copy["regular"]) > 3
    for series in copy["regular"]:
        history = client.get(f"{API}/bookings/{series['ids'][-1]}").json()["history"]
        assert history["every"] == series["every"]
        assert [p["id"] for p in history["payments"]] == series["ids"]


def test_what_you_hold_has_a_name(client):  # noqa: F811
    held = {h["currency"]: h for a in client.get("/api/v1/accounts").json() for h in a["holdings"]}
    assert held["BTC"]["name"] == "Bitcoin"  # known without the ledger
    assert held["DE0000000001"]["name"] == "Harbour Works"  # from the ledger


def test_the_bank_of_the_shared_account_is_shown(client):  # noqa: F811
    plan = client.get("/api/v1/plan").json()["fixed"]["items"]
    (fixed,) = [r for r in plan if r["kind"] == "shared"]
    assert fixed["route"]["from"] is None and fixed["route"]["to"]["name"] == "shared account"
    assert all(r["route"] is None for r in plan if r["kind"] != "shared")
    paid = client.get("/api/v1/bookings?kind=shared").json()["bookings"]
    assert paid and all(b["route"]["to"]["name"] == "shared account" for b in paid)
