"""The bank connectors, against a made-up bank. No network, invented data only."""

import json
import re
import time
from base64 import b64decode, b64encode
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient  # before a test replaces httpx.Client

from fuffies.app import create_app
from fuffies.auth import SESSION
from fuffies.sources import Failed, NeedsYou, enablebanking
from fuffies.sources.enablebanking import EnableBanking
from fuffies.sources.fints import FinTS, clean_note, doubtful, split_name

IBAN, OTHER = "DE89370400440532013000", "DE02120300000000202051"
TODAY = date.today()
LONG_AGO = TODAY - timedelta(days=400)
WINDOW = TODAY - timedelta(days=89)


def ago(days):
    return TODAY - timedelta(days=days)


def kept(memory):
    """Memory as it looks after the database."""
    return json.loads(json.dumps(memory))


# --- texts -----------------------------------------------------------------

def test_notes_lose_their_references():
    assert clean_note("EREF+123 MREF+M-1 CRED+DE98ZZZ09999999999 SVWZ+Rent May") == "Rent May"
    assert clean_note("SVWZ+Rent  May ABWA+Someone else") == "Rent May"
    assert clean_note("Invoice 7 EREF+NOTPROVIDED") == "Invoice 7"
    assert clean_note("EREF+NOTPROVIDEDMREF+ABCSVWZ+Rent May") == "Rent May"
    assert clean_note("EREF: 1 SVWZ: Books") == "Books"
    assert clean_note("Coffee + cake at BIC+Co") == "Coffee + cake at BIC+Co"
    assert clean_note(None) == ""


def test_names_lose_a_glued_account():
    assert split_name(f"{OTHER}Jane Doe") == ("Jane Doe", OTHER)
    assert split_name(f"{OTHER}Jane Doe", OTHER) == ("Jane Doe", OTHER)
    assert split_name("1234567890Jane Doe") == ("Jane Doe", "")
    assert split_name("Depot GmbH", "123456") == ("Depot GmbH", "")


def test_a_list_that_shrinks_is_doubted_for_three_days():
    memory = {}
    assert not doubtful(memory, "a", [ago(5), ago(2)], WINDOW)
    assert doubtful(memory, "a", [ago(5)], WINDOW)
    assert doubtful(memory, "a", [ago(5)], WINDOW, TODAY + timedelta(days=2))
    assert not doubtful(memory, "a", [ago(5)], WINDOW, TODAY + timedelta(days=3))
    assert doubtful(memory, "a", [], WINDOW)
    assert doubtful(memory, "a", [], WINDOW, TODAY + timedelta(days=30))
    assert not doubtful(memory, "a", [], ago(4))  # the last known booking is out of sight


# --- FinTS -----------------------------------------------------------------

def mt940(*bookings):
    """Bookings (day, amount as in the format, mark, details) as a bank sends them."""
    lines = ["", ":20:STARTUMS", ":25:37040044/532013000", ":28C:0", f":60F:C{ago(80):%y%m%d}EUR1000,00"]
    for day, amount, mark, details in bookings:
        lines += [f":61:{day:%y%m%d}{day:%m%d}{mark}{amount}NMSCNONREF", f":86:{details}"]
    return "\r\n".join([*lines, f":62F:C{TODAY:%y%m%d}EUR1000,00", "-"])


BOOKINGS = mt940(
    (ago(9), "12,50", "D", "177?00SEPA-LASTSCHRIFT?20EREF+77?21SVWZ+Books?30COBADEFFXXX?31" + OTHER + "?32Bookshop"),
    (ago(8), "1000,00", "C", f"166?00GUTSCHRIFT?20SVWZ+Pay?32{OTHER}?33Employer"),
    (ago(7), "5,00", "RC", "166?00STORNO?20Taken back?32Someone"),
    (ago(6), "7,00", "RD", "166?00STORNO?20Given back?32Someone"))


class Bank:
    """The server side of FinTS, as little of it as the connector needs."""

    def __init__(self):
        self.pin, self.tan, self.tan_for, self.decoupled, self.approved = "12345", "4711", set(), False, True
        self.bookings, self.code, self.bad_pin_code, self.media = BOOKINGS, "0020", "9942", 1
        self.logins, self.seen, self.syncs, self.tans, self.down, self.waiting = 0, [], 0, [], False, None
        self.numbers, self.each = [(IBAN, "532013000")], False

    def request(self, session, method, url, data=None, **more):
        import requests
        from fints.message import FinTSInstituteMessage
        assert more["timeout"] and more["allow_redirects"] is False
        if self.down:
            raise requests.ConnectionError("secret address")
        message = FinTSInstituteMessage(segments=b64decode(data))
        answer = requests.Response()
        answer.status_code = 200
        answer._content = b64encode(self.reply(message).encode("iso-8859-1"))
        return answer

    def reply(self, message):
        head = message.find_segment_first("HNHBK")
        sent = [s for s in message.find_segments() if s.header.type.startswith("HK")]
        kinds = [s.header.type for s in sent]
        self.seen += kinds
        out = ["HIRMG:3:2+0010::Received"]
        self.number = 3

        def add(kind, version, to, body):
            self.number += 1
            out.append(f"{kind}:{self.number}:{version}{f':{to}' if to else ''}+{body}")

        signature = message.find_segment_first("HNSHA").user_defined_signature
        if "HKIDN" in kinds:
            self.logins += 1
        if str(signature.pin) != self.pin:
            out[0] = f"HIRMG:3:2+9050::Wrong+{self.bad_pin_code}::PIN wrong"
            return self.wrap(head, out)
        hktan = next((s for s in sent if s.header.type == "HKTAN"), None)
        for s in sent:
            kind, to = s.header.type, s.header.number
            if kind == "HKVVB":
                add("HIRMS", 2, to, "3920::Methods:999:922:923")
                self.parameters(add, to)
            elif kind == "HKSYN":
                self.syncs += 1
                add("HISYN", 4, to, "SYSTEM1")
            elif kind == "HKTAB":
                names = "".join(f"+A:1:::::::::::Phone {n + 1}" for n in range(self.media))
                add("HITAB", 4, to, f"0{names}")
            elif kind in ("HKSPA", "HKSAL", "HKKAZ"):
                if kind in self.tan_for and hktan:
                    self.waiting = kind
                else:
                    self.order(add, kind, to)
            elif kind == "HKTAN":
                self.second_factor(add, s, kinds, signature)
        return self.wrap(head, out)

    def second_factor(self, add, s, kinds, signature):
        to = s.header.number
        if s.tan_process == "4":
            wanted = "HKIDN" in kinds and "HKIDN" in self.tan_for or self.waiting
            if not wanted:
                return add("HITAN", 6, to, "4++noref+nochallenge")
            self.waiting = self.waiting or "HKIDN"
            add("HIRMS", 2, to, "3955::Approve it" if self.decoupled else "0030::TAN please")
            return add("HITAN", 6, to, "4++REF1+Look at your phone")
        if s.tan_process == "S" and not self.approved:
            add("HIRMS", 2, to, "3956::Not yet")
            return add("HITAN", 6, to, "S++REF1")
        if s.tan_process == "2":
            self.tans.append(str(signature.tan))
            if self.tans[-1] != self.tan:
                return add("HIRMS", 2, to, "9941::TAN wrong")
        assert s.task_reference == "REF1"
        if not self.each:
            self.tan_for.discard(self.waiting)
        kind, self.waiting = self.waiting, None
        add("HITAN", 6, to, f"{s.tan_process}++REF1")
        if kind != "HKIDN":
            self.order(add, kind, to)

    def parameters(self, add, to):
        methods = "".join(
            f":{code}:2:X{code}:::{name}:6:1:TAN:999:J:1:N:0:0:N:J:00:{must}:N:{media}"
            for code, name, must, media in (("922", "pushTAN", 2, 3), ("923", "smsTAN", 0, 1)))
        add("HIBPA", 3, to, "1+280:37040044+Example Bank+1+1+300")
        add("HIKAZS", 6, to, "1+1+1+60:J:N")
        add("HISALS", 6, to, "1+1+1")
        add("HITABS", 4, to, "1+1+1")
        add("HITANS", 6, to, f"1+1+1+J:N:0{methods}")
        add("HIPINS", 1, to, "1+1+1+5:20:6:User::HKSPA:J:HKSAL:J:HKKAZ:J:HKTAB:N")
        add("HIUPA", 4, to, "me+1+0")
        for iban, account in self.numbers:
            add("HIUPD", 6, to, f"{account}::280:37040044+{iban}+me+1+EUR+Jane Doe++Checking++HKSAL:1+HKKAZ:1")

    def order(self, add, kind, to):
        if kind == "HKSPA":
            add("HISPA", 1, to, "+".join(f"J:{i}:COBADEFFXXX:{a}::280:37040044" for i, a in self.numbers))
        elif kind == "HKSAL":
            add("HISAL", 6, to, f"532013000::280:37040044+Checking+EUR+C:1234,5:EUR:{ago(1):%Y%m%d}")
        else:
            add("HIRMS", 2, to, f"{self.code}::About the bookings")
            if self.bookings:
                add("HIKAZ", 6, to, f"@{len(self.bookings)}@{self.bookings}")

    @staticmethod
    def wrap(head, out):
        body = "'".join(out)
        dialog = "DIALOG1" if head.dialog_id == "0" else head.dialog_id
        return (f"HNHBK:1:3+000000000999+300+{dialog}+{head.message_number}+{dialog}:{head.message_number}'"
                f"{body}'HNHBS:99:1+{head.message_number}'")


@pytest.fixture
def bank(monkeypatch):
    requests = pytest.importorskip("requests")
    pytest.importorskip("fints")
    bank = Bank()
    monkeypatch.setattr(requests.Session, "request",
                        lambda session, method, url, **more: bank.request(session, method, url, **more))
    return bank


LOGIN = {"bank": "37040044", "url": "https://bank.example/fints", "user": "me", "pin": "12345", "product": "P",
         "method": "923", "medium": ""}


def test_fints_reads_bookings_and_balance(bank):
    memory = {}
    found = FinTS(LOGIN, memory).fetch(LONG_AGO)
    [s] = found.statements
    assert (s.key, s.name, s.currency) == (IBAN, "Checking 3000", "EUR")
    assert (s.balance, s.balance_day) == (Decimal("1234.5"), ago(1))
    assert s.since == ago(60)  # the bank says that it keeps 60 days
    assert [(r.day, r.amount) for r in s.rows] == [
        (ago(9), Decimal("-12.50")), (ago(8), Decimal("1000.00")), (ago(7), Decimal("-5.00")), (ago(6), Decimal("7"))]
    assert [(r.payee, r.note, r.iban, r.ref) for r in s.rows[:3]] == [
        ("Bookshop", "Books", OTHER, ""), ("Employer", "Pay", OTHER, ""), ("Someone", "Taken back", "", "")]
    assert found.note == ""
    assert "12345" not in json.dumps(memory)
    # The bank knows this program the next time, and the same call gives the same rows.
    again = FinTS(LOGIN, kept(memory)).fetch(LONG_AGO)
    assert again == found and bank.syncs == 1


def test_fints_empty_list_is_not_complete(bank):
    memory = {}
    FinTS(LOGIN, memory).fetch(LONG_AGO)
    for code in ("0020", "3010", "9210"):
        bank.bookings, bank.code = "", code
        found = FinTS(LOGIN, memory).fetch(LONG_AGO)
        assert found.statements[0].rows == [] and found.statements[0].since is None
        assert found.statements[0].balance == Decimal("1234.5")
        assert "did not send all transactions" in found.note


def test_fints_new_account_without_bookings(bank):
    bank.bookings, bank.code = "", "3010"
    assert FinTS(LOGIN, {}).fetch(LONG_AGO).statements[0].since == ago(60)
    bank.code = "0020"  # no bookings, and the bank does not say so either
    assert FinTS(LOGIN, {}).fetch(LONG_AGO).statements[0].since is None


@pytest.mark.parametrize("step", ["HKIDN", "HKSPA", "HKSAL", "HKKAZ"])
def test_fints_goes_on_after_a_typed_tan(bank, step):
    plain = FinTS(LOGIN, {}).fetch(LONG_AGO)
    memory = {}
    bank.tan_for, bank.seen = {step}, []
    with pytest.raises(NeedsYou) as need:
        FinTS(LOGIN, memory).fetch(LONG_AGO)
    assert need.value.kind == "code" and "Look at your phone" in need.value.question
    assert b"12345" not in b"".join(b64decode(v) for v in re.findall(r'"([\w+/=]{40,})"', json.dumps(memory)))
    assert "12345" not in json.dumps(memory)
    memory, logins = kept(memory), bank.logins
    with pytest.raises(NeedsYou):  # the clock does not ask the bank again
        FinTS(LOGIN, memory).fetch(LONG_AGO)
    assert bank.logins == logins
    assert FinTS(LOGIN, memory).fetch(LONG_AGO, "4711") == plain
    assert bank.logins == logins and bank.tans == ["4711"]  # the same dialog
    assert bank.seen.count("HKSAL") == bank.seen.count("HKKAZ") == 1
    assert "tan" not in memory


def test_fints_one_tan_for_each_account(bank):
    bank.numbers, bank.tan_for, bank.each = [*bank.numbers, (OTHER, "202051")], {"HKKAZ"}, True
    memory, answer = {}, None
    for _ in range(2):
        with pytest.raises(NeedsYou):
            FinTS(LOGIN, memory).fetch(LONG_AGO, answer)
        memory, answer = kept(memory), "4711"
    found = FinTS(LOGIN, memory).fetch(LONG_AGO, answer)
    assert [(s.key, len(s.rows)) for s in found.statements] == [(IBAN, 4), (OTHER, 4)]
    assert bank.logins == 2 and bank.seen.count("HKKAZ") == 2  # one login was for the parameters


@pytest.mark.parametrize("step", ["HKIDN", "HKKAZ"])
def test_fints_waits_for_an_approval_in_the_app(bank, step):
    memory = {}
    bank.tan_for, bank.decoupled, bank.approved = {step}, True, False
    with pytest.raises(NeedsYou) as need:
        FinTS(LOGIN, memory).fetch(LONG_AGO)
    assert need.value.kind == "confirm"
    memory = kept(memory)
    with pytest.raises(NeedsYou) as need:
        FinTS(LOGIN, memory).fetch(LONG_AGO, "")
    assert "not received your approval" in need.value.question
    bank.approved = True
    memory = kept(memory)
    assert len(FinTS(LOGIN, memory).fetch(LONG_AGO, "").statements[0].rows) == 4


def test_fints_late_or_wrong_tan(bank):
    memory = {}
    bank.tan_for = {"HKIDN"}
    with pytest.raises(NeedsYou):
        FinTS(LOGIN, memory).fetch(LONG_AGO)
    with pytest.raises(Failed, match="TAN or approval was rejected"):
        FinTS(LOGIN, memory).fetch(LONG_AGO, "1")
    assert "tan" not in memory and "refused" not in memory
    with pytest.raises(NeedsYou):
        FinTS(LOGIN, memory).fetch(LONG_AGO)
    memory["tan"]["at"] -= 3600
    logins = bank.logins
    with pytest.raises(NeedsYou):  # that dialog is closed: a new one, a new TAN
        FinTS(LOGIN, memory).fetch(LONG_AGO, "4711")
    assert bank.logins == logins + 1 and bank.tans == ["1"]


def test_fints_wrong_pin_is_sent_once(bank):
    memory, wrong = {}, {**LOGIN, "pin": "99999"}
    for _ in range(3):
        with pytest.raises(Failed, match="rejected the user name or PIN") as error:
            FinTS(wrong, memory).fetch(LONG_AGO)
        assert "99999" not in str(error.value) + json.dumps(memory)
        memory = kept(memory)
    with pytest.raises(Failed):
        FinTS(wrong, memory).fetch(LONG_AGO, "")
    assert bank.logins == 1
    assert FinTS(LOGIN, memory).fetch(LONG_AGO).statements
    assert "refused" not in memory


def test_fints_wrong_pin_with_a_known_client(bank):
    memory = {}
    FinTS(LOGIN, memory).fetch(LONG_AGO)
    bank.pin, logins = "54321", bank.logins
    for _ in range(3):
        with pytest.raises(Failed, match="rejected the user name or PIN"):
            FinTS(LOGIN, memory).fetch(LONG_AGO)
    assert bank.logins == logins + 1


def test_fints_locked_access_waits_for_the_user(bank):
    memory = {}
    bank.pin, bank.bad_pin_code = "54321", "3938"
    for _ in range(2):
        with pytest.raises(NeedsYou, match="locked this access"):
            FinTS(LOGIN, memory).fetch(LONG_AGO)
    assert bank.logins == 1
    bank.pin = "12345"
    assert FinTS(LOGIN, memory).fetch(LONG_AGO, "").statements


def test_fints_methods_and_devices(bank):
    with pytest.raises(Failed, match=r"TAN method 911 is not available.*922 \(pushTAN\), 923 \(smsTAN\)"):
        FinTS({**LOGIN, "method": "911"}, {}).fetch(LONG_AGO)
    assert FinTS({**LOGIN, "method": ""}, {}).fetch(LONG_AGO).statements  # the first method, the only device
    bank.media = 2
    with pytest.raises(Failed, match="Phone 1, Phone 2"):
        FinTS({**LOGIN, "method": "922"}, {}).fetch(LONG_AGO)
    assert FinTS({**LOGIN, "method": "922", "medium": "Phone 2"}, {}).fetch(LONG_AGO).statements


def test_fints_failures_are_plain(bank):
    memory = {}
    FinTS(LOGIN, memory).fetch(LONG_AGO)
    bank.down = True
    with pytest.raises(Failed) as error:
        FinTS(LOGIN, memory).fetch(LONG_AGO)
    assert str(error.value) == "The bank's server could not be reached."
    assert "client" in memory and "refused" not in memory
    with pytest.raises(Failed, match="https"):
        FinTS({**LOGIN, "url": "http://bank.example"}, {}).fetch(LONG_AGO)
    with pytest.raises(Failed, match="8 digits"):
        FinTS({**LOGIN, "bank": "1"}, {}).fetch(LONG_AGO)


# --- Enable Banking --------------------------------------------------------

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption()).decode()
APPLICATION = {"application": "app-1", "key": PEM, "country": "de", "bank": "example bank", "psu": "personal",
               "redirect_url": "https://fuffies.example/connect"}


def entry(day, amount, side, status="BOOK", **more):
    return {"transaction_amount": {"amount": amount, "currency": "EUR"}, "credit_debit_indicator": side,
            "status": status, "booking_date": day.isoformat() if status == "BOOK" else None,
            "value_date": day.isoformat(), **more}


class Api:
    def __init__(self):
        self.calls, self.fail, self.valid, self.stuck = [], {}, timedelta(days=90), False
        self.accounts = [{"uid": "u-1", "account_id": {"iban": IBAN}, "product": "Giro", "currency": "EUR",
                          "name": "Jane Doe", "identification_hash": "h1"}]
        self.pages = {"u-1": [[
            entry(ago(9), "12.50", "DBIT", entry_reference="r1", creditor={"name": "Bookshop"},
                  debtor={"name": "Jane Doe"}, creditor_account={"iban": OTHER},
                  remittance_information=["EREF+1", "SVWZ+Books"]),
            entry(ago(8), "1000.00", "CRDT", entry_reference="r2", debtor={"name": "Employer"},
                  creditor={"name": "Jane Doe"}, remittance_information=["Pay"])], [
            entry(ago(8), "1000.00", "CRDT", entry_reference="r2", debtor={"name": "Employer"},
                  creditor={"name": "Jane Doe"}, remittance_information=["Pay"]),
            entry(ago(1), "3.00", "DBIT", "PDNG", entry_reference="p1", debtor={"name": "Jane Doe"}),
            entry(ago(1), "9.00", "DBIT", "RJCT")]]}
        self.balances = [
            {"balance_type": "ITAV", "balance_amount": {"amount": "5000", "currency": "EUR"}},
            {"balance_type": "CLBD", "balance_amount": {"amount": "987.50", "currency": "EUR"},
             "reference_date": ago(1).isoformat()}]

    def __call__(self, request):
        import jwt
        token = request.headers["authorization"].removeprefix("Bearer ")
        jwt.decode(token, KEY.public_key(), algorithms=["RS256"], audience="api.enablebanking.com",
                   issuer="enablebanking.com")
        assert jwt.get_unverified_header(token)["kid"] == "app-1" and request.url.host == "api.enablebanking.com"
        path, query = request.url.path, request.url.params
        self.calls.append(path)
        for part, (status, error) in self.fail.items():
            if part in path:
                return httpx.Response(status, json={"code": status, "error": error, "message": "secret text"})
        if path == "/aspsps":
            assert query["country"] == "DE"
            return httpx.Response(200, json={"aspsps": [
                {"name": "Example Bank", "maximum_consent_validity": 90 * 86400}, {"name": "Example Bank Business"}]})
        if path == "/auth":
            self.asked = json.loads(request.content)
            return httpx.Response(200, json={"url": f"https://bank.example/consent/{len(self.calls)}"})
        if path == "/sessions":
            assert json.loads(request.content) == {"code": "good"}
            return httpx.Response(200, json={"session_id": "s1", "accounts": self.accounts, "access": {
                "valid_until": (datetime.now(UTC) + self.valid).isoformat()}})
        _, _, uid, what = path.split("/")
        if what == "details":
            return httpx.Response(200, json={"account_id": {"iban": IBAN}, "product": "Giro"})
        if what == "balances":
            return httpx.Response(200, json={"balances": self.balances})
        assert query["date_from"] == WINDOW.isoformat()
        if self.stuck:
            return httpx.Response(200, json={"transactions": [], "continuation_key": "1"})
        page, pages = int(query.get("continuation_key", 0)), self.pages.get(uid, [[]])
        return httpx.Response(200, json={"transactions": pages[page], "continuation_key":
                                         str(page + 1) if page + 1 < len(pages) else None})


@pytest.fixture
def api(monkeypatch):
    api, real = Api(), httpx.Client
    monkeypatch.setattr(enablebanking.httpx, "Client",
                        lambda **kw: real(transport=httpx.MockTransport(api), **kw))
    return api


def consent(api, memory, config=APPLICATION):
    with pytest.raises(NeedsYou) as need:
        EnableBanking(config, memory).fetch(LONG_AGO)
    assert need.value.kind == "link" and need.value.link.startswith("https://bank.example/")
    return EnableBanking(config, memory).fetch(LONG_AGO, f"?code=good&state={api.asked['state']}")


def test_enablebanking_reads_bookings_and_balance(api):
    memory = {}
    found = consent(api, memory)
    assert api.asked["aspsp"] == {"name": "Example Bank", "country": "DE"}
    assert api.asked["redirect_url"] == APPLICATION["redirect_url"]
    until = datetime.fromisoformat(api.asked["access"]["valid_until"])
    assert timedelta(days=89) < until - datetime.now(UTC) < timedelta(days=90)
    [s] = found.statements
    assert (s.key, s.name, s.since) == (IBAN, "Giro 3000", WINDOW)
    assert (s.balance, s.balance_day) == (Decimal("987.50"), ago(1))  # not the available one
    assert [(r.day, r.amount, r.payee, r.note, r.ref, r.iban, r.pending) for r in s.rows] == [
        (ago(9), Decimal("-12.50"), "Bookshop", "Books", "r1", OTHER, False),
        (ago(8), Decimal("1000.00"), "Employer", "Pay", "r2", "", False),  # once, though two pages have it
        (ago(1), Decimal("-3.00"), "", "", "", "", True)]
    assert found.note == ""
    calls = len(api.calls)
    memory = kept(memory)
    assert "PRIVATE KEY" not in json.dumps(memory)
    assert EnableBanking(APPLICATION, memory).fetch(LONG_AGO) == found
    assert api.calls[calls:] == ["/accounts/u-1/transactions"] * 2 + ["/accounts/u-1/balances"]


def test_enablebanking_refuses_a_wrong_state(api):
    memory = {}
    for answer in ("code=good&state=x", "code=good"):
        with pytest.raises(Failed, match="does not match the request"):
            EnableBanking(APPLICATION, memory).fetch(LONG_AGO, answer)
    with pytest.raises(NeedsYou) as first:
        EnableBanking(APPLICATION, memory).fetch(LONG_AGO)
    with pytest.raises(NeedsYou) as second:  # the same link while it is fresh
        EnableBanking(APPLICATION, memory).fetch(LONG_AGO)
    assert first.value.link == second.value.link and api.calls.count("/auth") == 1
    with pytest.raises(Failed, match="does not match the request"):
        EnableBanking(APPLICATION, memory).fetch(LONG_AGO, "code=good&state=x")
    assert "/sessions" not in api.calls and "session" not in memory
    # The real answer still counts, as a whole address too.
    assert EnableBanking(APPLICATION, memory).fetch(
        LONG_AGO, f"https://fuffies.example/connect?state={api.asked['state']}&code=good").statements


def test_enablebanking_no_consent(api):
    memory = {}
    with pytest.raises(NeedsYou):
        EnableBanking(APPLICATION, memory).fetch(LONG_AGO)
    with pytest.raises(Failed, match="did not give your consent"):
        EnableBanking(APPLICATION, memory).fetch(LONG_AGO, f"error=access_denied&state={api.asked['state']}")
    with pytest.raises(NeedsYou):
        EnableBanking(APPLICATION, memory).fetch(LONG_AGO)
    assert api.calls.count("/auth") == 2


def test_enablebanking_consent_runs_out(api):
    api.valid, memory = timedelta(days=10), {}
    until = datetime.now(UTC) + api.valid
    assert consent(api, memory).note == f"example bank needs a new consent by {until.day} {until:%B %Y}."
    memory["session"]["until"] = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    with pytest.raises(NeedsYou):
        EnableBanking(APPLICATION, memory).fetch(LONG_AGO)


@pytest.mark.parametrize("answer", [(401, "EXPIRED_SESSION"), (403, "CLOSED_SESSION"), (404, None)])
def test_enablebanking_consent_taken_back(api, answer):
    memory = {}
    consent(api, memory)
    api.fail = {"/transactions": answer}
    with pytest.raises(NeedsYou) as need:
        EnableBanking(APPLICATION, memory).fetch(LONG_AGO)
    assert need.value.kind == "link" and "session" not in memory


def test_enablebanking_failures_are_plain(api):
    memory = {}
    consent(api, memory)
    api.fail = {"/transactions": (429, "ASPSP_RATE_LIMIT_EXCEEDED")}
    with pytest.raises(Failed, match="daily limit") as error:
        EnableBanking(APPLICATION, memory).fetch(LONG_AGO)
    assert "secret" not in str(error.value) and "session" in memory
    api.fail = {"/transactions": (401, "UNAUTHORIZED")}
    with pytest.raises(Failed, match="application ID or the private key"):
        EnableBanking(APPLICATION, memory).fetch(LONG_AGO)
    api.fail = {"/balances": (429, None)}
    found = EnableBanking(APPLICATION, memory).fetch(LONG_AGO)
    assert found.statements[0].since == WINDOW and found.statements[0].balance is None and "Giro" in found.note
    with pytest.raises(Failed, match="private key is not valid"):
        EnableBanking({**APPLICATION, "key": "nonsense"}, {}).fetch(LONG_AGO)
    with pytest.raises(Failed, match="Did you mean Example Bank, Example Bank Business"):
        EnableBanking({**APPLICATION, "bank": "Example"}, {}).fetch(LONG_AGO)


def test_settings_are_checked_before_they_are_stored():
    FinTS(LOGIN, {}).check()
    EnableBanking(APPLICATION, {}).check()
    with pytest.raises(Failed, match="Product ID is missing"):
        FinTS({**LOGIN, "product": ""}, {}).check()
    with pytest.raises(Failed, match="Bank is missing"):
        EnableBanking({**APPLICATION, "bank": " "}, {}).check()


def test_enablebanking_key_without_line_breaks(api):
    assert consent(api, {}, {**APPLICATION, "key": PEM.replace("\n", " ")}).statements


def test_enablebanking_old_data_is_not_complete(api):
    memory = {}
    consent(api, memory)
    api.pages["u-1"] = [api.pages["u-1"][0][:1]]
    api.balances[1]["reference_date"] = ago(4).isoformat()
    found = EnableBanking(APPLICATION, memory).fetch(LONG_AGO)
    [s] = found.statements
    assert (len(s.rows), s.since, s.balance) == (1, None, None) and "did not send all" in found.note
    api.pages["u-1"] = [[]]
    assert EnableBanking(APPLICATION, memory).fetch(LONG_AGO).statements[0].since is None


def test_enablebanking_several_accounts(api):
    api.accounts = [
        {"uid": "u-1", "account_id": {"iban": IBAN}, "product": "Giro", "currency": "EUR"},
        {"uid": "u-2", "account_id": {"iban": IBAN}, "product": "Giro", "currency": "USD"},
        {"uid": "u-3", "account_id": None, "identification_hash": "h3", "product": "Card", "currency": "EUR"}]
    api.fail = {"/details": (400, None), "u-3/transactions": (429, None)}
    found = consent(api, {})
    assert [s.key for s in found.statements] == [IBAN, f"{IBAN} USD"]
    assert "Card is missing" in found.note


def test_enablebanking_rows_that_cannot_be_read(api):
    api.pages["u-1"] = [[
        entry(ago(3), "1.00", None), entry(ago(3), "-2.00", None),
        entry(ago(2), "4.00", "DBIT", entry_reference="same"), entry(ago(1), "5.00", "DBIT", entry_reference="same")]]
    [s] = consent(api, {}).statements
    assert [(r.amount, r.ref) for r in s.rows] == [(Decimal("-2.00"), ""), (Decimal("-4.00"), ""),
                                                  (Decimal("-5.00"), "")]
    assert s.since is None


def test_enablebanking_endless_pages(api):
    memory = {}
    consent(api, memory)
    api.stuck = True
    assert EnableBanking(APPLICATION, memory).fetch(LONG_AGO).statements[0].since is None


def test_consent_and_its_renewal_in_the_app(api, tmp_path, monkeypatch):
    ledger = tmp_path / "main.beancount"
    ledger.write_text('option "operating_currency" "EUR"\n2020-01-01 open Assets:Bank:Checking\n')
    monkeypatch.setenv("FUFFIES_HOSTS", "testserver")
    monkeypatch.setattr(Api, "__call__", loosely(Api.__call__))
    app = create_app(ledger, database=tmp_path / "db.sqlite")
    with TestClient(app, base_url="https://testserver", headers={"Origin": "https://testserver"}) as client:
        client.cookies.set(SESSION, app.state.data.store.open_session("Robin"))
        config = {k: v for k, v in APPLICATION.items() if k != "redirect_url"}
        made = client.post("/api/v1/sources", json={"kind": "enablebanking", "config": config})
        number = made.json()["id"]

        def until(right):
            for _ in range(100):
                [source] = [s for s in client.get("/api/v1/sources").json()["sources"] if s["id"] == number]
                if right(source) and not source["busy"]:
                    return source
                time.sleep(.05)
            raise AssertionError(source)

        def come_back():
            query = f"code=good&state={api.asked['state']}"
            assert client.post("/api/v1/sources/link", json={"query": query}).status_code == 202

        source = until(lambda s: s["state"] == "asks")
        assert source["question"]["kind"] == "link" and not source["renews"]
        assert api.asked["redirect_url"] == "https://testserver/connect"
        assert client.post("/api/v1/sources/link", json={"query": "code=good&state=x"}).status_code == 404
        come_back()
        source = until(lambda s: s["state"] == "ok")
        assert source["renews"] and source["streams"][0]["key"] == IBAN
        assert "PRIVATE KEY" not in json.dumps(source)
        client.post(f"/api/v1/sources/{number}/run", json={"renew": True})
        until(lambda s: s["state"] == "asks" and not s["renews"])
        come_back()
        assert until(lambda s: s["state"] == "ok")["renews"]


def loosely(call):
    """The app asks for more days than the other tests."""
    def answer(self, request):
        if "date_from" in request.url.params:
            request = httpx.Request(request.method, request.url.copy_set_param("date_from", WINDOW.isoformat()),
                                    headers=request.headers)
        return call(self, request)
    return answer
