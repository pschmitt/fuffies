"""Bills from emails: which email is opened, which payment a file belongs to, and how it is shown."""

import json
from datetime import UTC, date, datetime

import httpx
import pytest

from fuffies.bills import Payment, assign, facts, from_company
from fuffies.feed import Feed
from fuffies.pdf import Unreadable, picture_of, text_of
from fuffies.sources import Failed, Found
from fuffies.sources.bills import Bills
from fuffies.store import Store

from .test_app import client, path  # noqa: F401
from .test_documents import message, pdf

API = "/api/v1"
DAY = date(2026, 6, 10)


def pay(number, day, cents, *names):
    return Payment(number, day, cents, names)


def bill(number, text, day=DAY, sender="billing@lantern.example", name="Lantern"):
    return {"id": number, "day": day.isoformat(), "sender": sender, "sender_name": name, **facts(text, "invoice.pdf")}


@pytest.mark.parametrize(("address", "name", "payee", "expected"), [
    ("no-reply@lantern.example", "", "Lantern Technologies", True),
    ("no-reply@mail.lantern.co.uk", "", "LANTERN TECHNOLOGIES 0421", True),
    ("no-reply@paperlantern.example", "", "Lantern Ltd", True),
    ("invoice@stripe.com", "Lantern Limited", "LANTERN", True),
    ("invoice@stripe.com", "Somebody Limited", "Stripe Lantern GmbH", True),  # the payee names them
    ("invoice@stripe.com", "Somebody Limited", "LANTERN", False),
    ("lantern@gmail.com", "Lantern", "Lantern", False),  # anybody can have this address
    ("info@other.example", "Limited Services GmbH", "Lantern Services GmbH", False),
    ("anna@wagner.example", "Robin Wagner", "Anna Maria Miller", False)])
def test_who_sent_it(address, name, payee, expected):
    assert from_company(address, name, payee) is expected


def test_amounts():
    assert facts("Total 1.234,56 € and 12.00, not 3.14159 or 19.00%")["amounts"] == [1200, 123456]
    assert facts("Invoice\nTotal: $1,234.50\nper GB $.00023")["foreign"] == ["USD", [123450]]
    assert facts("Invoice Total: $12.00 (11,20 €)")["foreign"] is None
    assert facts("A letter about $12.00")["foreign"] is None


def test_a_bill_finds_its_payment():
    paid = [pay("may", date(2026, 5, 12), 1290, "Lantern"), pay("june", date(2026, 6, 12), 1290, "Lantern"),
            pay("other", date(2026, 6, 10), 1290, "Corner Market"), pay("late", date(2026, 9, 1), 1290, "Lantern")]
    assert assign([bill("a", "Total 12,90 €")], paid).keys() == {"june"}
    assert assign([bill("a", "Total 13,90 €")], paid) == {}
    assert assign([bill("a", "Total 12,90 €")], paid, {("a", "june")}) == {}
    # In another currency only the rate and the day can tell, and the same figure means nothing.
    paid = [pay("june", date(2026, 6, 11), 1120, "Lantern"), pay("july", date(2026, 7, 11), 1290, "Lantern")]
    assert assign([bill("a", "Invoice\nTotal $12.90")], paid).keys() == {"june"}
    assert assign([bill("a", "Invoice\nTotal $99.90")], paid) == {}


def test_pdf_in_its_own_process():
    text, pages = text_of(pdf(["Total 12,90"]))
    assert "12,90" in text and pages == 1
    picture = picture_of(pdf(["Total"]), 1)
    assert picture[:4] == b"RIFF" and picture[8:12] == b"WEBP" and picture_of(pdf(["Total"]), 2) is None
    with pytest.raises(Unreadable):
        text_of(b"%PDF-1.7 nonsense")


class Archive:
    def __init__(self, mails):
        self.mails, self.opened = mails, []

    def __call__(self, request):
        if request.method == "GET":
            number = request.url.path.rpartition("/")[2]
            self.opened.append(number)
            return httpx.Response(200, content=self.mails[number][2])
        asked = json.loads(request.content)
        assert asked["filter"]["has_attachment"]
        items = [{"id": n, "account_id": 7, "from": sender, "from_name": "", "size": len(raw),
                  "account_email": "me@home.example",
                  "date": datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1000}
                 for n, (sender, day, raw) in self.mails.items()]
        start = (asked["page"] - 1) * asked["page_size"]
        return httpx.Response(200, json={"items": items[start:start + asked["page_size"]]})


def look(archive, memory, payments, monkeypatch):
    monkeypatch.setattr(Bills, "transport", httpx.MockTransport(archive))
    memory = json.loads(json.dumps(memory))
    config = {"url": "https://mail.example.com", "token": "t", "payments": payments}
    return Bills(config, memory).fetch(date(2026, 1, 1)), memory


def test_only_mails_of_paid_companies_are_opened(monkeypatch):
    def mail(text, name="bill.pdf"):
        return message(name, pdf([text]))
    archive = Archive({
        "fits": ("billing@lantern.example", DAY, mail("Total 12,90 €", "../in\x07voice.pdf")),
        "friend": ("lantern@gmail.com", DAY, mail("Total 12,90 €")),
        "own": ("lantern@home.example", DAY, mail("Total 12,90 €")),
        "stranger": ("billing@elsewhere.example", DAY, mail("Total 12,90 €")),
        "long-ago": ("billing@lantern.example", date(2026, 1, 2), mail("Total 12,90 €")),
        "terms": ("billing@lantern.example", DAY, mail("Terms and conditions"))})
    paid = [pay("june", date(2026, 6, 12), 1290, "Lantern")]
    found, memory = look(archive, {}, paid, monkeypatch)
    assert sorted(archive.opened) == ["fits", "terms"] and [b.name for b in found.bills] == ["invoice.pdf"]
    assert found.bills[0].content.startswith(b"%PDF") and found.soon is None

    # Once is enough, until there is one more payment it may be for.
    archive.opened.clear()
    _, memory = look(archive, memory, paid, monkeypatch)
    assert archive.opened == []
    look(archive, memory, [*paid, pay("july", date(2026, 7, 12), 500, "Lantern")], monkeypatch)
    assert sorted(archive.opened) == ["fits", "terms"]

    assert look(archive, {}, [], monkeypatch)[0] == Found(soon=1)
    with pytest.raises(Failed):
        Bills({"url": "nonsense", "token": "t"}, {}).check()


def test_many_mails_take_several_runs(monkeypatch):
    monkeypatch.setattr("fuffies.sources.bills.MAILS", 2)
    archive = Archive({str(n): ("billing@lantern.example", DAY, message(f"{n}.pdf", pdf([f"{n} Total 12,90"])))
                       for n in range(3)})
    paid = [pay("june", date(2026, 6, 12), 1290, "Lantern")]
    found, memory = look(archive, {}, paid, monkeypatch)
    assert len(found.bills) == 2 and found.soon and "1 more" in found.note
    found, memory = look(archive, memory, paid, monkeypatch)
    assert len(found.bills) == 1 and found.soon is None and len(memory["done"]) == 3


def test_a_bill_in_the_app(client, monkeypatch):  # noqa: F811
    rent = client.get(f"{API}/bookings?q=Harbour&limit=1").json()["bookings"][0]
    day = date.fromisoformat(rent["date"])
    archive = Archive({"a": ("office@harbourhomes.example", day, message("rent.pdf", pdf(["Invoice 890,00 EUR"])))})
    state = client.app.state.data
    found, _ = look(archive, {}, state.views.payments, monkeypatch)
    state.feed.take(state.feed.add_source("bills", "Bills", {}), found)
    (one,) = client.get(f"{API}/bookings/{rent['id']}").json()["bills"]
    assert (one["name"], one["pages"], one["date"]) == ("rent.pdf", 1, rent["date"])

    address = f"{API}/bills/{one['id']}"
    file = client.get(address)
    assert file.content.startswith(b"%PDF") and "attachment" in file.headers["content-disposition"]
    assert client.get(f"{address}/pages/1").headers["content-type"] == "image/webp"
    assert client.get(f"{address}/pages/2").status_code == 404 and client.get(f"{API}/bills/x").status_code == 404

    def fits(value, booking=rent["id"]):
        return client.patch(address, json={"booking": booking, "fits": value})
    assert fits(False).json()["bills"] == [] and len(fits(True).json()["bills"]) == 1
    assert fits("no").status_code == 400 and fits(True, "x").status_code == 404
    client.headers.pop("Authorization")
    assert client.get(address).status_code == 401 and client.get(f"{address}/pages/1").status_code == 401


def test_bills_go_with_their_source(tmp_path):
    feed = Feed(Store(tmp_path / "db.sqlite"))
    number = feed.add_source("bills", "Bills", {})
    assert feed.bills() == []
    feed.drop_source(number)
