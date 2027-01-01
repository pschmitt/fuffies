from datetime import UTC, datetime
from decimal import Decimal

import httpx

from fuffies.sources.homeassistant import HomeAssistant, cash_row, event_row, row_of


def at(day, hour=12):
    return int(datetime(2026, 11, day, hour, tzinfo=UTC).timestamp())


def wallet(balance, payments):
    notes = []
    state = {"state": balance, "attributes": {
        "friendly_name": "Coins", "unit_of_measurement": "XMR", "transactions": payments}}
    return HomeAssistant.wallet(None, "sensor.coins", state, notes, notes), notes


def test_all_payments_listed():
    found, notes = wallet("1.39", [
        {"type": "in", "txid": "a", "amount": 2, "timestamp": at(3)},
        {"type": "out", "txid": "b", "amount": 0.6, "fee": 0.01, "timestamp": at(4)},
        {"type": "pool", "txid": "c", "amount": 9, "timestamp": at(5)}])
    assert [(r.day.day, r.amount, r.ref) for r in found.rows] == [(3, 2, "a"), (4, Decimal("-0.61"), "b")]
    assert (found.units, found.currency, notes) == (Decimal("1.39"), "XMR", [])


def test_a_cut_list_loses_its_oldest_day():
    found, _ = wallet("50", [
        {"type": "in", "txid": "a", "amount": 1, "timestamp": at(3)},
        {"type": "in", "txid": "b", "amount": 1, "timestamp": at(4)}])
    assert [r.ref for r in found.rows] == ["b"]


def test_a_wallet_out_of_reach_is_said_not_zero():
    found, notes = wallet("unavailable", [])
    assert found is None and notes == ["Coins is unavailable."]


def test_the_text_of_a_booking():
    entry = {"booking_date": "2026-03-01", "amount": 5, "credit_debit_indicator": "CRDT"}
    lines = row_of({**entry, "remittance_information": ["INSTANT TRANSFER\n\nJane  Doe", "rent"]})
    assert (lines.payee, lines.note) == ("", "INSTANT TRANSFER Jane Doe rent")
    assert row_of({**entry, "purpose": "a text"}).note == "a text"
    assert row_of({**entry, "applicant_name": "", "purpose": "", "posting_text": "Interest"}).payee == "Interest"
    assert row_of({**entry, "purpose": "books", "posting_text": "Transfer"}).payee == ""


def test_the_price_of_a_share():
    def price(**attributes):
        missing = []
        state = {"state": "812.40", "attributes": {
            "friendly_name": "Harbour Works", "isin": "DE0000000001", "unit_of_measurement": "EUR", **attributes}}
        return HomeAssistant.share(None, "sensor.harbour_works", state, missing), missing

    found, missing = price(price="40.62", quantity="20")
    assert (found.currency, found.price, missing) == ("DE0000000001", Decimal("40.62"), [])
    for wrong in ({"price": None}, {"price": "0"}, {"price": "nan"}, {"price": "9", "unit_of_measurement": "USD"}, {}):
        assert price(**wrong) == (None, ["Harbour Works has no price in euros."])


def test_the_timeline_of_a_broker():
    def event(kind, amount, title="Shares Inc", **more):
        return event_row({"id": "e1", "timestamp": at(3) * 1000, "title": title, "subtitle": None, "event_type": kind,
                          "amount": amount, "currency": "EUR", "isin": None, **more})
    row = event("CARD_TRANSACTION", -8.33, "Cafe")
    assert (row.day.isoformat(), row.amount, row.payee, row.ref) == ("2026-11-03", Decimal("-8.33"), "Cafe", "e1")
    assert event("BANK_TRANSACTION_INCOMING", 5, "Ida Example", subtitle="Done").note == ""
    share = {"isin": "XX0000000001", "subtitle": "Savings plan"}
    assert event("TRADING_SAVINGSPLAN_EXECUTED", -20, **share).became == "XX0000000001"
    assert event("SSP_CORPORATE_ACTION_CASH", 1, **share).became == ""
    assert event("SAVEBACK_AGGREGATE", -12, **share) is None


def test_the_euros_at_a_coin_exchange():
    def payment(kind, amount, **more):
        return cash_row({"id": "p1", "type": kind, "status": "completed", "amount": amount, "currency": "EUR",
                         "description": "", "created_at": "2026-11-03T12:00:00Z", **more})
    row = payment("buy", -50.0)
    assert (row.day.isoformat(), row.amount, row.note, row.became) == ("2026-11-03", -50, "Buy", "coins")
    row = payment("fiat_deposit", 100.0)
    assert (row.note, row.became) == ("Deposit", "own")
    assert payment("buy", -50.0, status="pending") is None


def test_a_purchase_says_which_coin(monkeypatch):
    def entry(name, amount, worth, at, kind="buy"):
        return {"id": name, "type": kind, "status": "completed", "amount": amount, "native_amount": worth,
                "native_currency": "EUR", "description": "", "created_at": f"2026-01-05T09:{at}Z"}
    unit = lambda u, state, rows: {"state": state, "attributes": {"unit_of_measurement": u, "transactions": rows}}  # noqa: E731
    states = {
        "sensor.eur": unit("EUR", "10", [entry("e1", -50.0, -50.0, "47:33"), entry("e2", -50.0, -50.0, "46:31"),
                                         entry("e3", 20.0, 20.0, "50:00", "sell"), entry("e4", -50.0, -50.0, "59:00")]),
        "sensor.btc": unit("BTC", "1", [entry("b1", 0.0012, 50.0, "46:31"),
                                        entry("b2", -0.0005, -20.0, "50:02", "sell")]),
        "sensor.eth": unit("ETH", "1", [entry("t1", 0.03, 48.7, "47:36", "staking_transfer"),
                                        entry("t2", 0.0001, 0.1, "47:33", "staking_reward")]),
    }
    client = httpx.Client
    monkeypatch.setattr("fuffies.sources.homeassistant.httpx.Client", lambda **kw: client(
        **kw, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=states[r.url.path.rsplit("/")[-1]]))))
    found = HomeAssistant({"url": "http://ha", "token": "x", "entities": "\n".join(states)}, {}).fetch(None)
    rows = {r.ref: (r.note, r.became) for r in found.statements[0].rows}
    assert rows == {"e1": ("Bought 0.03 ETH", "coins ETH 0.03"), "e2": ("Bought 0.0012 BTC", "coins BTC 0.0012"),
                    "e3": ("Sold 0.0005 BTC", "coins BTC -0.0005"), "e4": ("Buy", "coins")}
