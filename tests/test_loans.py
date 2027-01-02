import json
import shutil
import subprocess
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from fuffies.loans import Schedule, change_in, clean, legal_charge, what_if
from fuffies.patterns import add_months

from .demo import INSTALMENT, loan
from .test_app import TODAY, client, path  # noqa: F401

API = "/api/v1"
HOUSE = {"name": "House", "amount": 250000, "first": "2020-02-01", "rate": 3.1, "months": 300}


def schedule(**terms):
    return Schedule(clean({**HOUSE, **terms}))


def rows(**terms):
    return schedule(**terms).table()


# OpenStax, Principles of Finance 2e, tables 8.4 and 8.5: month, interest, principal, remaining balance.
# https://openstax.org/books/principles-finance-2e/pages/8-3-loan-amortization (CC BY 4.0)
# The book carries fractions of a cent along, a bank does not: they drift apart by some cents.
CAR = [(1, 160.00, 813.50, 31186.50), (2, 155.93, 817.57, 30368.93), (3, 151.84, 821.66, 29547.27),
       (4, 147.74, 825.77, 28721.51), (5, 143.61, 829.89, 27891.61), (33, 19.23, 954.27, 2891.54),
       (34, 14.46, 959.04, 1932.50), (35, 9.66, 963.84, 968.66)]
HOME = [(1, 420.00, 399.16, 139600.84), (2, 418.80, 400.36, 139200.48), (236, 12.17, 806.99, 3250.84),
        (237, 9.75, 809.41, 2441.44), (238, 7.32, 811.84, 1629.60), (239, 4.89, 814.27, 815.33)]


@pytest.mark.parametrize(("amount", "rate", "months", "payment", "interest", "published"), [
    (32000, 6, 36, 973.50, 3046.08, CAR), (140000, 3.6, 240, 819.16, 56597.02, HOME)])
def test_published_tables(amount, rate, months, payment, interest, published):
    made = schedule(amount=amount, rate=rate, months=months)
    table = made.table()
    assert len(table) == months and {r["payment"] for r in table[:-1]} == {payment}
    for number, share, principal, debt in published:
        row = table[number - 1]
        assert row["interest"] == pytest.approx(share, abs=.011)
        assert row["principal"] == pytest.approx(principal, abs=.011)
        assert row["debt"] == pytest.approx(debt, abs=.13)
    assert made.summary(TODAY)["interest"] == pytest.approx(interest, abs=.13)


def test_every_cent_is_paid_once():
    for terms in ({}, {"rate": 0}, {"interestOnly": 24}, {"months": None, "payment": 1100},
                  {"rates": [{"from": "2030-02-01", "rate": 4.2}]},
                  {"extras": [{"day": "2021-06-17", "amount": 5000, "every": "year", "effect": "lower"}]},
                  {"extras": [{"day": "2021-06-17", "amount": 100, "every": "month", "until": "2025-01-01"}]}):
        made = schedule(**terms)
        extra = sum(e["amount"] for e in made.events)
        assert sum(r["principal"] for r in made.rows) + extra == made.amount == 25000000, terms
        assert made.rows[-1]["rest"] == 0
        usual = [r["interest"] + r["principal"] for r in made.rows if r["n"] > 24]
        assert usual[-1] <= max(usual) + 500


def test_first_period_in_days():
    """A bank counts the days from the payout to the first instalment and collects them with it."""
    first = rows(paidOut="2019-12-20")[0]
    usual = rows()[0]
    assert first["interest"] == float(round(Decimal(250000) * Decimal("3.1") / 36500 * 43, 2))
    assert first["principal"] == usual["principal"] and first["payment"] > usual["payment"]
    thirty = rows(paidOut="2019-12-20", days="360")[0]
    assert thirty["interest"] == float(round(Decimal(250000) * Decimal("3.1") / 36000 * 41, 2))
    assert rows(paidOut="2020-01-01") == rows()


def test_the_insurance_may_change():
    table = rows(insurance=30, premiums=[{"from": "2021-02-01", "amount": 25}])
    assert [table[n]["insurance"] for n in (0, 11, 12, 299)] == [30, 30, 25, 25]
    assert table[12]["payment"] == rows()[12]["payment"] + 25
    apart = rows(insurance=30, insuranceApart=True)
    assert apart[0]["insurance"] == 30 and apart[0]["payment"] == rows()[0]["payment"]


def test_interest_only_then_principal():
    table = rows(interestOnly=12)
    assert len(table) == 300 and {r["principal"] for r in table[:12]} == {0}
    assert table[0]["payment"] == 645.83 and table[12]["principal"] > 0


def test_a_new_rate_after_the_fixed_one():
    change = {"from": "2030-02-01", "rate": 4.5}
    same_end, same_payment = rows(rates=[{**change, "keep": "end"}]), rows(rates=[{**change, "keep": "payment"}])
    assert same_end[:121] == same_payment[:121] == rows()[:121]
    assert same_end[121]["interest"] == round(same_end[120]["debt"] * .045 / 12, 2)
    assert len(same_end) == 300 and same_end[121]["payment"] > same_end[120]["payment"]
    assert len(same_payment) > 300 and same_payment[121]["payment"] == same_end[120]["payment"]
    assert rows(rates=[{**change, "payment": 1500}])[121]["payment"] == 1500


def test_extra_repayments():
    usual = rows()
    shorter = schedule(extras=[{"day": "2025-06-01", "amount": 20000, "effect": "shorter"}])
    lower = schedule(extras=[{"day": "2025-06-01", "amount": 20000, "effect": "lower"}])
    assert len(shorter.rows) < 300 == len(lower.rows)
    assert shorter.table()[70]["payment"] == usual[70]["payment"] > lower.table()[70]["payment"]
    # In the middle of a month the interest until that day is still owed.
    middle = schedule(extras=[{"day": "2025-06-16", "amount": 20000}]).table()
    until = usual[64]
    assert until["date"] == "2025-06-01"
    assert middle[65]["interest"] == pytest.approx(
        (until["debt"] - 20000) * .031 / 12 + 20000 * .031 / 12 * 15 / 30, abs=.011)
    # Everything at once: only the interest until then is left.
    end = schedule(extras=[{"day": "2025-06-16", "amount": 999999}])
    assert end.rows[-1]["principal"] == 0 and end.rows[-1]["interest"] > 0 and len(end.rows) == 66


def test_the_banks_own_figure():
    usual = rows()[59]
    made = schedule(known=[{"day": usual["date"], "debt": usual["debt"] - 12.34}])
    assert made.happened() == [{"date": usual["date"], "kind": "known", "amount": round(usual["debt"] - 12.34, 2),
                                "charge": 0, "off": 12.34}]
    assert made.debt_on(date.fromisoformat(usual["date"])) == round((usual["debt"] - 12.34) * 100)
    assert len(made.rows) == 300
    assert schedule(known=[{"day": usual["date"], "debt": 0}]).summary(TODAY)["monthsLeft"] == 0


def test_french_charge():
    """Six months' interest or 3 % of the debt, whichever is less."""
    assert legal_charge(10_000_00, 100_000_00, 2_000000) == 100_00
    assert legal_charge(100_000_00, 100_000_00, 8_000000) == 3_000_00


def test_what_if():
    terms = clean(HOUSE)
    once = what_if(terms, change_in({"kind": "extra", "day": "2027-02-01", "amount": "10000"}))
    assert once["interestSaved"] == once["saved"] > 0 and once["monthsSaved"] > 0 and once["pays"] is None
    paid = what_if(terms, change_in({"kind": "extra", "day": "2027-02-01", "amount": "10000", "charge": "france"}))
    assert paid["charge"] == 155 and paid["saved"] == round(once["saved"] - 155, 2)
    assert "2027-02-01" < paid["pays"] < "2028-02-01"
    worse = what_if(terms, change_in({"kind": "rate", "from": "2030-02-01", "rate": "5"}))
    assert worse["saved"] < 0 and worse["payment"] > worse["paymentNow"]
    new = what_if(terms, change_in({"kind": "refinance", "day": "2027-01-15", "rate": "2", "months": "215",
                                    "costs": "1500", "charge": "france"}))
    assert new["from"] == "2027-02-01" and new["monthsSaved"] == 0 and new["payment"] < new["paymentNow"]
    assert new["saved"] == round(new["interestSaved"] - new["charge"] - 1500, 2) > 0 and new["pays"] > "2027-06-01"
    same = what_if(terms, change_in({"kind": "refinance", "day": "2027-02-01", "rate": "3.1", "months": "215"}))
    assert abs(same["saved"]) < 3 and same["monthsSaved"] == 0


@pytest.mark.parametrize("terms", [
    {"name": " "}, {"amount": 0}, {"amount": "NaN"}, {"first": "soon"}, {"months": None}, {"payment": 900},
    {"months": None, "payment": 600}, {"months": 1.5}, {"months": True}, {"rate": -1}, {"interestOnly": 300},
    {"paidOut": "2020-03-01"}, {"extras": [{"day": "2021-01-01"}]}, {"extras": "x"},
    {"rates": [{"from": "2021-01-01", "rate": 20, "keep": "payment"}]}])
def test_terms_that_do_not_work(terms):
    with pytest.raises(ValueError):
        clean({**HOUSE, **terms})


CASES = [
    HOUSE, {**HOUSE, "first": "2020-01-31", "paidOut": "2019-11-18", "insurance": 21.35, "fees": 1.5,
     "premiums": [{"from": "2023-01-01", "amount": 19.4}, {"from": "2021-02-28", "amount": 24.05}], "costs": 900},
    {**HOUSE, "months": None, "payment": 1041.67, "days": "360", "paidOut": "2019-12-11", "insuranceApart": True,
     "insurance": 30},
    {**HOUSE, "interestOnly": 18, "rates": [{"from": "2021-01-01", "rate": 2.875},
                                            {"from": "2030-02-01", "rate": 4.125, "keep": "payment"}]},
    {**HOUSE, "rate": 1.234567, "extras": [
        {"day": "2020-08-31", "amount": 150.55, "every": "month", "effect": "lower", "until": "2024-01-01"},
        {"day": "2022-03-17", "amount": 7500, "every": "year", "charge": "france"},
        {"day": "2023-03-17", "amount": 1000, "charge": 12.5}],
     "known": [{"day": "2024-12-31", "debt": 190000.01}, {"day": "2020-01-15", "debt": 249000}]},
    {**HOUSE, "rate": 0, "months": 77}]
CHANGES = [
    {"kind": "extra", "day": "2027-05-20", "amount": "200", "every": "month"},
    {"kind": "extra", "day": "2027-05-20", "amount": "9000.10", "effect": "lower", "charge": "france"},
    {"kind": "rate", "from": "2029-02-01", "rate": "5.05"},
    {"kind": "refinance", "day": "2025-03-09", "rate": "1.9", "months": "150", "costs": "800", "charge": "france"},
    {"kind": "refinance", "day": "2025-03-09", "rate": "1.9", "payment": "2100", "charge": "450", "insurance": "9"}]


def test_the_browser_computes_the_same():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    cases = [clean(c) for c in CASES]
    changes = [change_in(c) for c in CHANGES]
    module = (Path(__file__).parent.parent / "web" / "loan.js").read_text(encoding="utf-8")
    script = module + """
let text = ''; for await (const part of process.stdin) text += part;
const { cases, changes } = JSON.parse(text);
const tried = (work) => { try { return work(); } catch (error) { return error.message; } };
console.log(JSON.stringify(cases.map((terms) => { const s = new Schedule(terms);
  return [s.table(), s.happened(), changes.map((c) => tried(() => whatIf(terms, c)))]; })));"""
    done = subprocess.run([node, "--input-type=module", "-e", script], text=True, capture_output=True, check=True,
                          input=json.dumps({"cases": cases, "changes": changes}), timeout=60)

    def tried(terms, change):
        try:
            return what_if(terms, change)
        except ValueError as error:
            return str(error)
    for terms, (table, events, tries) in zip(cases, json.loads(done.stdout), strict=True):
        made = Schedule(terms)
        assert table == made.table() and events == made.happened()
        assert tries == [tried(terms, c) for c in changes]


def test_loans_over_http(client):  # noqa: F811
    suggested = client.get(f"{API}/loans").json()
    assert suggested["loans"] == [] and len(suggested["suggestions"]) == 1
    one = suggested["suggestions"][0]
    assert (one["category"], one["payee"], one["amount"]) == ("Mortgage", "Pinewood Bank", INSTALMENT)
    own = client.get(f"{API}/overview").json()["own"]

    number = client.post(f"{API}/loans", json=loan(TODAY))
    assert number.status_code == 201
    number = number.json()["id"]
    answer = client.get(f"{API}/loans").json()
    assert answer["suggestions"] == [] and answer["equity"] == round(answer["property"] - answer["debt"], 2)
    made = client.get(f"{API}/loans/{number}").json()
    assert made["next"]["payment"] == INSTALMENT and made["fixedUntil"] and made["property"] == 139000
    seen = made["check"]
    assert seen["found"] == seen["fits"] > 20 and not seen["different"] and not seen["missing"] and not seen["other"]
    last = seen["payments"][0]
    assert len(seen["payments"]) == seen["found"] and last["paid"] == INSTALMENT and not last["extra"]
    assert round(sum(last[k] for k in ("principal", "interest", "insurance", "fees")), 2) == INSTALMENT
    table = client.get(f"{API}/loans/{number}/schedule").json()["rows"]
    assert len(table) == 240 and table[0]["date"] == loan(TODAY)["first"]
    assert client.get(f"{API}/copy").json()["loans"] == answer

    # The total stays as it was until the user wants the property in it.
    assert client.get(f"{API}/overview").json()["own"] == own
    assert client.patch(f"{API}/settings", json={"countProperty": True}).json()["countProperty"]
    assert client.get(f"{API}/overview").json()["own"] == pytest.approx(own + answer["equity"], abs=.01)
    assert client.get(f"{API}/overview").json()["money"] == own  # a loan takes no banknotes away

    day = add_months(TODAY, 6).isoformat()
    tried = client.get(f"{API}/loans/{number}/what-if", params={"kind": "extra", "day": day, "amount": 5000})
    assert tried.json()["interestSaved"] > 0
    assert client.get(f"{API}/loans/{number}/what-if", params={"kind": "magic"}).status_code == 400
    assert client.post(f"{API}/loans", json={"name": "x"}).status_code == 400
    assert client.put(f"{API}/loans/99", json=loan(TODAY)).status_code == 404
    assert client.get(f"{API}/loans/99").status_code == 404
    assert "/loans/{id}/what-if" in client.get(f"{API}/openapi.json").json()["paths"]
    assert client.delete(f"{API}/loans/{number}").status_code == 204
    assert client.get(f"{API}/loans").json()["loans"] == []


def test_planned_against_paid(client):  # noqa: F811
    terms = loan(TODAY)
    # One euro more than the bank collects: every instalment is different, none is missing.
    number = client.post(f"{API}/loans", json={**terms, "insurance": 15.4}).json()["id"]
    seen = client.get(f"{API}/loans/{number}").json()["check"]
    assert seen["fits"] == 0 and len(seen["different"]) == seen["found"]
    assert round(seen["different"][0]["planned"] - seen["different"][0]["paid"], 2) == 1
    # The limits leave every booking out: nothing is found, and nothing is called missing.
    client.put(f"{API}/loans/{number}", json={**terms, "match": {"category": "Mortgage", "high": 10}})
    seen = client.get(f"{API}/loans/{number}").json()["check"]
    assert seen["found"] == 0 and seen["missing"] == [] and seen["since"] is None
    # Other bookings that fit no instalment are listed, not counted.
    client.put(f"{API}/loans/{number}", json={**terms, "first": (TODAY + timedelta(200)).isoformat(), "rates": []})
    seen = client.get(f"{API}/loans/{number}").json()["check"]
    assert seen["fits"] == 0 and len(seen["other"]) == seen["found"]
    assert "interest" not in seen["payments"][0]
    client.put(f"{API}/loans/{number}", json={**terms, "match": None})
    assert client.get(f"{API}/loans/{number}").json()["check"] is None
