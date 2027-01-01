"""Sources and files, from the interface to the bookings."""

import json
import os
import threading
import time
from datetime import date, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from starlette.testclient import TestClient

from fuffies.app import create_app
from fuffies.auth import SESSION
from fuffies.ledger import ZERO
from fuffies.runner import PATIENCE
from fuffies.sources import Found, Row, Statement

TODAY = date.today()
IBAN = "DE89370400440532013000"
STATES = {"sensor.checking": {"state": "95.80", "attributes": {
    "friendly_name": "Checking", "iban": IBAN, "transactions": [
        {"date": TODAY.isoformat(), "amount": "-4.20", "applicant_name": "Bakery", "purpose": "bread"}]}}}
LEDGER = """
option "operating_currency" "EUR"
2020-01-01 open Assets:Bank:Checking
2020-01-01 open Equity:Opening-Balances
2020-01-01 open Expenses:Groceries
2020-01-01 * "Opening"
  Assets:Bank:Checking  100.00 EUR
  Equity:Opening-Balances
"""


@pytest.fixture
def assistant():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            known = STATES.get(self.path.rsplit("/", 1)[1])
            right = self.headers["Authorization"] == "Bearer secret-token"
            self.send_response(200 if known and right else 404 if right else 401)
            self.end_headers()
            self.wfile.write(json.dumps(known or {}).encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture
def start(tmp_path, monkeypatch):
    (tmp_path / "main.beancount").write_text(LEDGER)
    monkeypatch.setenv("FUFFIES_INBOX", str(tmp_path / "inbox"))
    monkeypatch.setenv("FUFFIES_FOLDERS", str(tmp_path / "watched"))
    monkeypatch.setenv("FUFFIES_HOSTS", "testserver")

    def make():
        app = create_app(tmp_path / "main.beancount", database=tmp_path / "db.sqlite")
        client = TestClient(app, base_url="https://testserver", headers={"Origin": "https://testserver"})
        client.cookies.set(SESSION, app.state.data.store.open_session("Robin"))
        return client
    return make


def until(client, right):
    for _ in range(100):
        data = client.get("/api/v1/sources").json()
        if right(data):
            return data
        time.sleep(.1)
    raise AssertionError(data)


def balance(client):
    return client.get("/api/v1/accounts").json()[0]["balance"]


def test_home_assistant_from_the_form_to_the_balance(start, assistant):
    with start() as client:
        config = {"url": assistant, "token": "secret-token", "entities": "sensor.checking"}
        assert client.post("/api/v1/sources", json={"kind": "homeassistant", "config": {"url": "x"}}).status_code == 400
        number = client.post("/api/v1/sources", json={"kind": "homeassistant", "config": config}).json()["id"]

        def source(data):
            return next(s for s in data["sources"] if s["id"] == number)
        data = until(client, lambda d: source(d)["streams"])
        assert "secret-token" not in json.dumps(data)
        assert balance(client) == 100
        put = client.put(f"/api/v1/sources/{number}/account", json={"key": IBAN, "account": "Assets:Bank:Checking"})
        assert put.status_code == 204
        stream = source(client.get("/api/v1/sources").json())["streams"][0]
        assert (stream["provisional"], stream["difference"], balance(client)) == (1, 0, 95.8)
        booking = client.get("/api/v1/bookings?q=bakery").json()["bookings"][0]
        assert booking["pending"] is True
        # An empty secret keeps the old one; a wrong one is told.
        assert client.put(f"/api/v1/sources/{number}", json={"config": {**config, "token": ""}}).status_code == 204
        until(client, lambda d: source(d)["state"] == "ok" and not source(d)["busy"])
        # A stored secret never goes to another address.
        moved = {**config, "url": "http://elsewhere.example", "token": ""}
        refused = client.put(f"/api/v1/sources/{number}", json={"config": moved})
        assert refused.status_code == 400 and "Access token" in refused.json()["error"]
        client.put(f"/api/v1/sources/{number}", json={"config": {**config, "token": "wrong"}})
        until(client, lambda d: source(d)["state"] == "failed")
        assert client.get("/api/v1/sources/attention").json()["count"] == 1
        assert client.delete(f"/api/v1/sources/{number}").status_code == 204
        assert balance(client) == 100


def test_only_lasting_trouble_is_told(start, assistant, monkeypatch):
    with start() as client:
        runner = client.app.state.runner
        config = {"url": assistant, "token": "secret-token", "entities": "sensor.checking"}
        number = client.post("/api/v1/sources", json={"kind": "homeassistant", "config": config}).json()["id"]

        def run(expected):
            client.post(f"/api/v1/sources/{number}/run")
            return until(client, lambda d: any(s["id"] == number and not s["busy"] and expected in s["message"]
                                               for s in d["sources"]))
        until(client, lambda d: any(s["id"] == number and s["state"] == "ok" for s in d["sources"]))
        assert client.get("/healthz/sources").json() == {"ok": True, "troubles": 0}
        # The account goes away while the rest still answers: told, but only after some hours.
        with monkeypatch.context() as patch:
            patch.setitem(STATES, "sensor.checking", {"state": "unavailable", "attributes": {}})
            run("unavailable")
        assert runner.troubles() == []
        later = time.time() + PATIENCE + 60
        assert [(t["id"], t["text"]) for t in runner.troubles(later)] == [(number, "sensor.checking is unavailable.")]
        runner.feed.change_source(number, good=time.time() - PATIENCE - 60)
        told = client.get("/api/v1/sources/attention").json()
        assert told["count"] == 1 and told["troubles"][0]["name"] == "Home Assistant"
        open_to_all = client.get("/healthz/sources", headers={"Cookie": ""})
        assert open_to_all.status_code == 503 and open_to_all.json() == {"ok": False, "troubles": 1}
        run("")
        until(client, lambda d: not runner.troubles())
        # A source that waits for the user is told at once, one that stopped running after a while.
        runner.feed.change_source(number, state="asks", question={"text": "Approve it.", "kind": "confirm"})
        assert runner.troubles()[0]["asks"] is True
        runner.feed.change_source(number, state="ok", question=None)
        assert runner.troubles() == []
        assert runner.troubles(time.time() + 86400)[0]["text"].startswith("Updates have stopped")


def test_source_of_the_configuration_file(start, assistant, tmp_path, monkeypatch):
    (tmp_path / "token").write_text("secret-token\n")
    (tmp_path / "sources.toml").write_text(
        f'[[source]]\nkind = "homeassistant"\nname = "House"\nurl = "{assistant}"\ntoken.file = "$PLACE/token"\n'
        f'entities = ["sensor.checking = Assets:Bank:Checking"]\n')
    monkeypatch.setenv("PLACE", str(tmp_path))
    monkeypatch.setenv("FUFFIES_SOURCES", str(tmp_path / "sources.toml"))
    for _ in range(2):  # the second start finds it again
        with start() as client:
            data = until(client, lambda d: d["sources"][0]["streams"] and d["sources"][0]["ran"])
            house = [s for s in data["sources"] if s["name"] == "House"]
            assert len(house) == 1 and house[0]["fixed"] and house[0]["config"] == {}
            assert balance(client) == 95.8
            assert client.delete(f"/api/v1/sources/{house[0]['id']}").status_code == 409
    assert b"secret-token" not in (tmp_path / "db.sqlite").read_bytes()


def statement(amount, payee="Corner Shop"):
    day = (TODAY - timedelta(days=1)).strftime("%d.%m.%Y")
    return ("Buchungstag;Wertstellung;Auftraggeber/Empfänger;Verwendungszweck;Betrag;Währung\n"
            f"{day};{day};{payee};Karte;{amount};EUR\n").encode()


def test_uploaded_file(start):
    with start() as client:
        for _ in range(2):  # the same file twice is one booking
            assert client.post("/api/v1/uploads?name=june.csv", content=statement("-10,00")).status_code == 201
            for _ in range(100):
                files = client.get("/api/v1/uploads").json()["files"]
                if all(f["state"] != "waiting" for f in files):
                    break
                time.sleep(.1)
            assert [f["state"] for f in files] == ["done"] * len(files), files
        data = client.get("/api/v1/sources").json()
        source = next(s for s in data["sources"] if s["kind"] == "files")
        (stream,) = source["streams"]
        client.put(f"/api/v1/sources/{source['id']}/account",
                   json={"key": stream["key"], "account": "Assets:Bank:Checking"})
        assert balance(client) == 90


def test_watched_folder(start, tmp_path):
    folder = tmp_path / "watched"
    folder.mkdir()
    with start() as client:
        assert client.post("/api/v1/sources", json={"kind": "folder", "config": {"path": "/etc"}}).status_code == 400
        file = folder / "june.csv"
        file.write_bytes(statement("-10,00"))
        old = time.time() - 60
        os.utime(file, (old, old))
        body = {"kind": "folder", "config": {"path": str(folder)}}
        assert client.post("/api/v1/sources", json=body).status_code == 201
        until(client, lambda d: any(s["streams"] for s in d["sources"] if s["kind"] == "folder"))
        assert file.read_bytes() == statement("-10,00")


def test_a_source_with_more_to_do_goes_on_soon(start, tmp_path, monkeypatch):
    monkeypatch.setattr("fuffies.sources.folder.Folder.fetch", lambda *_: Found(soon=.5))
    (tmp_path / "inbox").mkdir()
    with start() as client:
        feed = client.app.state.data.feed
        number = feed.add_source("folder", "Inbox", {"path": str(tmp_path / "inbox")})
        client.post(f"/api/v1/sources/{number}/run")
        # It may run twice, by itself and by the request; while it runs, `due` is the usual time.
        until(client, lambda _: feed.source(number)["state"] == "ok"
              and 0 < feed.source(number)["due"] - time.time() <= 30)


def test_token_for_programs_may_not_change_sources(start):
    with start() as client:
        token = client.post("/api/v1/tokens", json={"name": "script", "writes": True}).json()["token"]
        client.cookies.clear()
        answer = client.post("/api/v1/sources", json={"kind": "folder", "config": {}}, headers={
            "Authorization": f"Bearer {token}"})
        assert answer.status_code == 403


def test_a_category_does_not_compare_everything_again(start, monkeypatch):
    with start() as client:
        data = client.app.state.data
        client.get("/api/v1/accounts")
        ran, overlay = [], data.feed.overlay
        monkeypatch.setattr(data.feed, "overlay", lambda *a: ran.append(1) or overlay(*a))
        data.store._write("INSERT INTO limits VALUES ('Expenses:Groceries', 100)")
        assert client.get("/api/v1/accounts").status_code == 200 and not ran
        number = data.feed.add_source("fints", "Bank", {})
        data.feed.take(number, Found([Statement(IBAN, "Checking", [])]))
        assert client.get("/api/v1/accounts").status_code == 200 and ran


def test_accounts_that_held_nothing_ask_nothing(start):
    with start() as client:
        feed = client.app.state.data.feed
        number = feed.add_source("fints", "Bank", {})
        row = Row(TODAY, Decimal("-4.20"), "Bakery", "")
        feed.take(number, Found([Statement("file:Joint box", "Account", [row]),
                                 Statement(IBAN, "Empty", [], balance=ZERO),
                                 Statement("file:x", "Only a balance", [], balance=Decimal(5))]))
        source = next(s for s in client.get("/api/v1/sources").json()["sources"] if s["id"] == number)
        assert [(s["name"], s["last"]) for s in source["streams"]] == [
            ("Joint box", TODAY.isoformat()), ("Only a balance", None)]


def test_a_program_may_send_a_statement(start):
    with start() as client:
        token = client.post("/api/v1/tokens", json={"name": "Fetcher", "writes": True}).json()["token"]
        other = TestClient(client.app, base_url="https://testserver", headers={"Authorization": f"Bearer {token}"})
        assert other.post("/api/v1/uploads?name=a.csv", content=statement("-7,50")).status_code in (200, 201, 202)
        until(client, lambda d: any(s["kind"] == "files" and s["streams"] for s in d["sources"]))
