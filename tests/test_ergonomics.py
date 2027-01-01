"""What people type: words to search for and amounts."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_app import client, path  # noqa: F401

API = "/api/v1"
WEB = Path(__file__).parent.parent / "web"
TYPED = {
    "1.234": 1234, "1,234": 1234, "1.000": 1000, "1.234,56": 1234.56, "1,234.56": 1234.56, "1.234.567": 1234567,
    "1 234,5": 1234.5, "1'234.50": 1234.5, "12,5": 12.5, "12.50": 12.5, ".5": 0.5, "300": 300, "300 €": 300, "7,": 7,
    "0.123": None, "1.2345": None, "12.345.6": None, "abc": None, "1a": None, "-5": None, ".": None, "1.23.45": None,
    "1.234,567": None,
}


def test_amounts_as_people_write_them():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    script = f"""globalThis.document = {{body: {{dataset: {{}}}}}}; globalThis.location = {{pathname: '/'}};
      const {{amountOf, rateOf}} = await import({json.dumps((WEB / 'lib.js').as_uri())});
      console.log(JSON.stringify([{json.dumps(list(TYPED))}.map(amountOf),
        ['1.375', '1,375', '3 %', 'x', ''].map(rateOf)]));"""
    done = subprocess.run([node, "--input-type=module", "-e", script], text=True, capture_output=True, check=True)
    amounts, rates = json.loads(done.stdout)
    assert dict(zip(TYPED, amounts, strict=True)) == TYPED
    assert rates == [1.375, 1.375, 3, None, None]


def test_search_knows_days_months_and_categories(client):  # noqa: F811
    find = lambda q: client.get(f"{API}/bookings", params={"q": q, "limit": 500}).json()["bookings"]  # noqa: E731
    one = client.get(f"{API}/bookings?category=Housing").json()["bookings"][0]
    year, month, day = one["date"].split("-")
    for words in (one["date"], f"{int(day)}.{int(month)}.{year}", f"{day}.{month}.", f"housing {year}-{month}"):
        assert one["id"] in [b["id"] for b in find(words)], words
    names = ("january february march april may june july august september october november december").split()
    found = find(f"{names[int(month) - 1]} {year}")
    assert found and all(b["date"].startswith(f"{year}-{month}") for b in found)
    assert {b["payee"] for b in find("groceries")} >= {"Corner Market"}
    assert find("890,00") and find("890.00")


def test_a_forgotten_rule_comes_back(client):  # noqa: F811
    rule = {"kind": "expense", "payee": "corner market", "category": "Housing"}
    rules = lambda: [{k: r[k] for k in rule} for r in client.get(f"{API}/settings").json()["rules"]]  # noqa: E731
    assert client.put(f"{API}/rules", json=rule).status_code == 204 and rules() == [rule]
    assert client.request("DELETE", f"{API}/rules", json=rule).status_code == 204 and rules() == []
    for wrong in ({"category": "Nonsense"}, {"kind": ["expense"]}, {"payee": " "}, {"payee": 3}):
        assert client.put(f"{API}/rules", json={**rule, **wrong}).status_code == 400


def test_a_rule_says_what_it_does_and_can_change(client):  # noqa: F811
    booking = next(b for b in client.get(f"{API}/bookings?kind=expense&limit=500").json()["bookings"]
                   if client.get(f"{API}/bookings/{b['id']}").json()["samePayee"] > 2)
    answer = client.patch(f"{API}/bookings/{booking['id']}", json={"category": "Fees", "always": True})
    assert answer.status_code < 300, answer.text
    (rule,) = client.get(f"{API}/settings").json()["rules"]
    assert rule["name"] == booking["payee"] and rule["count"] > 2 and rule["categoryName"]
    changed = {"kind": rule["kind"], "payee": rule["payee"], "category": "Groceries"}
    assert client.put(f"{API}/rules", json=changed).status_code == 204
    assert client.get(f"{API}/bookings/{booking['id']}").json()["category"] == "Groceries"
    assert client.get(f"{API}/settings").json()["rules"][0]["count"] == rule["count"]
