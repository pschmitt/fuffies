"""Contacts, icons, pictures and the logo search. No test talks to a provider."""

import asyncio
import io
import json
import re
import sqlite3
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from PIL import Image
from starlette.testclient import TestClient

from fuffies import auth as auth_module
from fuffies import logos as search
from fuffies.app import create_app
from fuffies.auth import SESSION, Auth
from fuffies.brands import BRANDS, PLAIN
from fuffies.contacts import Book, logo_of, match_key
from fuffies.ledger import iban_in
from fuffies.logos import Candidate, Logos, could_be_person, famous, lookup, payees, pick, query
from fuffies.pictures import square
from fuffies.sources import Found, Row, Statement
from fuffies.store import Store, digest

from .demo import ledger as demo

IBAN = "DE89370400440532013000"
OTHER = "GB82WEST12345698765432"


def image(size=(300, 200), form="PNG", **more):
    out = io.BytesIO()
    Image.new("RGB", size, "#24406b").save(out, form, **more)
    return out.getvalue()


@pytest.fixture
def start(tmp_path, monkeypatch):
    (tmp_path / "main.beancount").write_text(demo(date.today()), encoding="utf-8")
    monkeypatch.setenv("FUFFIES_HOSTS", "testserver")
    clients = []

    def make(name="Robin", subject="id:1"):
        app = create_app(tmp_path / "main.beancount", database=tmp_path / "db.sqlite")
        client = TestClient(app, base_url="https://testserver", headers={"Origin": "https://testserver"})
        client.__enter__()
        clients.append(client)
        client.cookies.set(SESSION, app.state.data.store.open_session(name, subject))
        return client
    yield make
    for client in clients:
        client.__exit__(None, None, None)


def contact(client, name, *matches, kind="company", logo=""):
    answer = client.post("/api/v1/contacts", json={
        "name": name, "kind": kind, "logo": logo, "matches": [{"kind": k, "value": v} for k, v in matches]})
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


# --- matching --------------------------------------------------------------

def book(*contacts, **more):
    return Book([{"id": n, "name": f"c{n}", "kind": "company", "logo": "", "picture": None,
                  "matches": [{"kind": k, "value": v} for k, v in matches]} for n, matches in enumerate(contacts)],
                **more)


def test_iban_beats_name_beats_the_longest_text():
    b = book([("text", "lantern")], [("text", "Paper Lantern")], [("name", "Paper Lantern Bücher 12")],
             [("iban", IBAN)])
    assert b.find("Paper Lantern Books", IBAN)["id"] == 3
    assert b.find("VISA 1234 PAPER LANTERN BUCHER 77")["id"] == 2  # as remembered shops are compared
    assert b.find("The paper-lantern shop")["id"] == 1
    assert b.find("Red Lantern")["id"] == 0
    assert b.find("Lanterns") is None and b.find("") is None  # whole words only


def test_matches_are_checked():
    assert match_key("iban", "de89 3704 0044 0532 0130 00") == IBAN
    for kind, value in (("iban", "DE00 1"), ("name", "-"), ("text", "x"), ("regex", "abc")):
        with pytest.raises(ValueError):
            match_key(kind, value)
    assert logo_of(" https://www.Example.com/about ") == "example.com" and logo_of("none") == "none"
    for wrong in ("example", "a b.com", "example.com?x=1", "javascript:alert(1)"):
        with pytest.raises(ValueError):
            logo_of(wrong)


def test_iban_in_a_text():
    assert iban_in("Rent DE89 3704 0044 0532 0130 00 March") == IBAN
    assert iban_in("Rent DE89370400440532013000 REF1") == IBAN
    assert iban_in("DE88 3704 0044 0532 0130 00") == ""  # check digits
    assert iban_in(f"{IBAN} and {OTHER}") == "" == iban_in("")


# --- in the app ------------------------------------------------------------

def test_a_contact_renames_everywhere_but_not_the_bank(start):
    client = start()
    before = client.get("/api/v1/bookings?q=lantern").json()
    assert before["bookings"][0]["contact"] is None and before["bookings"][0]["icon"] is None
    number = contact(client, "Reading Room", ("text", "paper lantern"))
    found = client.get("/api/v1/bookings?q=reading room").json()
    assert found["total"] == before["total"] == client.get("/api/v1/bookings?q=lantern").json()["total"]
    one = found["bookings"][0]
    assert (one["payee"], one["bankName"], one["contact"]) == ("Reading Room", "Paper Lantern Books", number)
    assert client.get(f"/api/v1/bookings?contact={number}").json()["total"] == before["total"]
    table = client.get("/api/v1/bookings.csv?q=lantern").text.splitlines()
    assert "Reading Room" in table[1] and table[1].endswith("Paper Lantern Books,")  # no comments
    contact(client, "Landlord", ("name", "Harbour Homes"))
    fixed = client.get("/api/v1/plan").json()["fixed"]["items"]
    assert next(r for r in fixed if r["payee"] == "Landlord")["key"] == "harbour homes"
    client.delete(f"/api/v1/contacts/{number}")
    assert client.get("/api/v1/bookings?q=lantern").json()["bookings"][0]["payee"] == "Paper Lantern Books"


def test_rules_from_before_a_contact_stay_and_one_undo_is_exact(start):
    client = start()
    rules = lambda: {r["payee"]: r["category"] for r in client.get("/api/v1/settings").json()["rules"]}  # noqa: E731
    book_shop = client.get("/api/v1/bookings?q=lantern").json()["bookings"][0]["id"]
    cinema = client.get("/api/v1/bookings?q=cinema").json()["bookings"][0]["id"]
    client.patch(f"/api/v1/bookings/{book_shop}", json={"category": "Fees", "always": True})
    number = contact(client, "Culture", ("text", "lantern"), ("text", "cinema"))
    assert rules() == {"paper lantern books": "Fees"}
    assert client.get(f"/api/v1/bookings/{cinema}").json()["category"] == "Entertainment"
    both = client.get(f"/api/v1/bookings/{cinema}").json()["samePayee"]
    assert both == client.get(f"/api/v1/bookings?contact={number}").json()["total"]
    change = client.patch(f"/api/v1/bookings/{cinema}", json={"category": "Shopping", "always": True}).json()
    assert set(rules()) == {"paper lantern books", "northlight cinema", f"contact:{number}"}
    assert client.get(f"/api/v1/bookings/{book_shop}").json()["category"] == "Shopping"
    client.patch(f"/api/v1/bookings/{cinema}", json={"category": None, "always": True, "before": change["before"]})
    assert rules() == {"paper lantern books": "Fees"}
    wrong = {"category": None, "always": True, "before": {"northlight cinema": "Nonsense"}}
    assert client.patch(f"/api/v1/bookings/{cinema}", json=wrong).status_code == 400


def test_a_match_moves_and_the_preview_says_so(start):
    client = start()
    first = contact(client, "One", ("name", "City Transit"), ("text", "cinema"))
    wanted = [{"kind": "name", "value": "CITY TRANSIT 4"}]
    said = client.post("/api/v1/contacts/preview", json={"matches": wanted}).json()
    assert said["takenFrom"] == ["One"] and said["names"] == ["City Transit"] and said["bookings"] > 10
    assert client.post("/api/v1/contacts/preview", json={"matches": wanted, "id": first}).json()["takenFrom"] == []
    contact(client, "Two", ("name", "City Transit 4"))
    listed = {c["name"]: c for c in client.get("/api/v1/contacts").json()["contacts"]}
    assert [m["value"] for m in listed["One"]["matches"]] == ["cinema"]
    assert listed["Two"]["bookings"] == said["bookings"]


def test_iban_of_a_source_stays_with_the_ledgers_booking(start, tmp_path):
    client = start()
    data = client.app.state.data
    booking = next(b for b in data.views.bookings if b.payee == "Harbour Homes")
    number = data.feed.add_source("files", "Test", {})
    rows = [Row(booking.day, booking.amount, "Harbour Homes", "Rent", iban=IBAN),
            Row(date.today(), Decimal("-7.77"), "Somebody", "New", iban=IBAN)]
    data.feed.take(number, Found([Statement("k", "K", rows)]))
    data.feed.assign(number, "k", "Assets:Fernbank:Checking")
    who = contact(client, "Landlord", ("iban", IBAN))
    assert client.get(f"/api/v1/bookings?contact={who}").json()["total"] == 2
    assert client.get(f"/api/v1/bookings/{booking.id}").json()["iban"] == IBAN
    assert {"iban": IBAN, "name": "Landlord", "contact": who, "icon": None} in client.get("/api/v1/recipients").json()


def test_accounts_get_names_and_icons(start):
    client = start()
    path = "/api/v1/accounts/Assets:Fernbank:Checking"
    account = lambda: next(a for a in client.get("/api/v1/accounts").json() if a["id"].endswith("k:Checking"))  # noqa: E731
    assert account()["title"] == "Fernbank Checking" and account()["given"] is None
    assert client.put(path, json={"name": "Everyday", "logo": "none"}).status_code == 204
    assert client.put(f"{path}/picture", content=image()).status_code == 204
    now = account()
    assert (now["title"], now["name"], now["bank"]) == ("Everyday", "Checking", "Fernbank")
    assert now["icon"].startswith("/api/v1/pictures/")
    assert client.put("/api/v1/accounts/Assets:Nope:X", json={"name": "a"}).status_code == 404


def test_only_people_change_contacts(start):
    client = start()
    number, store = contact(client, "One"), client.app.state.data.store
    client.cookies.clear()
    for writes in (True, False):
        client.headers["Authorization"] = f"Bearer {store.add_token('t', writes)}"
        assert client.get("/api/v1/contacts").status_code == 200
        for method, path in (("POST", "contacts"), ("PUT", f"contacts/{number}"), ("DELETE", f"contacts/{number}"),
                             ("PUT", f"contacts/{number}/picture"), ("PUT", "me/picture"), ("DELETE", "me/picture"),
                             ("PUT", "accounts/Assets:Fernbank:Checking")):
            assert client.request(method, f"/api/v1/{path}", content=b"{}").status_code == 403, path
    assert len(store.contacts()) == 1


def test_nonsense_is_refused(start):
    client = start()
    for body in ({}, {"name": "A", "kind": "robot"}, {"name": "A", "logo": "no domain"}, {"name": "A", "matches": "x"},
                 {"name": "A", "matches": [{"kind": "iban", "value": "DE00"}]}, {"name": "A", "matches": [{}]}):
        assert client.post("/api/v1/contacts", json=body).status_code == 400, body
    assert client.put("/api/v1/contacts/99", json={"name": "A"}).status_code == 404


# --- pictures --------------------------------------------------------------

def test_pictures_come_out_small_and_clean():
    exif = Image.Exif()
    exif[0x010E], exif[0x0112] = "a secret place", 6
    out = square(image((400, 100), "JPEG", exif=exif))
    with Image.open(io.BytesIO(out)) as made:
        assert made.format == "WEBP" and made.size == (256, 256) and not made.getexif()
    assert b"secret" not in out
    with Image.open(io.BytesIO(square(image((400, 100)), crop=False))) as made:
        assert made.getpixel((128, 5))[3] == 0  # the whole logo, with nothing around it


@pytest.mark.parametrize("content", [
    b"", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"\x89PNG\r\n\x1a\nbroken", image(form="GIF"), image()[:80]])
def test_other_files_are_no_pictures(content):
    with pytest.raises(ValueError):
        square(content)


def test_a_huge_picture_is_not_decoded(monkeypatch):
    monkeypatch.setattr("fuffies.pictures.PIXELS", 1000)
    with pytest.raises(ValueError, match="too large"):
        square(image())


def test_picture_of_a_contact(start):
    client = start()
    path = f"/api/v1/contacts/{contact(client, 'Books', ('text', 'lantern'))}/picture"
    assert client.put(path, content=b"<html>").status_code == 400
    assert client.put(path, content=image()).status_code == 204
    address = client.get("/api/v1/bookings?q=lantern").json()["bookings"][0]["icon"]
    answer = client.get(address)
    assert answer.headers["content-type"] == "image/webp" and "immutable" in answer.headers["cache-control"]
    assert client.get("/api/v1/pictures/nope").status_code == 404
    client.delete(path)
    assert client.get(address).status_code == 404  # nobody uses it any more
    client.cookies.clear()
    assert client.get(address).status_code == 401


def test_portraits_belong_to_the_person(start):
    client = start()
    client.put("/api/v1/me/picture", content=image())
    assert client.get("/api/v1/me").json()["icon"]
    store = client.app.state.data.store
    client.cookies.clear()
    client.cookies.set(SESSION, store.open_session("Robin", "id:2"))
    assert client.get("/api/v1/me").json()["icon"] is None


def test_old_sessions_go_on(tmp_path):
    file = tmp_path / "old.sqlite"
    with sqlite3.connect(file) as db:
        db.execute("CREATE TABLE sessions (token TEXT PRIMARY KEY, name TEXT NOT NULL, expires REAL NOT NULL)")
        db.execute("INSERT INTO sessions VALUES (?, 'Robin', 9e9)", (digest("old"),))
    store = Store(file)
    assert store.session("old") == ("Robin", "name:Robin")
    store.set_portrait("name:Robin", b"picture")
    store.open_session("Robin", "id:1")
    assert store.portrait("id:1") and not store.portrait("name:Robin")


def test_picture_from_the_sign_in(tmp_path, monkeypatch):
    store, real = Store(tmp_path / "db.sqlite"), httpx.AsyncClient
    answers = {"/me.png": httpx.Response(200, content=image()), "/page": httpx.Response(200, content=b"<html>")}
    monkeypatch.setattr(auth_module.httpx, "AsyncClient", lambda **kw: real(
        transport=httpx.MockTransport(lambda r: answers.get(r.url.path) or httpx.Response(404)), **kw))
    auth = Auth(store)
    for path in ("/page", "/gone"):
        asyncio.run(auth.fetch_portrait("id:1", f"https://id.example{path}"))
        assert store.portrait("id:1") is None
    asyncio.run(auth.fetch_portrait("id:1", "https://id.example/me.png"))
    assert store.portrait("id:1")
    store.set_portrait("id:1", None)  # they do not want one
    asyncio.run(auth.fetch_portrait("id:1", "https://id.example/me.png"))
    assert store.portrait("id:1") is None


# --- logos -----------------------------------------------------------------

def test_names_become_searches():
    assert query("VISA 2112 CORNER MARKET 0421 GmbH & Co. KG") == "CORNER MARKET"
    assert lookup("Klarna*www.example.com")[0] == "example.com"
    assert lookup("robin@example.com")[0] is None


@pytest.mark.parametrize("name, note, person", [
    ("Robin Example", "Pizza", True), ("Example, Robin", "", True), ("Frau Example", "", True),
    ("R. Example", "", True),
    ("robin@example.com", "", True), ("Robin Example und Kim Example", "", True), ("Fernbank", "", False),
    ("Fernbank Example AG", "", False), ("Bean & Leaf", "Card payment", False), ("Bean & Leaf", "Thanks", True),
    ("VISA 1234 Paper Lantern", "", False), ("City Gym", "SEPA-Lastschrift Mandatsref 12", False)])
def test_people_are_not_searched(name, note, person):
    assert could_be_person(name, note) is person


@pytest.mark.parametrize("name, site", [
    ("REWE SAGT DANKE 40123", "rewe.de"), ("VISA 2112 LIDL 0421", "lidl.de"), ("Deutsche Bahn AG", "bahn.de"),
    ("AMZN Mktp DE*1A2B3", "amazon.com"), ("McDonald's 123", "mcdonalds.com"), ("OTTO GmbH & Co. KG", "otto.de"),
    ("Saturn Online", "saturn.de"), ("Otto Example", None), ("Example, Douglas", None), ("Rossmann, Robin", None),
    ("Free Example Lunch", None), ("Corner Market", None), ("", None)])
def test_famous_names_need_no_search(name, site):
    assert famous(name) == site


def test_famous_names_are_wellformed():
    assert PLAIN <= set(BRANDS)
    assert all(re.fullmatch(r"[a-z0-9]+", name) and re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", site)
               for name, site in BRANDS.items())


def test_the_hit_must_be_the_company():
    hits = [Candidate("Lantern Holdings", "lh.example", .9), Candidate("Paper Lantern", "paperlantern.example", .5)]
    assert pick("Paper Lantern", hits).domain == "paperlantern.example"
    assert pick("Lantern", hits[:1]).domain == "lh.example" and pick("Lant", hits[:1]) is None
    assert pick("Paper Lantern", [Candidate("Paper Lantern", "parked.example", .1)]) is None


class Provider:
    def __init__(self, status=200):
        self.status, self.asked = status, []

    def __call__(self, request):
        self.asked.append(request)
        name = request.url.params.get("q") or request.url.path.rsplit("/", 1)[1]
        hit = {"name": name, "domain": "Found.example", "icon": "x", "qualityScore": .9}
        return httpx.Response(self.status, json=[] if "Mortar" in name else [hit])


def looking(client, provider, **keys):
    logos = Logos(client.app.state.data.store, transport=httpx.MockTransport(provider), **keys)
    client.app.state.data.logos, client.app.state.data.key = logos, None
    return logos, client.portal.call(client.app.state.data.current)


def test_logos_are_found_in_the_background(start, monkeypatch):
    monkeypatch.setattr(search, "PAUSE", 0)
    client, provider = start(), Provider()
    contact(client, "Robin", ("name", "Robin Example"), kind="person")
    contact(client, "Rent", ("name", "Harbour Homes"), logo="none")
    contact(client, "Mortar Cinema", ("text", "cinema"))
    logos, views = looking(client, provider, key="pk", secret="sk")
    assert client.get("/api/v1/bookings?q=market").json()["bookings"][0]["icon"] is None and not provider.asked
    client.portal.call(logos.round, views)
    asked = {r.url.params["q"] for r in provider.asked}
    assert {"Corner Market", "Fernbank", "Mortar Cinema"} <= asked
    assert not any(word in name for name in asked for word in ("Robin", "Harbour Homes", "Rent", "Northlight"))
    assert "Harbour Works" in asked  # what you hold gets a logo too
    assert all(r.headers["authorization"] == "Bearer sk" for r in provider.asked)
    icon = client.get("/api/v1/bookings?q=market").json()["bookings"][0]["icon"]
    assert icon.startswith("https://img.logo.dev/found.example?token=pk") and "sk" not in icon
    assert client.get("/api/v1/accounts").json()[0]["icon"]
    many = len(provider.asked)
    client.portal.call(logos.round, views)  # hits and misses are remembered
    again, _ = looking(client, provider, key="pk", secret="sk")
    client.portal.call(again.round, views)
    assert len(provider.asked) == many


def test_a_failed_search_is_no_answer(start, monkeypatch):
    monkeypatch.setattr(search, "PAUSE", 0)
    client = start()
    logos, views = looking(client, Provider(429), key="pk", secret="sk")
    with pytest.raises(search.SearchError):
        client.portal.call(logos.round, views)
    assert logos.found == {} == client.app.state.data.store.logos()


def test_brandfetch_hits_stay_in_memory(start, monkeypatch):
    monkeypatch.setattr(search, "PAUSE", 0)
    client = start()
    logos, views = looking(client, Provider(), brandfetch="id")
    client.portal.call(logos.round, views)
    assert any(domain for domain, _ in logos.found.values())
    assert not any(domain for domain, _ in client.app.state.data.store.logos().values())
    assert logos.url("found.example").startswith("https://cdn.brandfetch.io/domain/found.example/")


def test_data_sources_have_logos_too(start):
    client = start()
    assert all(kind["icon"] is None for kind in client.get("/api/v1/sources").json()["kinds"])
    looking(client, Provider(), key="pk")
    client.app.state.data.feed.add_source("browser", "My payments", {"bank": "paypal", "user": "me"})
    client.app.state.data.feed.add_source("folder", "Statements", {})
    data = client.get("/api/v1/sources").json()
    kinds = {kind["kind"]: kind["icon"] for kind in data["kinds"]}
    assert "home-assistant.io" in kinds["homeassistant"] and kinds["folder"] is None
    icons = {source["name"]: source["icon"] for source in data["sources"]}
    assert "paypal.com" in icons["My payments"] and icons["Statements"] is None


def test_without_keys_nothing_is_asked(start, monkeypatch, tmp_path):
    client = start()
    logos = client.app.state.logos
    assert not logos.looks and not logos.shows and client.get("/api/v1/contacts").json()["unsure"] == []
    asyncio.run(logos.loop(None))  # ends at once
    assert "img-src 'self' data:;" in client.get("/").headers["content-security-policy"]
    (tmp_path / "key").write_text("pk\n")
    monkeypatch.setenv("FUFFIES_LOGO_DEV_KEY_FILE", str(tmp_path / "key"))
    policy = start().get("/").headers["content-security-policy"]
    assert "img-src 'self' data: https://img.logo.dev;" in policy and "brandfetch" not in policy


def test_possible_people_are_listed_not_searched(start):
    client = start()
    data = client.app.state.data
    text = data.path.read_text() + (f'\n{date.today() - timedelta(1)} * "Kim Example" "Thanks"\n  id: "kim"\n'
                                    "  Assets:Fernbank:Checking  -5.00 EUR\n  Expenses:Fees  5.00 EUR\n")
    data.path.write_text(text)
    client.portal.call(data.refresh)
    logos, views = looking(client, Provider(), key="pk", secret="sk")
    assert "Kim Example" in payees(views)[1] and "kimexample" not in logos.open(views)
    assert {"name": "Kim Example", "bookings": 1} in client.get("/api/v1/contacts").json()["unsure"]
    contact(client, "Kim Example", ("name", "Kim Example"))  # the user says it is a company
    views = client.portal.call(data.current)
    assert "kimexample" in logos.open(views)
    assert json.dumps(client.get("/api/v1/contacts").json()["unsure"]).count("Kim") == 0
