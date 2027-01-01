"""Banks through Woob: the source with a made-up process, then the driver with the real Woob and an invented bank.

The last tests run when FUFFIES_TEST_WOOB names a folder as FUFFIES_WOOB does (`nix build .#woob`)."""

import base64
import json
import os
import subprocess
import sys
import threading
from datetime import date, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from fuffies.app import Problem, config_from
from fuffies.feed import Feed
from fuffies.sources import Failed, Found, NeedsYou, Statement
from fuffies.statements import original, originals
from fuffies.store import Store

before = os.environ.get("FUFFIES_WOOB")
os.environ["FUFFIES_WOOB"] = "/nowhere"
from fuffies.sources import woob  # noqa: E402

if before is None:
    del os.environ["FUFFIES_WOOB"]

TODAY = date.today()
SINCE = TODAY - timedelta(days=400)
REAL = os.environ.get("FUFFIES_TEST_WOOB")
IBAN = "FR1420041010050500013M02606"
PROGRAM = """#!{python}
import json, os, pathlib, sys
place = pathlib.Path({place!r})
asked = json.load(sys.stdin)
calls = json.loads((place / "calls").read_text())
calls.append({{"asked": asked, "argv": sys.argv[1:], "env": dict(os.environ)}})
(place / "calls").write_text(json.dumps(calls))
answers = json.loads((place / "answers").read_text())
(place / "answers").write_text(json.dumps(answers[1:]))
print(answers[0] if isinstance(answers[0], str) else json.dumps(answers[0]))
"""


def ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


def row(days, amount, label, raw="", pending=False):
    return {"day": ago(days), "amount": amount, "label": label, "raw": raw, "pending": pending}


def account(*rows, **more):
    return {"id": "0004", "iban": IBAN, "name": "Compte", "currency": "EUR", "balance": "70.00", "rows": list(rows),
            "complete": True, **more}


def lists(*accounts, **more):
    return {"accounts": list(accounts), "unknown": 0, "state": {"browser_state": {"cookies": "c1"}}, **more}


FIRST = lists(account(row(3, "-30.00", "BOULANGERIE", "CARTE 01/02 BOULANGERIE"), row(1, "-5", "KIOSQUE", "", True)))


@pytest.fixture
def bank(monkeypatch, tmp_path):
    """bank(answers..., memory, settings) -> a source; bank.calls() -> what Woob was asked."""
    program = tmp_path / "bin" / "python"
    program.parent.mkdir()
    program.write_text(PROGRAM.format(python=sys.executable, place=str(tmp_path)))
    program.chmod(0o755)
    monkeypatch.setattr(woob, "HOME", str(tmp_path))

    def make(*answers, memory=None, **config):
        (tmp_path / "answers").write_text(json.dumps(answers))
        (tmp_path / "calls").write_text("[]")
        return woob.Woob({"bank": "boursorama", "user": "12345678", "password": "hunter2", "proxy": "", **config},
                         {} if memory is None else memory)
    make.calls = lambda: json.loads((tmp_path / "calls").read_text())
    return make


def again(memory):
    """As the app keeps it between two runs."""
    text = json.dumps(memory)
    assert "hunter2" not in text
    return json.loads(text)


def test_a_run(bank, monkeypatch):
    monkeypatch.setenv("FUFFIES_OIDC_SECRET_FILE", "/run/secrets/x")
    memory = {}
    (one,) = bank(FIRST, memory=memory).fetch(SINCE).statements
    assert (one.key, one.name, one.balance) == (IBAN, "Compte", Decimal("70.00"))
    assert one.since == TODAY - timedelta(days=180)
    assert [(r.payee, r.note, r.pending, r.ref) for r in one.rows] == [
        ("BOULANGERIE", "CARTE 01/02 BOULANGERIE", False, ""), ("KIOSQUE", "", True, "")]
    (call,) = bank.calls()
    assert call["asked"]["config"] == {"login": "12345678", "password": "hunter2"}
    assert "hunter2" not in json.dumps([call["argv"], call["env"]]) and "FUFFIES_OIDC_SECRET_FILE" not in call["env"]
    assert not Path(call["env"]["HOME"]).exists()
    # The next one brings the session along and asks for less.
    bank(FIRST, memory=again(memory)).fetch(SINCE)
    (call,) = bank.calls()
    assert call["asked"]["state"] == {"browser_state": {"cookies": "c1"}} and call["asked"]["since"] == ago(60)


def test_statements_of_the_bank(bank, tmp_path):
    paper = {"id": "a1", "account": "0004", "day": "2026-12-03", "content": base64.b64encode(b"%PDF-1.4 x").decode()}
    memory = {}
    (got,) = bank({**FIRST, "papers": [paper]}, memory=memory).fetch(SINCE).papers
    assert (got.key, got.since, got.until) == (IBAN, date(2026, 11, 1), date(2026, 11, 30))
    memory = again(memory)
    bank({**FIRST, "papers": [], "lost": True}, memory=memory).fetch(SINCE)
    assert bank.calls()[0]["asked"]["papers"]["known"] == ["a1"]
    bank(FIRST, memory=again(memory)).fetch(SINCE)
    assert bank.calls()[0]["asked"]["papers"] is None  # it rests for a while
    feed = Feed(Store(tmp_path / "db"))
    number = feed.add_source("woob", "Bank", {})
    feed.take(number, Found(statements=[Statement(IBAN, "Compte", [])], papers=[got]))
    feed.assign(number, IBAN, "Assets:Bank")
    (one,) = originals(feed, "Assets:Bank", date(2026, 11, 1), date(2026, 11, 30))
    assert original(feed, one["id"], None) == (got.name, got.content) and one["size"] == len(got.content)
    assert not originals(feed, "Assets:Bank", date(2026, 12, 1)) and not originals(feed, "Assets:Other")
    feed.drop_source(number)
    assert original(feed, one["id"], None) is None


def test_nothing_is_there_twice(bank, tmp_path):
    feed, memory = Feed(Store(tmp_path / "db")), {}
    number = feed.add_source("woob", "BoursoBank", {})
    booked = lists(account(row(3, "-30.00", "BOULANGERIE"), row(0, "-5.00", "KIOSQUE PARIS"),
                           row(2, "-4.00", "METRO"), row(2, "-4.00", "METRO")))
    for answer in (FIRST, FIRST, booked, booked):
        feed.take(number, bank(answer, memory=memory).fetch(SINCE))
    rows = [r for r in feed.rows(number, IBAN) if not r.gone]
    assert sorted((r.amount, r.pending) for r in rows) == [(-30, False), (-5, False), (-4, False), (-4, False)]
    assert len(feed.rows(number, IBAN)) == 4  # the pending one became the booked one


def test_a_list_that_was_cut(bank):
    (one, two) = bank(lists(account(row(90, "1", "A"), complete=False),
                            account(id="5", iban="", complete=False))).fetch(SINCE).statements
    assert one.since == TODAY - timedelta(days=90)
    assert two.since is None and two.key == "boursorama:5"


def test_a_list_without_its_end_is_not_believed(bank):
    memory = {}
    bank(FIRST, memory=memory).fetch(SINCE)
    found = bank(lists(account()), memory=memory).fetch(SINCE)
    (one,) = found.statements
    assert one.since is None and one.balance is None and "did not send all" in found.note


def test_an_account_keeps_its_key_and_is_missed(bank):
    memory = {}
    bank(FIRST, memory=memory).fetch(SINCE)
    assert bank(lists(account(row(3, "-30", "B"), iban="")), memory=memory).fetch(SINCE).statements[0].key == IBAN
    assert "Compte" in bank(lists(), memory=memory).fetch(SINCE).missing
    memory["gone"]["0004"] = ago(20)
    assert not bank(lists(), memory=memory).fetch(SINCE).missing


@pytest.mark.parametrize(("needs", "kind", "answer", "sent"), [
    ({"needs": "code", "field": "code", "by": "sms"}, "code", " 123456 ", {"code": "123456"}),
    ({"needs": "code", "field": "email_code", "by": "email"}, "code", "9", {"email_code": "9"}),
    ({"needs": "approve"}, "confirm", "", {"resume": "1"}), ({"needs": "mfa"}, "confirm", "", {}),
    ({"needs": "visit"}, "confirm", "", {})])
def test_a_person_is_needed(bank, needs, kind, answer, sent):
    memory = {}
    with pytest.raises(NeedsYou) as asked:
        bank({**needs, "state": {"browser_state": {"otp_number": "7"}}}, memory=memory).fetch(SINCE)
    assert asked.value.kind == kind
    memory = again(memory)
    with pytest.raises(NeedsYou):  # nobody has answered: the bank hears nothing
        bank(memory=memory).fetch(SINCE)
    assert not bank.calls()
    assert bank(FIRST, memory=memory).fetch(SINCE, answer).statements and "waits" not in memory
    (call,) = bank.calls()
    assert call["asked"]["config"] == {"login": "12345678", "password": "hunter2", **sent}
    assert call["asked"]["state"] == {"browser_state": {"otp_number": "7"}}


def test_a_wrong_code_and_a_late_one(bank):
    memory, ask = {}, {"needs": "code", "field": "code", "by": "sms", "state": {}}
    with pytest.raises(NeedsYou, match="by SMS"):
        bank(ask, memory=memory).fetch(SINCE)
    with pytest.raises(NeedsYou):  # an empty code is none
        bank(memory=memory).fetch(SINCE, " ")
    with pytest.raises(NeedsYou, match="not accepted"):
        bank({"needs": "again", "state": {}}, memory=memory).fetch(SINCE, "1")
    memory["waits"]["at"] -= 3600
    with pytest.raises(NeedsYou, match="has expired"):
        bank(ask, memory=memory).fetch(SINCE, "2")
    assert "code" not in bank.calls()[0]["asked"]["config"]


def test_a_refused_password_is_never_sent_again(bank):
    memory = {}
    with pytest.raises(Failed, match="rejected the customer number or password"):
        bank({"error": "password", "state": {}}, memory=memory).fetch(SINCE)
    memory = again(memory)
    for answer in (None, ""):
        with pytest.raises(Failed, match="rejected the customer number or password"):
            bank(memory=memory).fetch(SINCE, answer)
    assert not bank.calls()
    assert bank(FIRST, memory=memory, password="better").fetch(SINCE).statements and "refused" not in memory


@pytest.mark.parametrize("word", ["locked", "expired"])
def test_a_locked_access_waits_for_the_user(bank, word):
    memory = {}
    for answer in ({"error": word, "state": {}},), ():
        with pytest.raises(NeedsYou):
            bank(*answer, memory=memory).fetch(SINCE)
    assert not bank.calls() and bank(FIRST, memory=memory).fetch(SINCE, "").statements


@pytest.mark.parametrize(("out", "said"), [
    ({"error": "away"}, "not responding"), ({"error": "proxy"}, "was not contacted"), ({"error": "changed"}, "changed"),
    ({"error": "hunter2"}, "changed"), ("no json", "could not be started"), ([], "Unexpected response"),
    (lists({"id": "1"}), "Unexpected response")])
def test_what_goes_wrong(bank, out, said):
    with pytest.raises(Failed, match=said) as error:
        bank(out).fetch(SINCE)
    assert "hunter2" not in str(error.value)


def test_woob_is_not_there(bank, monkeypatch):
    source = bank(FIRST)
    monkeypatch.setattr(woob, "HOME", "/nowhere")
    with pytest.raises(Failed, match="could not be started"):
        source.fetch(SINCE)


@pytest.mark.parametrize("config", [
    {"bank": "other"}, {"user": "ada"}, {"password": "a b"}, {"bank": "lcl"}, {"proxy": "192.0.2.1:1080"},
    {"proxy": "socks5://192.0.2.1:1080"}, {"proxy": "http://a:b@192.0.2.1:1"}])
def test_settings_that_cannot_be_right(bank, config):
    with pytest.raises(Failed):
        bank(**config).check()


def test_the_password_is_for_one_bank():
    old = {"bank": "boursorama", "user": "1234567890", "password": "123456", "proxy": ""}
    form = {**old, "password": ""}
    assert config_from(woob.Woob, form, old) == old
    with pytest.raises(Problem):
        config_from(woob.Woob, {**form, "bank": "lcl"}, old)


def test_the_environment_proxy_is_for_runs_without_one(bank, monkeypatch):
    monkeypatch.setenv("no_proxy", "bank.example")
    for proxy, there in ("", True), ("socks5h://192.0.2.1:1080", False):
        bank(FIRST, proxy=proxy).fetch(SINCE)
        assert ("no_proxy" in bank.calls()[0]["env"]) is there


# --- the real Woob and an invented bank ------------------------------------

MODULE = '''
from woob.browser import URL, LoginBrowser, StatesMixin, need_login
from woob.browser.elements import DictElement, ItemElement, method
from woob.browser.filters.json import Dict
from woob.browser.filters.standard import CleanDecimal, CleanText, Date
from woob.browser.pages import JsonPage, LoggedPage
from woob.capabilities.bank import Account, CapBank, Transaction
from woob.capabilities.bill import CapDocument, Document, Subscription
from woob.exceptions import (ActionNeeded, ActionType, AppValidation, BrowserIncorrectPassword, BrowserUserBanned,
                             SentOTPQuestion)
from woob.tools.backend import BackendConfig, Module
from woob.tools.value import Value, ValueBackendPassword, ValueTransient


class Said(JsonPage):
    pass


class Accounts(LoggedPage, JsonPage):
    @method
    class accounts(DictElement):
        class item(ItemElement):
            klass = Account
            obj_id = CleanText(Dict("id"))
            obj_iban = CleanText(Dict("iban"))
            obj_label = CleanText(Dict("label"))
            obj_balance = CleanDecimal.SI(Dict("balance"))
            obj_currency = "EUR"

            def obj_type(self):
                return getattr(Account, "TYPE_" + self.el["type"])


class History(LoggedPage, JsonPage):
    @method
    class rows(DictElement):
        class item(ItemElement):
            klass = Transaction
            obj_date = Date(Dict("day"))
            obj_amount = CleanDecimal.SI(Dict("amount"))
            obj_label = CleanText(Dict("label"))

            def obj_coming(self):
                return self.el.get("coming", False)


class Papers(LoggedPage, JsonPage):
    @method
    class papers(DictElement):
        class item(ItemElement):
            klass = Document
            obj_id = CleanText(Dict("id"))
            obj_date = Date(Dict("day"))
            obj_type = CleanText(Dict("type"))
            obj_format = "pdf"


class Browser(LoginBrowser, StatesMixin):
    BASEURL = "%(url)s"
    login = URL("/login", Said)
    accounts = URL("/accounts", Accounts)
    history = URL("/history/(?P<id>.*)", History)
    papers = URL("/papers/(?P<id>.*)", Papers)
    __states__ = ("asked",)

    def __init__(self, config, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.config, self.asked = config, None

    def do_login(self):
        self.login.go(data={"user": self.username, "password": self.password, "asked": self.asked or "",
                            "code": self.config["code"].get() or "", "resume": self.config["resume"].get() or ""})
        said = self.page.doc["said"]
        print("printed", self.password)
        self.asked = said
        if said == "wrong code":
            raise BrowserIncorrectPassword("no " + self.password, bad_fields=["code"])
        if said == "wrong":
            raise BrowserIncorrectPassword("no " + self.password)
        if said == "banned":
            raise BrowserUserBanned()
        if said == "sms":
            raise SentOTPQuestion("code", medium_type="sms", message="text of the bank")
        if said == "app":
            raise AppValidation("text of the bank")
        if said == "mfa":
            raise ActionNeeded("text of the bank", action_type=ActionType.PERFORM_MFA)
        if said == "odd":
            raise AssertionError("text of the bank " + self.password)


class Invented(Module, CapBank, CapDocument):
    NAME, DESCRIPTION, MAINTAINER, EMAIL, LICENSE = "invented", "x", "x", "x", "LGPLv3+"
    CONFIG = BackendConfig(ValueBackendPassword("login", masked=False), ValueBackendPassword("password"),
                           ValueTransient("code"), ValueTransient("resume"), ValueTransient("request_information"))
    BROWSER = Browser

    def create_default_browser(self):
        return self.create_browser(self.config, self.config["login"].get(), self.config["password"].get())

    def iter_accounts(self):
        self.browser.do_login() if not self.browser.session.cookies else None
        self.browser.accounts.go()
        yield from self.browser.page.accounts()

    def iter_subscription(self):
        for number in ("%(masked)s", "99999999999"):
            one = Subscription()
            one.id = number
            yield one

    def iter_documents(self, subscription):
        self.browser.papers.go(id="1")
        yield from self.browser.page.papers()

    def download_document(self, document):
        return self.browser.open("/file/" + document.id).content

    def iter_history(self, account):
        self.browser.history.go(id=account.id)
        yield from (t for t in self.browser.page.rows() if not t.coming)

    def iter_coming(self, account):
        self.browser.history.go(id=account.id)
        yield from (t for t in self.browser.page.rows() if t.coming)
'''


class Server(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
        self.server.logins.append(form)
        said = self.server.says.pop(0) if self.server.says else "welcome"
        self.reply({"said": said}, cookie=said == "welcome")

    def do_GET(self):
        self.server.seen.append(self.path)
        if self.path == "/accounts":
            self.reply([{"id": "1", "iban": IBAN, "label": "Compte  chèque", "balance": "70.10", "type": "CHECKING"},
                        {"id": "2", "iban": "", "label": "Carte", "balance": "-5", "type": "CARD"},
                        {"id": "3", "iban": "", "label": "Autre", "balance": "1", "type": "UNKNOWN"}])
        elif self.path.startswith("/papers"):
            self.reply([{"id": name, "day": ago(days), "type": kind} for name, days, kind in (
                ("p1", 5, "statement"), ("p2", 35, "statement"), ("p3", 5, "RIB"), ("p4", 9000, "statement"))])
        elif self.path.startswith("/file"):
            self.reply(raw=b"%PDF-1.4 " + self.path.encode())
        else:
            self.reply([{"day": TODAY.isoformat(), "amount": "-5.25", "label": "KIOSQUE", "coming": True},
                        {"day": ago(-9), "amount": "-800", "label": "LOYER", "coming": True},
                        {"day": ago(3), "amount": "-30.00", "label": "BOULANGERIE"},
                        {"day": ago(500), "amount": "-1", "label": "VIEUX"},
                        {"day": ago(501), "amount": "-1", "label": "PLUS VIEUX"}])

    def reply(self, data=None, cookie=False, raw=None):
        text = raw or json.dumps(data).encode()
        self.send_response(200)
        if cookie:
            self.send_header("Set-Cookie", "session=c1")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)


@pytest.fixture
def real(monkeypatch, tmp_path):
    if not REAL:
        pytest.skip("FUFFIES_TEST_WOOB is not set")
    server = HTTPServer(("127.0.0.1", 0), Server)
    server.logins, server.seen, server.says = [], [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = tmp_path / "home"
    (home / "modules" / "invented").mkdir(parents=True)
    (home / "bin").symlink_to(f"{REAL}/bin")
    (home / "modules" / "invented" / "__init__.py").write_text(
        MODULE.replace("%(url)s", f"http://127.0.0.1:{server.server_port}/")
        .replace("%(masked)s", f"{IBAN[4:8]}****{IBAN[12:]}"))
    monkeypatch.setattr(woob, "HOME", str(home))
    monkeypatch.setitem(woob.BANKS, "invented", woob.Bank("Invented", 400, ".+", ".+", ""))

    def make(*says, memory=None, **config):
        server.says[:], server.logins[:], server.seen[:] = says, [], []
        return woob.Woob({"bank": "invented", "user": "ada", "password": "hunter2", "proxy": "", **config},
                         {} if memory is None else memory)
    make.server = server
    yield make
    server.shutdown()
    server.server_close()


def test_the_driver_reads_accounts(real):
    memory = {}
    found = real(memory=memory).fetch(SINCE)
    (one,) = found.statements
    assert (one.key, one.name, one.balance, one.since) == (IBAN, "Compte chèque", Decimal("70.10"), SINCE)
    assert [(r.payee, r.amount, r.pending) for r in one.rows] == [
        ("BOULANGERIE", Decimal("-30.00"), False), ("KIOSQUE", Decimal("-5.25"), True)]
    assert "unknown type were left out: 1" in found.note
    # The session goes on: no second login.
    memory = again(memory)
    assert real(memory=memory).fetch(SINCE).statements and not real.server.logins


def test_the_driver_gets_statements(real):
    memory = {}
    found = real(memory=memory).fetch(SINCE).papers
    assert [(p.key, p.content) for p in found] == [(IBAN, b"%PDF-1.4 /file/p1"), (IBAN, b"%PDF-1.4 /file/p2")]
    assert not real(memory=again(memory)).fetch(SINCE).papers and not [x for x in real.server.seen if "/file" in x]


def test_the_driver_asks(real):
    memory = {}
    with pytest.raises(NeedsYou, match="by SMS") as asked:
        real("sms", memory=memory).fetch(SINCE)
    assert "text of the bank" not in str(asked.value)
    with pytest.raises(NeedsYou, match="not accepted"):
        real("wrong code", memory=memory).fetch(SINCE, "1")
    assert real(memory=memory).fetch(SINCE, "2").statements
    assert real.server.logins == [{"user": "ada", "password": "hunter2", "asked": "wrong code", "code": "2"}]
    with pytest.raises(NeedsYou, match="Approve"):
        real("app", memory=(memory := {})).fetch(SINCE)
    assert real(memory=memory).fetch(SINCE, "").statements and real.server.logins[0]["resume"] == "1"


@pytest.mark.parametrize(("says", "error", "said"), [
    ("wrong", Failed, "rejected the customer number"), ("banned", NeedsYou, "has locked"),
    ("mfa", NeedsYou, "strong authentication"), ("odd", Failed, "has changed")])
def test_the_driver_says_one_word(real, says, error, said):
    with pytest.raises(error, match=said) as raised:
        real(says).fetch(SINCE)
    assert "hunter2" not in str(raised.value) and "text of" not in str(raised.value)


def test_the_driver_never_goes_around_the_proxy(real):
    with pytest.raises(Failed, match="was not contacted"):
        real(proxy="socks5h://127.0.0.1:9").fetch(SINCE)
    assert not real.server.logins and not real.server.seen


@pytest.mark.skipif(not REAL, reason="FUFFIES_TEST_WOOB is not set")
def test_the_proxy_guard(real):
    """Also for a request that has lost its proxy on the way."""
    code = f"""
import sys
sys.path.append({str(woob.DRIVER.parent)!r})
import requests, woob_driver
woob_driver.only_through("socks5h://127.0.0.1:9")
try:
    requests.get("http://127.0.0.1:{real.server.server_port}/accounts")
except woob_driver.Direct:
    print("refused")
"""
    done = subprocess.run([f"{REAL}/bin/python", "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout == "refused\n" and not real.server.seen


@pytest.mark.skipif(not REAL, reason="FUFFIES_TEST_WOOB is not set")
@pytest.mark.parametrize("name", ["boursorama", "lcl"])
def test_the_modules_that_come_along_load(name, monkeypatch, tmp_path):
    """Up to their first request, which the proxy does not let through."""
    monkeypatch.setattr(woob, "HOME", REAL)
    source = woob.Woob({"bank": name, "user": "1234567890", "password": "123456", "proxy": "http://127.0.0.1:9"}, {})
    with pytest.raises(Failed, match="proxy is not responding"):
        source.fetch(SINCE)
