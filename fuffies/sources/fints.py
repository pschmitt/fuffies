"""Accounts of a German bank over FinTS, the protocol the banks offer for programs.

One login, all its SEPA accounts. Three things make this longer than it sounds:

- A bank may want a TAN at any step. The step, the open dialog and what was
  fetched so far go into `memory`, and the next `fetch` goes on from there. The
  PIN is never part of that.
- A wrong PIN is sent once. Banks lock the access after three tries.
- Some banks answer with an empty list when something is wrong on their side.
"""

import functools
import hashlib
import hmac
import logging
import re
import secrets
import time
from base64 import b64decode, b64encode
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal

from . import Failed, Field, Found, NeedsYou, Row, Source, Statement

DAYS = 89  # older bookings need a TAN each time
PATIENCE = 600  # seconds a bank keeps a dialog open while it waits for a TAN
TIMEOUT = 60
ING = "50010517"
LOCKED = "3938"
REFUSED = {LOCKED, "9340", "9910", "9930", "9931", "9942"}  # answers about the PIN or the access
NOTHING = "3010"  # "there are no entries"
ONE_STEP = "999"

IBAN_LENGTHS = {code[:2]: int(code[2:]) for code in (
    "AD24 AT20 BE16 BG22 CH21 CY28 CZ24 DE22 DK18 EE20 ES24 FI18 FR27 GB22 GI23 GR27 HR21 HU28 IE22 IS26 IT27 "
    "LI21 LT20 LU20 LV21 MC27 MT31 NL18 NO15 PL28 PT25 RO24 SE24 SI19 SK24 SM27 VA22").split()}
# The parts of a SEPA purpose text, e.g. "EREF+1234MREF+M1SVWZ+Rent May".
TAGS = "EREF|KREF|MREF|CRED|DEBT|COAM|OAMT|SVWZ|ABWA|ABWE|PURP|SQTP|ORCR|ORMR|DDAT|MDAT"
TAG = re.compile(rf"({TAGS})\+|\b({TAGS}): ?|(IBAN)\+(?=[A-Z]{{2}}\d\d)|(BIC) ?\+(?=[A-Z]{{6}})")


def clean_note(text):
    """The words of a purpose text, without the references banks pack into it."""
    parts, step = TAG.split(text or ""), TAG.groups + 1
    # split gives: the text before, then for every tag its groups (one is filled) and the text after it
    named = [(next(filter(None, parts[i:i + step - 1])), parts[i + step - 1]) for i in range(1, len(parts), step)]
    words = [value for tag, value in named if tag == "SVWZ"] or [parts[0]]
    return " ".join(" ".join(words).split())


def clean_iban(text):
    text = re.sub(r"\s", "", str(text or "")).upper()
    return text if IBAN_LENGTHS.get(text[:2]) == len(text) and re.fullmatch(r"[A-Z]{2}\d\d[A-Z0-9]+", text) else ""


def split_name(name, iban=""):
    """(name, IBAN). Some banks glue the account in front of the name."""
    name = " ".join(str(name or "").split())
    iban = clean_iban(iban)
    if iban and name.startswith(iban):
        return name[len(iban):].strip(), iban
    front = name[:IBAN_LENGTHS.get(name[:2], 0)]
    if front and len(name) > len(front) and clean_iban(front):
        return name[len(front):].strip(), iban or front
    old = re.match(r"\d{6,10}(?=[^\d\s])", name)
    return (name[old.end():].strip() if old else name), iban


def doubtful(memory, key, days, start, today=None):
    """Whether a list lacks bookings that the bank has shown before.

    `days` are those of the booked rows, `start` is the first day that was asked
    for. A list that ends earlier than the last one is believed after three days:
    the bank may have taken a booking back. An empty one is not believed at all.
    """
    today = today or date.today()
    seen, newest = memory.setdefault("newest", {}), max(days, default=None)
    known = seen.get(key)
    if known and date.fromisoformat(known["day"]) >= start and (
            newest is None or newest < date.fromisoformat(known["day"])):
        first = date.fromisoformat(known.setdefault("doubt", today.isoformat()))
        if newest is None or today - first < timedelta(days=3):
            return True
    if newest:
        seen[key] = {"day": newest.isoformat()}
    return False


class FinTS(Source):
    kind = "fints"
    title = "Bank (FinTS)"
    about = ("Bookings and balances of all accounts of one online banking login at a German bank. "
             "You need the bank's FinTS address and a product id.")
    every = 360
    fields = (
        Field("bank", "Bank code", hint="BLZ, 8 digits"),
        Field("url", "FinTS address", hint="starts with https://, your bank tells it"),
        Field("user", "User name", hint="as in online banking"),
        Field("pin", "PIN", "secret", hint="It is sent to the bank only."),
        Field("product", "Product id", hint="free, from the German Banking Industry Committee: fints.org"),
        Field("method", "TAN method", hint="its number, such as 922; empty: the first one the bank offers",
              needed=False),
        Field("medium", "TAN device", hint="its name at the bank, only if you have several", needed=False),
    )

    def fetch(self, since, answer=None):
        self.check()
        self._check_refused(answer)
        asked = self.memory.get("tan")
        if asked and answer is None:
            raise question(asked)  # a run by the clock must not send the user one request after the other
        if asked and time.time() - asked["at"] > PATIENCE:
            asked = None  # the bank has closed that dialog; start again, it asks anew
        if asked and not asked["decoupled"] and not answer.strip():
            raise question(asked)
        self.memory.pop("tan", None)
        logging.getLogger("fints").setLevel(logging.CRITICAL)  # it logs what the bank says about accounts
        talk = Talk(self.config, self.memory)
        try:
            return self._found(talk, since, asked, (answer or "").strip())
        except (Failed, NeedsYou):
            raise
        except Exception as error:
            raise self._failure(talk, error) from None

    def check(self):
        self.config = {k: v.strip() if isinstance(v, str) and k != "pin" else v for k, v in self.config.items()}
        self.config["bank"] = re.sub(r"\s", "", str(self.config.get("bank") or ""))
        if not re.fullmatch(r"\d{8}", self.config["bank"]):
            raise Failed("The bank code must have 8 digits.")
        if not str(self.config.get("url") or "").startswith("https://"):
            raise Failed("The FinTS address must start with https://.")
        for field in self.fields:
            if field.needed and not self.config.get(field.name):
                raise Failed(f"{field.label} is missing.")

    # --- a refused PIN -----------------------------------------------------

    def _digest(self, salt):
        text = "\0".join(str(self.config[k]) for k in ("bank", "url", "user", "pin"))
        return hmac.new(bytes.fromhex(salt), text.encode(), hashlib.sha256).hexdigest()

    def _check_refused(self, answer):
        """Do not log in with what the bank has refused already."""
        old = self.memory.get("refused")
        if not old:
            return
        same = hmac.compare_digest(old["digest"], self._digest(old["salt"]))
        if same and not (old["ask"] and answer is not None):
            raise refusal(old)
        del self.memory["refused"]

    def _failure(self, talk, error):
        from fints.exceptions import (
            FinTSClientPINError,
            FinTSClientTemporaryAuthError,
            FinTSConnectionError,
            FinTSSCARequiredError,
        )
        codes = talk.codes
        if isinstance(error, (FinTSClientPINError, FinTSClientTemporaryAuthError)) or REFUSED & set(codes):
            # The access may be fine and the PIN too: then a person has to do something at the bank first.
            ask = "locked" if LOCKED in codes else "ing" if self.config["bank"] == ING else ""
            salt = secrets.token_hex(16)
            self.memory["refused"] = {"salt": salt, "digest": self._digest(salt), "ask": ask}
            return refusal(self.memory["refused"])
        if isinstance(error, FinTSConnectionError):
            return Failed("The bank's server could not be reached.")
        self.memory.pop("client", None)  # perhaps the bank does not know this state any more
        if isinstance(error, FinTSSCARequiredError):
            return Failed("The bank wants a TAN for this. Enter your TAN method in the settings.")
        return Failed(f"The bank's answer could not be used ({talk.trouble() or type(error).__name__}).")

    # --- what the bank said ------------------------------------------------

    def _found(self, talk, since, asked, answer):
        with talk.dialog(asked, answer):
            accounts = talk.accounts()
            start = max(since, date.today() - timedelta(days=min(DAYS, talk.kept_days())))
            start = date.fromisoformat(talk.done.setdefault("start", start.isoformat()))
            known = {a["iban"]: a for a in talk.client.get_information()["accounts"] if a["iban"]}
            found, notes, worth = Found(), [], False
            for account in accounts:
                about = known.get(account.iban, {})
                if about and not offers(about):
                    continue  # a depot, for example
                balance, listed = talk.balance(account), talk.bookings(account, start)
                name = f"{about.get('product_name') or 'Account'} {account.iban[-4:]}"
                rows = [Row(date.fromisoformat(day), Decimal(amount), payee, note, iban=iban)
                        for day, amount, payee, note, iban in listed["rows"]]
                doubt = doubtful(self.memory, account.iban, [r.day for r in rows], start)
                complete = listed["ok"] and not doubt and bool(rows or listed["empty"])
                worth = worth or bool(rows) or complete or balance is not None
                if not complete:
                    notes.append(f"The bank did not send all bookings of {name}; that is probably its error.")
                amount, currency, day = balance or (None, about.get("currency") or "EUR", None)
                found.statements.append(Statement(
                    account.iban, name, rows, since=start if complete else None,
                    balance=None if amount is None else Decimal(amount),
                    balance_day=date.fromisoformat(day) if day else None, currency=currency))
        if not worth:
            self.memory.pop("client", None)
            codes = talk.trouble()
            raise Failed("The bank let us in, but showed no account" + (f" ({codes})." if codes else "."))
        found.note = " ".join(notes)
        return found


def offers(about):
    """Whether an account has a balance or bookings at all. Not every bank says it."""
    said = {operation.name: yes for operation, yes in about["supported_operations"].items()}
    return not any(said.values()) or any(
        said.get(name) for name in ("GET_BALANCE", "GET_TRANSACTIONS", "GET_TRANSACTIONS_XML"))


def refusal(old):
    if old["ask"] == "locked":
        return NeedsYou("The bank has locked this access. Unlock it with the bank, then go on.")
    if old["ask"] == "ing":
        return NeedsYou("ING refused the login. Sign in once on its web site, then go on. If the PIN has changed, "
                        "correct it in the settings first: after three wrong ones the bank locks the access.")
    return Failed("The bank refused the user name or the PIN. Fuffies does not try again until you correct them, "
                  "because banks lock the access after three wrong ones.")


def question(asked):
    said = f" The bank says: {asked['text']}" if asked["text"] else ""
    if asked["decoupled"]:
        early = "The bank has not seen your approval yet. " if asked.get("early") else ""
        return NeedsYou(f"{early}Approve the request in your bank's app, then go on.{said}")
    return NeedsYou(f"Enter the TAN for your bank.{said}", kind="code")


def plain_booking(data):
    """[day, amount, payee, note, iban] of a booking as the library gives it, or None."""
    amount, day = data.get("amount"), data.get("guessed_entry_date") or data.get("entry_date") or data.get("date")
    if amount is None or day is None:
        return None
    # RC takes a credit back, RD a debit. The library leaves the sign of these alone.
    left = str(data.get("status") or ("D" if amount.amount < 0 else "C")).upper() in ("D", "RC")
    value = -abs(amount.amount) if left else abs(amount.amount)
    payee, iban = split_name(data.get("applicant_name"), data.get("applicant_iban") or data.get("gvc_applicant_iban"))
    note = clean_note((data.get("purpose") or "") + (data.get("additional_purpose") or ""))
    note = note or clean_note(data.get("posting_text") or data.get("transaction_details"))
    return [date(day.year, day.month, day.day).isoformat(), str(value), payee, note, iban]


class Talk:
    """One conversation with the bank, which a TAN may cut in two.

    `done` holds every answer in a form that JSON can keep. After a TAN the same
    steps run again; what is in `done` is not asked for twice.
    """

    def __init__(self, config, memory):
        self.config, self.memory = config, memory
        self.client, self.codes, self.done = None, [], {}

    def trouble(self):
        """The bank's error numbers, for a message. They say nothing about the user."""
        return ", ".join(sorted({c for c in self.codes if c.startswith("9")}))

    # --- login -------------------------------------------------------------

    def _login(self):
        """Makes a client that knows the bank. The first time this asks the bank for its parameters.

        Returns whether it could go on from the saved state.
        """
        from fints.client import FinTS3PinTanClient
        codes = self.codes

        class Client(FinTS3PinTanClient):
            def _process_response(self, dialog, segment, response):
                codes.append(response.code)
                super()._process_response(dialog, segment, response)

        config = self.config
        whose = hashlib.sha256("\0".join(str(config.get(k) or "") for k in (
            "bank", "url", "user", "product", "method", "medium")).encode()).hexdigest()
        saved = self.memory.get("client") or {}

        def make(state=None):
            client = Client(config["bank"], config["user"], config["pin"], config["url"],
                            customer_id=config["user"], product_id=config["product"], from_data=state)
            session = client.connection.session
            session.request = functools.partial(session.request, timeout=TIMEOUT, allow_redirects=False)
            return client

        self.client = None
        if saved.get("of") == whose:
            try:
                self.client = make(b64decode(saved["state"]))
            except Exception:  # written by another version of the library
                self.client = None
        known = self.client is not None
        self.client, self.whose = self.client or make(), whose
        client = self.client
        if client.system_id == "0" or not client.get_current_tan_mechanism():
            client.fetch_tan_mechanisms()
        client._bootstrap_mode = False  # from here on "this needs a TAN" is an error
        self._choose_method()
        self._choose_medium()
        return known

    def _choose_method(self):
        client, wanted = self.client, self.config.get("method")
        offered = {k: m for k, m in client.get_tan_mechanisms().items() if k != ONE_STEP}
        if wanted and offered and wanted not in offered:
            names = ", ".join(f"{k} ({m.name})" for k, m in offered.items())
            raise Failed(f"The bank does not offer you the TAN method {wanted}. It offers: {names}.")
        if not wanted and client.get_current_tan_mechanism() == ONE_STEP:
            wanted = next((k for k, m in offered.items() if m.tan_process == "2"), None)
        if wanted:
            client.set_tan_mechanism(wanted)

    def _choose_medium(self):
        client = self.client
        if self.config.get("medium"):
            client.selected_tan_medium = self.config["medium"]
        if client.selected_tan_medium or client.get_current_tan_mechanism() not in client.get_tan_mechanisms() \
                or not client.is_tan_media_required():
            return
        names = self._media()
        if len(names) > 1:
            raise Failed(f"The bank knows several TAN devices of yours: {', '.join(names)}. "
                         "Enter one of them in the settings.")
        client.selected_tan_medium = names[0] if names else None

    def _media(self):
        """The names of the user's TAN devices.

        This needs a dialog without a TAN request, or some banks refuse it. The
        library adds the request as soon as it knows the methods, so it must not
        know them for a moment.
        """
        from fints.exceptions import FinTSClientError, FinTSConnectionError, FinTSUnsupportedOperation
        from fints.formals import TANMediaClass4, TANMediaType2
        from fints.segments.auth import HKTAB4, HKTAB5
        client, allowed = self.client, self.client.allowed_security_functions
        try:
            command = client._find_highest_supported_command(HKTAB4, HKTAB5)(
                tan_media_type=TANMediaType2.ALL, tan_media_class=str(TANMediaClass4.ALL))
            client.allowed_security_functions, client._bootstrap_mode = [], True
            with client._new_dialog(lazy_init=True) as dialog:
                answer = dialog.send(command)
            return [m.tan_medium_name for s in answer.response_segments(command, "HITAB")
                    for m in s.tan_media_list or () if m.tan_medium_name]
        except FinTSUnsupportedOperation:
            return []
        except (FinTSClientError, FinTSConnectionError):
            raise
        except Exception:
            if REFUSED & set(self.codes):
                raise
            return []  # the login works without a name at many banks
        finally:
            client.allowed_security_functions, client._bootstrap_mode = allowed, False

    # --- the dialog --------------------------------------------------------

    @contextmanager
    def dialog(self, asked=None, answer=""):
        """Opens a dialog, or goes on with the one that waits for a TAN."""
        from fints.client import NeedRetryResponse, NeedTANResponse
        from fints.message import MessageDirection
        if not self._login():
            asked = None  # the settings are different now, so the old dialog is of no use
        client, line = self.client, self.client._new_dialog()
        if asked:
            line.dialog_id = asked["dialog"]["id"]
            line.next_message_number = dict(zip(MessageDirection, asked["dialog"]["next"], strict=True))
            line.open, line.need_init = True, False
            self.done = asked["done"]
        client._standing_dialog = line
        line.__enter__()  # left open on purpose if something goes wrong: the bank closes it
        self._keep()
        if asked:
            challenge = NeedRetryResponse.from_data(b64decode(asked["challenge"]))
            challenge.decoupled = asked["decoupled"]  # the library forgets this one
            self._resume(asked["step"], challenge, answer)
        elif isinstance(client.init_tan_response, NeedTANResponse):
            self._pause(["open"], client.init_tan_response)
        yield
        try:
            line.end()
        except Exception as error:  # everything is here already
            logging.getLogger("fuffies").debug("closing the dialog: %s", type(error).__name__)
        client._standing_dialog = None
        self._keep()

    def _keep(self):
        """The client's state: with it the bank recognises this program and asks for fewer TANs."""
        state = self.client.deconstruct(including_private=True)
        self.memory["client"] = {"of": self.whose, "state": b64encode(state).decode()}

    def _pause(self, step, challenge, early=False):
        if challenge.challenge_matrix and not challenge.decoupled:
            raise Failed("The bank sent a picture to scan, which Fuffies cannot show. "
                         "Enter another TAN method in the settings, best one with an app.")
        line = self.client._standing_dialog
        text = " ".join(re.sub(r"<[^>]*>", " ", str(challenge.challenge or "")).split())[:300]
        self._keep()
        self.memory["tan"] = {
            "at": int(time.time()), "step": step, "text": text, "decoupled": bool(challenge.decoupled), "early": early,
            "challenge": b64encode(challenge.get_data()).decode(), "done": self.done,
            # The library could save the whole dialog, but with the PIN in it.
            "dialog": {"id": line.dialog_id, "next": list(line.next_message_number.values())}}
        raise question(self.memory["tan"])

    def _resume(self, step, challenge, answer):
        """Sends the TAN and takes what the waiting step gives."""
        from fints.client import NeedTANResponse
        client = self.client

        def send(*_):
            client.__dict__.pop("_send_with_possible_retry", None)
            before = len(self.codes)
            try:
                result, error = client.send_tan(challenge, answer), None
            except Exception as problem:
                result, error = None, problem
            said = set(self.codes[before:])
            if not REFUSED & said and any(c.startswith("9") for c in said):
                raise Failed("The bank did not accept the TAN or the approval, or it came too late. "
                             "The next run asks again.")
            if error:
                raise error
            return result

        if step[0] == "open":
            result = send()
            if isinstance(result, NeedTANResponse):
                self._pause(step, result, early=True)
            return
        # The step runs once more, only that its first message is the TAN and not the order.
        client._send_with_possible_retry = send
        self._step(*step, again=True)

    # --- the steps ---------------------------------------------------------

    def _step(self, name, account=None, start=None, again=False):
        """One order to the bank. The answer is kept in a plain form."""
        from fints.client import NeedTANResponse
        from fints.exceptions import FinTSClientError, FinTSConnectionError
        from fints.models import SEPAAccount
        key = f"{name} {account[0]}" if account else name
        if key in self.done:
            return self.done[key]
        before, client = len(self.codes), self.client
        given = [SEPAAccount(*account)] if account else []
        given += [date.fromisoformat(start)] if start else []
        try:
            result = getattr(client, name)(*given)
        except (FinTSClientError, FinTSConnectionError, Failed):
            raise
        except Exception:
            if REFUSED & set(self.codes):
                raise
            result = None  # this order failed, the others may work
        if isinstance(result, NeedTANResponse):
            self._pause([name, account, start], result, early=again)
        said = self.codes[before:]
        failed = result is None or any(c.startswith("9") for c in said)
        self.done[key] = getattr(self, f"_plain_{name}")(result, failed, NOTHING in said)
        return self.done[key]

    def _plain_get_sepa_accounts(self, result, failed, empty):
        if not result:  # some banks do not know this order, but list the accounts at the login
            result = [
                (a["iban"], f"XXXX{a['iban'][:2]}XXX", a["account_number"], a["subaccount_number"] or "",
                 a["bank_identifier"].bank_code)
                for a in self.client.get_information()["accounts"] if a["iban"] and a["account_number"]]
        return [[None if v is None else str(v) for v in account] for account in result if account[0]]

    def _plain_get_balance(self, result, failed, empty):
        if failed or result.amount is None:
            return None
        day = result.date
        return [str(result.amount.amount), result.amount.currency or "EUR",
                date(day.year, day.month, day.day).isoformat() if day else None]

    def _plain_get_transactions(self, result, failed, empty):
        rows = [plain_booking(t.data) for t in result or ()]
        return {"rows": [r for r in rows if r], "ok": not failed and all(rows), "empty": empty}

    def accounts(self):
        from fints.models import SEPAAccount
        return [SEPAAccount(*a) for a in self._step("get_sepa_accounts")]

    def balance(self, account):
        return self._step("get_balance", list(account))

    def bookings(self, account, start):
        return self._step("get_transactions", list(account), start.isoformat())

    def kept_days(self):
        """How long the bank keeps bookings for this protocol. It says so in its parameters."""
        for segment in self.client.bpd.find_segments("HIKAZS"):
            values = [v for v in getattr(segment, "_additional_data", ()) if isinstance(v, (list, tuple))]
            if values and str(values[-1][0]).isdigit():
                return int(values[-1][0]) or DAYS
        segment = self.client.bpd.find_segment_first("HICAZS")
        return getattr(getattr(segment, "parameter", None), "storage_duration", None) or DAYS
