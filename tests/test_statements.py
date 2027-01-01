"""Statements on demand: what Fuffies makes must be readable again, by itself and by others."""

import io
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from pypdf import PdfReader

from fuffies import statements
from fuffies.documents import read
from fuffies.statements import Extract, Line

from .test_app import TODAY, client, path  # noqa: F401  (client and path are fixtures)

API = "/api/v1"

IBAN = "DE02120300000000202051"
SHORT = Extract("Fernbank Everyday", IBAN, date(2026, 11, 1), date(2026, 11, 30), D("100.00"), D("1290.45"), [
    Line("a-1", date(2026, 11, 2), D("-9.55"), "Bean & Leaf <Café>", "Oat, flat white", "", "Eating out"),
    Line("a-2", date(2026, 11, 2), D("-50.00"), "=Corner; Market", "", "", "Groceries"),
    Line("a-3", date(2026, 11, 28), D("1250.00"), "Pinewood GmbH", "Salary 11/2026", IBAN, "Salary"),
], "Robin Example", date(2026, 12, 1))


@pytest.mark.parametrize("kind", ["xml", "ofx", "qif", "csv"])
@pytest.mark.parametrize("comma", [False, True])
def test_programs_can_read_them(kind, comma):
    content = statements.make(kind, SHORT, comma)
    (found,) = read(f"statement.{kind}", content).statements
    assert [(r.day, r.amount) for r in found.rows] == [(n.day, n.amount) for n in SHORT.lines]
    assert "Bean & Leaf" in found.rows[0].payee and "Pinewood GmbH" in found.rows[2].payee
    if kind in ("xml", "ofx"):
        assert found.balance == SHORT.closing and found.key.endswith(IBAN)


def test_people_can_read_them():
    many = [Line(str(n), date(2026, 11, 3), D("-1.00"), f"Shop {n}", "A very long note " * 20) for n in range(90)]
    whole = Extract(SHORT.title, IBAN, SHORT.since, SHORT.until, D("0.00"), D("-90.00"), many)
    pages = [p.extract_text() for p in PdfReader(io.BytesIO(statements.make("pdf", whole))).pages]
    assert len(pages) > 2 and all("Not issued by the bank" in p for p in pages)
    assert sum(p.count("Shop ") for p in pages) == 90
    text = PdfReader(io.BytesIO(statements.make("pdf", SHORT, True))).pages[0].extract_text()
    for part in ("Fernbank Everyday", "01.11.2026 to 30.11.2026", "1.290,45", "-59,55", "Bean & Leaf <Café>"):
        assert part in text
    assert "No transactions" in PdfReader(io.BytesIO(statements.make("pdf", Extract(
        "漢字", "", SHORT.since, SHORT.until, D(0), D(0))))).pages[0].extract_text()


def test_statements_over_http(client):  # noqa: F811
    account = next(a for a in client.get(f"{API}/accounts").json() if not a["invested"] and a["balance"])
    span = {"from": (TODAY - timedelta(90)).isoformat(), "to": TODAY.isoformat()}
    said = client.get(f"{API}/accounts/{account['id']}/statements", params=span).json()
    assert said["transactions"] > 0 and said["files"] == [] and said["closing"] == account["balance"]
    # Two halves fit together.
    middle = TODAY - timedelta(45)
    first = client.get(f"{API}/accounts/{account['id']}/statements",
                       params={**span, "to": (middle - timedelta(1)).isoformat()}).json()
    second = client.get(f"{API}/accounts/{account['id']}/statements",
                        params={**span, "from": middle.isoformat()}).json()
    assert first["opening"] == said["opening"] and first["closing"] == second["opening"]
    assert first["transactions"] + second["transactions"] == said["transactions"]
    for kind in said["formats"]:
        answer = client.get(f"{API}/accounts/{account['id']}/statement.{kind}", params=span)
        assert answer.status_code == 200 and "attachment" in answer.headers["content-disposition"]
        if kind != "pdf":
            (found,) = read(f"x.{kind}", answer.content).statements
            total = sum((r.amount for r in found.rows), D(0))
            assert round(D(str(said["opening"])) + total, 2) == round(D(str(said["closing"])), 2)
    for way, params in ((f"accounts/{account['id']}/statement.exe", span), ("accounts/Assets:No/statements", span),
                         ("statements/1-abc", {}), ("statements/x", {})):
        assert client.get(f"{API}/{way}", params=params).status_code == 404
    for wrong in ({}, {"from": "x", "to": "y"}, {"from": span["to"], "to": span["from"]}):
        assert client.get(f"{API}/accounts/{account['id']}/statements", params=wrong).status_code == 400
