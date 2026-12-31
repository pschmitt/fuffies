"""Statements from a bank's web site, through a browser-daemon that is made up here.

The last tests need a real one: they sign in to a small invented bank that this file serves. They run when
FUFFIES_TEST_BROWSER names a browser-daemon that runs scripts, FUFFIES_TEST_SECRET the file with its secret and
FUFFIES_TEST_HOST an address of this machine that its browsers can reach (never a loopback address), and
FUFFIES_TEST_PROXY the id of a proxy it knows. For a limited token, FUFFIES_TEST_PROFILE and FUFFIES_TEST_PORT say
which profile and which port of this machine it is for."""

import asyncio
import json
import os
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from fuffies.app import Problem, config_from
from fuffies.feed import Feed
from fuffies.runner import KINDS, Runner
from fuffies.sources import Busy, Failed, Found, NeedsYou
from fuffies.sources.browser import SCRIPT, Browser
from fuffies.sources.recipes import RECIPES, Recipe
from fuffies.store import Store

SINCE = date.today() - timedelta(days=400)
SECRETS = ("cluster-key", "hunter2", "ada@example.org")


def ago(days):
    return f"{date.today() - timedelta(days=days):%d.%m.%Y}"


def paypal(*rows):
    head = ('"Datum","Uhrzeit","Zeitzone","Name","Typ","Status","Währung","Brutto","Gebühr","Netto",'
            '"Transaktionscode","Guthaben"\n')
    return "\ufeff" + head + "".join(
        f'"{day}","10:00:00","CET","{name}","Zahlung","Abgeschlossen","{currency}","{amount}","0,00","{amount}",'
        f'"{ref}","{left}"\n' for day, name, currency, amount, ref, left in rows)


FIRST = paypal((ago(3), "Laden", "EUR", "-30,00", "T1", "70,00"),
               (ago(2), "Kiosk", "EUR", "-10,00", "T2", "60,00"))
SECOND = paypal((ago(2), "Kiosk", "EUR", "-10,00", "T2", "60,00"),
                (ago(1), "Kino", "EUR", "-15,00", "T3", "45,00"))


class Daemon:
    """What Fuffies uses of browser-daemon. `outcomes` are the answers of its runs, in this order."""

    def __init__(self, *outcomes, file=FIRST, profiles=(), proxies=("home",), uses="as asked", limited=False,
                 full=False, gone=False):
        self.limited, self.full, self.gone = limited, full, gone  # gone: closed for somebody else during the run
        self.outcomes, self.file, self.proxies, self.uses = list(outcomes), file, proxies, uses
        self.profiles, self.runs, self.calls, self.sessions = list(profiles), [], [], {}

    def __call__(self, request):
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else {}
        self.calls.append((method, path, body))
        assert request.headers["X-Browser-Cluster-Secret"] == "cluster-key"
        route = path.removeprefix("/api/peers/far").removeprefix("/api")
        if body.get("proxy") and body["proxy"] not in self.proxies:
            return httpx.Response(400, json={"error": "Unknown proxy"})
        if self.limited:
            assert not path.startswith("/api/peers/")
            own = next((p for p in self.profiles if route == f"/profiles/{p['name']}"), None)
            if method == "GET" and route.startswith("/profiles/"):
                return httpx.Response(200 if own else 404, json=own or {})
            if route == "/mesh/overview":
                return httpx.Response(403, json={})
        if self.full and (method, route) == ("POST", "/sessions"):
            return httpx.Response(503, json={"error": "Session limit reached. Try again later."})
        if route == "/mesh/overview":
            return httpx.Response(200, json={"local_node": {"name": "near", "url": "https://near.example.com"},
                                             "profiles": self.profiles})
        if route.startswith("/profiles"):
            return httpx.Response(200, json={})
        if (method, route) == ("POST", "/sessions"):
            self.sessions["s1"] = body.get("proxy") if self.uses == "as asked" else self.uses
            return httpx.Response(201, json={"id": "s1", "proxy": body.get("proxy")})
        if route == "/run":
            self.runs.append(body)
            if self.gone:
                self.sessions.clear()
            out = self.outcomes.pop(0)
            if isinstance(out, int):
                return httpx.Response(out, json={"error": "refused"})
            return httpx.Response(200 if out.get("ok") else 422, json=out)
        if (method, route) == ("DELETE", "/sessions/s1"):
            self.sessions.pop("s1", None)
            return httpx.Response(204)
        if (method, route) == ("GET", "/sessions/s1") and "s1" in self.sessions:
            return httpx.Response(200, json={"session": {"id": "s1", "proxy": self.sessions.get("s1")}, "targets": []})
        if route == "/sessions/s1/downloads" and "s1" in self.sessions:
            return httpx.Response(200, json=[{"id": "d1", "name": "x.csv", "state": "completed"}])
        if route == "/sessions/s1/downloads/d1":
            return httpx.Response(200, content=self.file.encode())
        return httpx.Response(404, json={})


DONE = {"ok": True, "result": {"file": "Download.CSV"}}


def needs(what, **more):
    return {"ok": True, "page": "TAB1", "result": {"needs": what, **more}}


@pytest.fixture
def source(monkeypatch):
    def make(daemon, memory=None, **config):
        monkeypatch.setattr(Browser, "transport", httpx.MockTransport(daemon))
        return Browser({"bank": "paypal", "user": "ada@example.org", "password": "hunter2", "profile": "", "proxy": "",
                        "url": "https://near.example.com/", "secret": "cluster-key", **config},
                       {} if memory is None else memory)
    return make


def again(memory):
    """As the app keeps it between two runs."""
    text = json.dumps(memory)
    assert not any(s in text for s in SECRETS)
    return json.loads(text)


def test_a_run(source):
    daemon, memory = Daemon(DONE), {}
    found = source(daemon, memory).fetch(SINCE)
    (one,) = found.statements
    assert one.name == "PayPal" and [r.ref for r in one.rows] == ["T1", "T2"] and one.since is None
    (run,) = daemon.runs
    assert run["screenshot_on_error"] is False and run["session_id"] == "s1"
    assert "hunter2" not in run["script"] and run["args"]["password"] == "hunter2"
    session = next(b for m, p, b in daemon.calls if (m, p) == ("POST", "/api/sessions"))
    assert session["profile"] == "fuffies-paypal" and session["record"] is False and "proxy" not in session
    assert [p for m, p, _ in daemon.calls if m == "DELETE"] == ["/api/sessions/s1/downloads/d1", "/api/sessions/s1"]
    assert date.fromisoformat(run["args"]["since"]) == date.today() - timedelta(days=364)
    # The next one asks for less, and the one after that takes its place.
    for file in (SECOND, SECOND + "\n"):
        memory = again(memory)
        daemon = Daemon(DONE, file=file)
        found = source(daemon, memory).fetch(SINCE)
        assert daemon.runs[0]["args"]["since"].endswith("-01")
        assert len(memory["read"]) == 2 and sum(len(s.rows) for s in found.statements) == 4


def test_an_old_export_is_not_taken_for_the_new_one(source):
    memory = {}
    old = paypal((ago(500), "Laden", "EUR", "-30,00", "T1", "70,00"))
    with pytest.raises(Failed, match="another period"):
        source(Daemon(DONE, file=old), memory).fetch(SINCE)
    assert not memory["read"]


def test_overlapping_exports_add_nothing_twice(source, tmp_path):
    feed, memory = Feed(Store(tmp_path / "db")), {}
    number = feed.add_source("browser", "PayPal", {})
    for file in (FIRST, SECOND, SECOND):
        feed.take(number, source(Daemon(DONE, file=file), memory).fetch(SINCE))
    (stream,) = feed.streams()
    assert sorted(r.ref for r in feed.rows(number, stream["key"])) == ["T1", "T2", "T3"]


def test_the_browser_stays_open_only_for_a_person(source):
    def closed(daemon, memory, *more):
        daemon.sessions["s1"] = None
        try:
            source(daemon, memory).fetch(SINCE, *more)
        except (Failed, NeedsYou):
            pass
        return ("DELETE", "/api/sessions/s1", {}) in daemon.calls
    memory = {}
    assert not closed(Daemon(needs("approve")), memory)
    assert closed(Daemon(DONE), memory, "")
    assert closed(Daemon({"ok": False, "error": "fuffies:page"}), {})
    # Somebody else had it open before: it is not for Fuffies to close.
    assert not closed(Daemon(DONE, profiles=[{"name": "fuffies-paypal", "is_local": True, "session_id": "s1",
                                              "node_name": "near", "node_url": "https://near.example.com"}]), {})


def test_another_account_starts_from_nothing(source):
    memory = {}
    source(Daemon(DONE), memory).fetch(SINCE)
    found = source(Daemon(DONE, file=SECOND), memory, user="bob@example.org").fetch(SINCE)
    assert [r.ref for s in found.statements for r in s.rows] == ["T2", "T3"]


def test_other_currencies_are_accounts_of_their_own(source):
    file = paypal((ago(3), "Laden", "EUR", "-30,00", "T1", "70,00"),
                  (ago(2), "Shop", "USD", "-10,00", "T2", "5,00"))
    found = source(Daemon(DONE, file=file)).fetch(SINCE)
    assert sorted((s.name, s.currency) for s in found.statements) == [("PayPal", "EUR"), ("PayPal USD", "USD")]


@pytest.mark.parametrize(("what", "kind", "answer"), [("approve", "confirm", ""), ("person", "confirm", ""),
                                                      ("code", "code", " 123456 ")])
def test_a_person_is_needed(source, what, kind, answer):
    memory = {}
    with pytest.raises(NeedsYou) as asked:
        source(Daemon(needs(what)), memory).fetch(SINCE)
    assert asked.value.kind == kind and asked.value.link == "https://near.example.com/handoff/?page=TAB1"
    memory = again(memory)
    quiet = Daemon()
    with pytest.raises(NeedsYou):  # nobody has answered: the bank hears nothing
        source(quiet, memory).fetch(SINCE)
    assert not quiet.calls
    daemon = Daemon(DONE)
    daemon.sessions["s1"] = None
    assert source(daemon, memory).fetch(SINCE, answer).statements and "waits" not in memory
    (run,) = daemon.runs
    assert run["tab"] == "TAB1" and run["args"]["resumed"] and run["args"]["code"] == answer.strip()


def test_a_code_from_the_vault(source):
    codes = iter(["111111", "222222"])
    daemon, memory = Daemon(needs("code"), DONE), {}
    source(daemon, memory, code=lambda: next(codes)).fetch(SINCE)
    assert [(r.get("tab"), r["args"]["code"]) for r in daemon.runs] == [(None, ""), ("TAB1", "111111")]
    assert "waits" not in memory
    # Refused: it is not tried again, a person looks at it.
    daemon = Daemon(needs("code"), needs("code", wrong=True))
    with pytest.raises(NeedsYou, match="not accepted"):
        source(daemon, memory, code=lambda: next(codes)).fetch(SINCE)
    assert len(daemon.runs) == 2 and next(codes, None) is None


def test_a_wrong_code_and_a_closed_tab(source):
    memory = {}
    with pytest.raises(NeedsYou):
        source(Daemon(needs("code")), memory).fetch(SINCE)
    with pytest.raises(NeedsYou):  # an empty code is none
        source(Daemon(), memory).fetch(SINCE, " ")
    with pytest.raises(NeedsYou, match="not accepted"):
        source(Daemon(needs("code", wrong=True)), memory).fetch(SINCE, "1")
    daemon = Daemon({"ok": False, "error": "tab TAB1 not found in the session"}, DONE)
    assert source(daemon, memory).fetch(SINCE, "2").statements
    assert [("tab" in r, r["args"]["resumed"], r["args"]["code"]) for r in daemon.runs] == [
        (True, True, "2"), (False, False, "")]


def test_a_refused_password_is_never_sent_again(source):
    memory = {}
    with pytest.raises(Failed, match="rejected the user name or password"):
        source(Daemon({"ok": True, "result": {"refused": True}}), memory).fetch(SINCE)
    memory, quiet = again(memory), Daemon()
    for answer in (None, ""):
        with pytest.raises(Failed, match="rejected the user name or password"):
            source(quiet, memory).fetch(SINCE, answer)
    assert not quiet.calls
    assert source(Daemon(DONE), memory, password="better").fetch(SINCE).statements and "refused" not in memory


@pytest.mark.parametrize(("out", "said"), [
    ({"ok": False, "error": "fuffies:step:date range"}, "“date range” was not found"),
    ({"ok": False, "error": "fuffies:elsewhere"}, "nothing was entered"),
    ({"ok": False, "error": "fuffies:late"}, "has not finished"),
    ({"ok": False, "error": "locator.click: ada@example.org hunter2 cluster-key"}, "has changed"),
    ({"ok": False, "error": "timed out after 1 ms", "timed_out": True}, "took too long"),
])
def test_the_site_is_not_as_expected(source, out, said):
    with pytest.raises(Failed, match=said) as error:
        source(Daemon(out)).fetch(SINCE)
    assert not any(s in str(error.value) for s in SECRETS)


def test_a_file_that_is_no_statement(source):
    memory = {}
    with pytest.raises(Failed, match="a file that Fuffies cannot read"):
        source(Daemon(DONE, file="<!doctype html><p>Session expired"), memory).fetch(SINCE)
    assert not memory["read"] and not memory["exports"]  # the next run asks for the same time again


# --- the proxy -------------------------------------------------------------

def test_the_proxy_is_set_everywhere(source):
    daemon = Daemon(DONE, profiles=[{"name": "bank", "node_name": "far", "node_url": "https://far.example.com",
                                     "is_local": False, "proxy": None}])
    assert source(daemon, proxy="home", profile="bank").fetch(SINCE).statements
    paths = [(m, p) for m, p, _ in daemon.calls]
    assert paths[1:5] == [("PATCH", "/api/peers/far/profiles/bank"), ("POST", "/api/peers/far/sessions"),
                          ("GET", "/api/peers/far/sessions/s1"), ("POST", "/api/peers/far/run")]
    assert all(b["proxy"] == "home" for _, _, b in daemon.calls[1:3])


@pytest.mark.parametrize("uses", [None, "other", ""])
def test_without_the_proxy_nothing_is_opened(source, uses):
    """The browser may have been open already, by another way out."""
    daemon = Daemon(DONE, uses=uses)
    with pytest.raises(Failed, match="Nothing was opened"):
        source(daemon, proxy="home").fetch(SINCE)
    assert not daemon.runs


def test_a_proxy_the_daemon_does_not_know(source):
    daemon = Daemon(DONE)
    with pytest.raises(Failed, match="Nothing was opened"):
        source(daemon, proxy="gone").fetch(SINCE)
    assert not daemon.runs and not daemon.sessions


def test_the_proxy_is_gone_when_a_person_has_answered(source):
    memory = {}
    with pytest.raises(NeedsYou):
        source(Daemon(needs("approve")), memory, proxy="home").fetch(SINCE)
    daemon = Daemon(DONE)
    daemon.sessions["s1"] = None
    with pytest.raises(Failed, match="Nothing was opened"):
        source(daemon, memory, proxy="home").fetch(SINCE, "")
    assert not daemon.runs


# --- a limited token, and a node with little room --------------------------

@pytest.mark.parametrize("known", [False, True])
def test_a_limited_token(source, known):
    """It cannot list what is there, only ask for its own profile."""
    profiles = [{"name": "fuffies-paypal", "proxy": None, "session_id": None}] if known else []
    daemon = Daemon(needs("approve"), limited=True, profiles=profiles)
    memory = {}
    with pytest.raises(NeedsYou) as asked:
        source(daemon, memory, proxy="home").fetch(SINCE)
    assert asked.value.link == "https://near.example.com/handoff/?page=TAB1"
    assert [(m, p) for m, p, _ in daemon.calls] == [
        ("GET", "/api/mesh/overview"), ("GET", "/api/profiles/fuffies-paypal"),
        ("PATCH", "/api/profiles/fuffies-paypal") if known else ("POST", "/api/profiles"),
        ("POST", "/api/sessions"), ("GET", "/api/sessions/s1"), ("POST", "/api/run")]


@pytest.mark.parametrize(("status", "said"), [(403, "checksum"), (409, "Nothing was opened")])
def test_a_limited_token_refuses_the_run(source, status, said):
    for proxy in ("", "home"):
        with pytest.raises(Failed, match=said) as error:
            source(Daemon(status, limited=True), proxy=proxy).fetch(SINCE)
        assert error.value.soon is None


def test_it_waits_until_there_is_room(source):
    with pytest.raises(Failed, match="no free browser") as error:
        source(Daemon(full=True)).fetch(SINCE)
    assert error.value.soon == 30
    # The browser had to make room for somebody else in the middle of it.
    for out in ({"ok": False, "error": "fuffies:page"}, DONE):
        memory = {}
        with pytest.raises(Failed, match="was closed during the update") as error:
            source(Daemon(out, gone=True), memory).fetch(SINCE)
        assert error.value.soon == 30 and "refused" not in memory and "waits" not in memory
    # A site that has changed is no reason to hurry.
    with pytest.raises(Failed) as error:
        source(Daemon({"ok": False, "error": "fuffies:page"})).fetch(SINCE)
    assert error.value.soon is None


def test_the_next_try_is_soon(tmp_path):
    feed = Feed(Store(tmp_path / "db"))
    number = feed.add_source("browser", "PayPal", {})

    def due(error):
        class Fails(Browser):
            def fetch(self, since, answer=None):
                raise error
        runner = Runner.__new__(Runner)
        runner.feed, runner.kinds, runner.config_of = feed, {"browser": Fails}, lambda source: {}
        asyncio.run(runner.run(number))
        return (feed.source(number)["due"] - time.time()) / 60
    assert 29 < due(Busy("full")) < 31
    assert 1439 < due(Failed("changed")) < 1441


# --- settings --------------------------------------------------------------

@pytest.mark.parametrize("config", [{"url": "http://browser.example.com"}, {"url": "browser"}, {"bank": "other"},
                                    {"proxy": "a b"}, {"profile": "../x"}])
def test_settings_that_cannot_be_right(source, config):
    with pytest.raises(Failed):
        source(Daemon(), **config).check()


@pytest.mark.parametrize("new", [{"url": "https://other.example.com"}, {"bank": "traderepublic"}])
def test_the_secrets_are_for_one_bank_and_one_address(new):
    old = {"bank": "paypal", "user": "ada", "password": "hunter2", "url": "https://near.example.com",
           "secret": "cluster-key", "profile": "", "proxy": ""}
    form = {**old, "password": "", "secret": ""}  # what the app shows of them
    assert config_from(Browser, form, old) == old
    with pytest.raises(Problem):
        config_from(Browser, {**form, **new}, old)


def test_a_restart_is_no_reason_to_sign_in(tmp_path):
    feed = Feed(Store(tmp_path / "db"))
    entry = {"kind": "browser", "name": "PayPal"}

    class State:
        ledger = None

    def start():
        runner = Runner.__new__(Runner)
        runner.feed, runner.kinds, runner.declared, runner.reader = feed, {"browser": Browser}, {}, None
        runner.declare({"source": [dict(entry)]})
        return next(s for s in feed.sources() if s["kind"] == "browser")
    first = start()
    assert first["due"] == 0
    feed.change_source(first["id"], due=9e9)
    assert start()["due"] == 9e9



def test_the_first_sign_in_waits_for_a_person(tmp_path):
    """A source of the configuration file starts with the app, when perhaps nobody is there."""
    visits = []

    class Bank(Browser):
        def fetch(self, since, answer=None):
            visits.append(answer)
            return Found()

    runner = Runner.__new__(Runner)
    runner.feed, runner.kinds, runner.declared = Feed(Store(tmp_path / "db")), {"browser": Bank}, {}
    runner.reader = runner.vault = runner.address = None
    runner.take = lambda number, found: None
    runner.declare({"source": [{"kind": "browser", "name": "PayPal"}]})
    number = next(s["id"] for s in runner.feed.sources() if s["kind"] == "browser")
    asyncio.run(runner.run(number))
    source = runner.feed.source(number)
    assert source["state"] == "asks" and "PayPal is ready" in source["question"]["text"] and not visits
    assert runner.troubles()[0]["first"]
    asyncio.run(runner.run(number, ""))
    assert runner.feed.source(number)["state"] == "ok" and runner.troubles() == []
    asyncio.run(runner.run(number))  # from then on by itself
    assert visits == ["", None]


def test_recipes():
    assert KINDS["browser"] == "Browser" and SCRIPT.lstrip().startswith("//")
    for recipe in RECIPES.values():
        page = recipe.page
        json.dumps(page)
        assert all(o.startswith("https://") for o in page["origins"])
        assert any(page["start"].startswith(o + "/") for o in page["origins"])
        assert all(s["name"].replace(" ", "").isalnum() for s in page["steps"]) and "take" in page["steps"][-1]


# --- a real browser and an invented bank -----------------------------------

class Bank(BaseHTTPRequestHandler):
    """User name, then password, then perhaps a code or an approval; then a list of exports."""

    def log_message(self, *args):
        pass

    def page(self, body, cookie=None):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if cookie:
            self.send_header("Set-Cookie", f"{cookie}; Path=/; Max-Age=9999")
        self.end_headers()
        self.wfile.write(f"<!doctype html><html lang=de><title>Bank</title>{body}".encode())

    def go(self, to, cookie=None):
        self.send_response(303)
        self.send_header("Location", to)
        if cookie:
            self.send_header("Set-Cookie", f"{cookie}; Path=/; Max-Age=9999")
        self.end_headers()

    def do_GET(self):
        bank, path = self.server, urlsplit(self.path).path
        bank.seen.append((self.command, path))
        known = f"in={bank.key}" in (self.headers.get("Cookie") or "")
        if path == "/file":
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Disposition", 'attachment; filename="Download.CSV"')
            self.end_headers()
            self.wfile.write(bank.file.encode())
        elif path == "/approved":
            self.page("ok" if bank.approved else "no")
        elif path == "/wait":
            self.page("<p>Open the app of the bank</p><script>setInterval(async () => { if ((await (await "
                      "fetch('/approved')).text()).includes('ok')) location = '/exports'; }, 200)</script>",
                      f"in={bank.key}" if bank.approved else None)
        elif not known and not (path == "/exports" and bank.approved):
            self.page("<form method=post action=/user><input name=user><button>Weiter</button></form>")
        elif bank.changed:
            self.page("<h1>Willkommen</h1><button>Bericht erstellen</button>")
        else:
            rows = "".join(f"<tr><td>Bericht {n}</td><td><a href=/file>Download</a></td></tr>"
                           for n in range(bank.exports, 0, -1))
            self.page("<h1>Exporte</h1><label>Von <input name=von></label><form method=post action=/make>"
                      f"<button>Bericht erstellen</button></form><table><tbody>{rows}</table>")

    def do_POST(self):
        bank, path = self.server, urlsplit(self.path).path
        given = parse_qs(self.rfile.read(int(self.headers["Content-Length"] or 0)).decode())
        bank.seen.append((self.command, path))
        ask = ("<form method=post action=/password><input type=password name=password><button>Weiter</button></form>")
        if path == "/user":
            self.page(ask)
        elif path == "/password" and given["password"] != ["hunter2"]:
            self.page(f"<p>Das Passwort ist falsch</p>{ask}")
        elif path == "/password":
            form = "<form method=post action=/code><input name=code><button>Weiter</button></form>"
            {"code": lambda: self.page(form),
             "approve": lambda: self.go("/wait"),
             "bot": lambda: self.page("<div id=captcha>Sind Sie ein Mensch?</div>"),
             "": lambda: self.go("/exports", f"in={bank.key}")}[bank.asks]()
        elif path == "/code":
            if given["code"] == ["123456"]:
                self.go("/exports", f"in={bank.key}")
            else:
                self.page("<p>Der Code ist falsch</p><form method=post action=/code><input name=code></form>")
        elif path == "/make":
            bank.exports += 1
            self.go("/exports")


DAEMON = os.environ.get("FUFFIES_TEST_BROWSER")
real = pytest.mark.skipif(not DAEMON, reason="needs a browser-daemon")


@pytest.fixture
def bank(monkeypatch):
    port = int(os.environ.get("FUFFIES_TEST_PORT", 0))
    server = ThreadingHTTPServer((os.environ["FUFFIES_TEST_HOST"], port), Bank)
    server.key = os.urandom(8).hex()
    server.seen, server.asks, server.approved, server.changed, server.exports = [], "", False, False, 2
    server.file = FIRST
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here = f"http://{os.environ['FUFFIES_TEST_HOST']}:{server.server_port}"
    monkeypatch.setitem(RECIPES, "paypal", Recipe("Testbank", 364, {
        "pause": 0.2, "start": f"{here}/exports", "origins": [here],
        "ready": ["role=button[name=/bericht erstellen/i]"],
        "user": ["input[name=user]"], "password": ["input[name=password]"], "code": ["input[name=code]"],
        "next": ["role=button[name=Weiter]"], "refused": ["text=/ist falsch/"], "approve": ["text=/Open the app/"],
        "bot": ["#captcha"],
        "steps": [{"name": "first day", "fill": "since", "form": {"de": "dd.mm.yyyy", "": "yyyy-mm-dd"},
                   "at": ["role=textbox[name=Von]"]},
                  {"name": "extra", "maybe": True, "click": ["#none"]},
                  {"name": "list", "mark": "table tbody tr"},
                  {"name": "create", "click": ["role=button[name=/bericht erstellen/i]"]},
                  {"name": "download", "rows": "table tbody tr", "seconds": 60,
                   "take": ["role=link[name=Download]"]}]}))
    server.config = {"bank": "paypal", "user": "ada", "password": "hunter2", "url": DAEMON,
                     "profile": os.environ.get("FUFFIES_TEST_PROFILE") or f"fuffies-test-{server.key}",
                     "proxy": os.environ.get("FUFFIES_TEST_PROXY", ""),
                     "secret": Path(os.environ["FUFFIES_TEST_SECRET"]).read_text().strip()}
    yield server
    server.shutdown()
    server.server_close()


def count(bank, path):
    return sum(p == path and m == "POST" for m, p in bank.seen)


@real
def test_real_run(bank):
    memory = {}
    assert len(Browser(bank.config, memory).fetch(SINCE).statements[0].rows) == 2
    bank.file = SECOND
    assert len(Browser(bank.config, memory).fetch(SINCE).statements) == 2
    assert count(bank, "/password") == 1 and bank.exports == 4  # the profile was still signed in


@real
@pytest.mark.parametrize("asks", ["code", "approve", "bot"])
def test_real_person(bank, asks):
    bank.asks, memory = asks, {}
    with pytest.raises(NeedsYou) as asked:
        Browser(bank.config, memory).fetch(SINCE)
    assert "/handoff/?page=" in asked.value.link and asked.value.kind == ("code" if asks == "code" else "confirm")
    if asks == "bot":
        with pytest.raises(NeedsYou):  # still there
            Browser(bank.config, memory).fetch(SINCE, "")
        return
    if asks == "code":
        with pytest.raises(NeedsYou, match="not accepted"):
            Browser(bank.config, memory).fetch(SINCE, "111111")
    bank.approved = True
    assert Browser(bank.config, memory).fetch(SINCE, "123456" if asks == "code" else "").statements
    assert count(bank, "/password") == 1


@real
def test_real_wrong_password(bank):
    memory, config = {}, {**bank.config, "password": "wrong"}
    for _ in range(2):
        with pytest.raises(Failed, match="rejected the user name or password"):
            Browser(config, memory).fetch(SINCE)
    assert count(bank, "/password") == 1


@real
def test_real_site_has_changed(bank):
    bank.changed = True
    with pytest.raises(Failed, match="“first day” was not found"):
        Browser(bank.config, {}).fetch(SINCE)


@real
def test_real_file_is_no_statement(bank):
    bank.file = "<!doctype html><p>Session expired"
    with pytest.raises(Failed, match="a file that Fuffies cannot read"):
        Browser(bank.config, {}).fetch(SINCE)


@real
def test_real_unknown_proxy(bank):
    with pytest.raises(Failed, match="Nothing was opened"):
        Browser({**bank.config, "proxy": "gone"}, {}).fetch(SINCE)
    assert not bank.seen
