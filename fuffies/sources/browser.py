"""Statements from a bank's web site, fetched with a browser of a browser-daemon.

https://github.com/pschmitt/browser-daemon runs the browsers and keeps their
profiles. Fuffies needs nothing but HTTP: browser.js goes there as a run with the
bank's recipe (recipes.py), signs in, and downloads the export the bank offers
its customers. The file is read like any other statement.

- The user name, password and codes travel in the run's `args` only, which
  browser-daemon does not log. No text of a page or a run is shown or stored.
- The profile keeps the bank's cookies, so an approval is rarely needed. When one
  is, or a bot check comes up, a person takes over in the live view.
- What a bank has refused is not sent again until the user changes it.
- With a proxy set, no page is opened unless the session itself says it uses it.
"""

import hashlib
import hmac
import re
import secrets
import time
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

from ..documents import LARGEST, Shelf
from . import Busy, Failed, Field, Found, NeedsYou, Source
from .recipes import RECIPES

SCRIPT = (Path(__file__).parent / "browser.js").read_text()
RUN = 480  # seconds one run may take
IDLE = 30  # minutes the browser stays open, also for a person who takes over
AGAIN = 100  # days before today that every export covers again, for late and corrected bookings
NAME = re.compile(r"[\w.-]{1,60}")


class Gone(Exception):  # noqa: N818
    """The tab or browser that waited for the user is not there any more."""


class Browser(Source):
    kind = "browser"
    title = "Bank website (browser-daemon)"
    about = ("Signs in to your bank's website once a day through your browser-daemon and downloads the "
             "transactions. For banks without another connection.")
    every = 1440
    rare = True
    address = ("url", "bank")
    fields = (
        Field("bank", "Bank", kind="choice", choices=tuple((k, r.title) for k, r in RECIPES.items())),
        Field("user", "User name", hint="Your email for PayPal, your phone number for Trade Republic."),
        Field("password", "Password or PIN", kind="secret"),
        Field("url", "browser-daemon address", hint="For example https://browser.example.com"),
        Field("secret", "Access token", kind="secret", hint="A token from browser-daemon that is limited to this "
              "bank. The cluster secret also works, but gives access to all browsers there."),
        Field("profile", "Profile", needed=False, hint="Created if it does not exist. Default: fuffies- and the bank."),
        Field("proxy", "Proxy", needed=False, hint="ID of a proxy set up in browser-daemon. The bank is then only "
                                                   "opened through it."),
    )
    transport = None  # for the tests
    patience = 60  # seconds a finished download may take to show up

    def check(self):
        if self.config.get("bank") not in RECIPES:
            raise Failed("Choose a bank.")
        url = urlsplit(self.config.get("url") or "")
        if url.scheme not in ("http", "https") or not url.hostname:
            raise Failed("The browser-daemon address is missing or not a valid URL.")
        if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise Failed("The bank password goes to browser-daemon, so its address must start with https://.")
        for name in ("profile", "proxy"):
            text = self.config.get(name) or ""
            if text and not NAME.fullmatch(text.replace(":", "")):
                raise Failed(f"That {name} is not a valid name.")

    def fetch(self, since: date, answer: str | None = None) -> Found:
        self.check()
        self._check_refused()
        whose = hashlib.sha256(f"{self.config['bank']}\0{self.config['user']}".encode()).hexdigest()[:16]
        if self.memory.get("whose", whose) != whose:
            self.memory.clear()  # another account: nothing of the old one counts
        self.memory["whose"] = whose
        recipe = RECIPES[self.config["bank"]]
        waits = self.memory.get("waits")
        if waits and (answer is None or waits["needs"] == "code" and not answer.strip()):
            raise question(recipe, waits)  # a run by the clock must not send one approval after the other
        self.memory.pop("waits", None)
        start = self._start(since, recipe)
        with httpx.Client(base_url=self.config["url"].strip().rstrip("/"), timeout=60, transport=self.transport,
                          headers={"X-Browser-Cluster-Secret": self.config["secret"]}) as client:
            daemon = Daemon(client, self.config.get("proxy") or "")
            if waits:
                try:
                    return self._visit(daemon, waits, recipe, start, answer.strip())
                except Gone:
                    pass  # begin anew, the bank asks again
            place = daemon.open(self.config.get("profile") or f"fuffies-{self.config['bank']}")
            try:
                return self._visit(daemon, place, recipe, start)
            except Gone:
                raise Busy("The browser was closed during the update. Fuffies will try again soon.") from None

    def _visit(self, daemon, place, recipe, start, code=None):
        """One run in this browser and what comes of it. The browser only stays open for a person."""
        try:
            out = daemon.run(place, self._args(recipe, start, code), tab=place.get("page"))
            result = out.get("result") or {}
            if result.get("needs") == "code" and not result.get("wrong") and callable(self.config.get("code")):
                # The vault has it. Once only: a code that was refused is for a person to look at.
                place = {**place, "page": out.get("page") or ""}
                out = daemon.run(place, self._args(recipe, start, self.config["code"]()), tab=place["page"])
                result = out.get("result") or {}
            if result.get("refused"):
                raise self._refused(recipe)
            if result.get("needs"):
                self.memory["waits"] = {**place, "page": out.get("page") or "", "needs": result["needs"],
                                        "wrong": bool(result.get("wrong"))}
                raise question(recipe, self.memory["waits"])
            if not isinstance(result.get("file"), str):
                raise trouble(recipe, out.get("error"), out.get("timed_out"))
            content = daemon.download(place, self.patience)
        finally:
            if place["ours"] and "waits" not in self.memory:
                daemon.close(place)
        return self._read(recipe, result["file"], content, start)

    def _args(self, recipe, start, code=None):
        return {"recipe": recipe.page, "user": self.config["user"], "password": self.config["password"],
                "code": code or "", "resumed": code is not None, "since": start.isoformat(),
                "until": date.today().isoformat()}

    # --- the export --------------------------------------------------------

    def _start(self, since, recipe):
        """The first day to ask for: far back the first time, then always from the start of a month."""
        today = date.today()
        first = max(since, today - timedelta(days=recipe.longest))
        return max(first, (today - timedelta(days=AGAIN)).replace(day=1)) if self.memory.get("exports") else first

    def _read(self, recipe, name, content, start):
        shelf, digest = Shelf(self.memory), Shelf.digest(content)
        exports = self.memory.setdefault("exports", {})
        if digest not in shelf.kept:
            said = shelf.add(digest, name, content, None)
            if said and not shelf.kept[digest]["statements"]:
                del shelf.kept[digest]
                raise Failed(f"{recipe.title} returned a file that Fuffies cannot read: {said}")
        days = [row[0] for s in shelf.kept[digest]["statements"] for row in s["rows"]]
        if days and min(days) < (start - timedelta(days=3)).isoformat():
            del shelf.kept[digest]
            raise Failed(f"{recipe.title} returned an export for another period. It was not used.")
        # A newer export from the same day on has all of the older one.
        old = exports.get(start.isoformat())
        exports[start.isoformat()] = digest
        if old and old not in exports.values():
            shelf.kept.pop(old, None)
        found = shelf.statements()
        for n, s in enumerate(found):
            if s.key.startswith("file:"):  # the file does not say whose it is
                extra = "" if s.currency == "EUR" else s.currency
                found[n] = replace(s, key=":".join(filter(None, (self.config["bank"], extra))),
                                   name=f"{recipe.title} {extra}".strip())
        return Found(statements=found, note="" if found else f"{recipe.title} has no transactions in this period.")

    # --- a refused password ------------------------------------------------

    def _digest(self, salt):
        text = "\0".join(str(self.config[k]) for k in ("bank", "user", "password"))
        return hashlib.scrypt(text.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()

    def _check_refused(self):
        old = self.memory.get("refused")
        if old and hmac.compare_digest(old["digest"], self._digest(old["salt"])):
            raise refusal(RECIPES[self.config["bank"]])
        self.memory.pop("refused", None)

    def _refused(self, recipe):
        salt = secrets.token_hex(16)
        self.memory["refused"] = {"salt": salt, "digest": self._digest(salt)}
        return refusal(recipe)


class Daemon:
    """The few requests of browser-daemon's API that are needed here."""

    def __init__(self, client, proxy):
        self.client, self.proxy, self.local = client, proxy, None

    def ask(self, method, path, node="", fine=(), **more):
        if node:
            path = f"/peers/{quote(node, safe='')}{path}"
        try:
            answer = self.client.request(method, f"/api{path}", **more)
        except httpx.HTTPError:
            raise Failed("browser-daemon is not responding.") from None
        if answer.status_code == 401:
            raise Failed("browser-daemon rejected the access token.")
        if answer.status_code == 403 and 403 not in fine:
            raise Failed("The access token does not allow this profile or proxy. Nothing was opened at the bank.")
        if answer.status_code == 501:
            raise Failed("Runs are not enabled in browser-daemon. Enable them there first.")
        if answer.status_code == 503:
            raise Busy("browser-daemon has no free browser at the moment. Fuffies will try again soon.")
        if answer.status_code >= 300 and answer.status_code not in fine:
            raise Failed(f"browser-daemon returned an error ({answer.status_code}).")
        return answer

    def json(self, *args, **more):
        try:
            return self.ask(*args, **more).json()
        except ValueError:
            raise Failed("Unexpected response from browser-daemon.") from None

    def open(self, profile):
        """The profile's browser: {node, at, session, ours: it was not running}. Nothing is opened in it yet."""
        mesh = self.mesh(profile)
        found = [p for p in mesh.get("profiles", ()) if p.get("name") == profile]
        # Of several copies the one that runs, else the one used last.
        old = max(found, key=lambda p: (bool(p.get("session_id")), p.get("modified_at_secs") or 0), default=None)
        node = "" if old is None or old.get("is_local") else old["node_name"]
        at = old["node_url"] if old else (mesh.get("local_node") or {}).get("url") or ""
        route = {"proxy": self.proxy} if self.proxy else {}
        if old is None:
            made = self.ask("POST", "/profiles", fine=(400,),
                            json={"name": profile, "engine": "chromium", "record": False, **route})
        elif self.proxy and old.get("proxy") != self.proxy:  # also for whoever opens the profile by hand
            made = self.ask("PATCH", f"/profiles/{quote(profile, safe='')}", node, fine=(400,), json=route)
        else:
            made = None
        if made is not None and made.status_code == 400:
            raise self.no_route() if self.proxy else Failed("browser-daemon rejected the profile.")
        answer = self.ask("POST", "/sessions", node, fine=(400,), json={
            "profile": profile, "name": "Fuffies", "persistent": True, "record": False, "default_tabs": False,
            "idle_timeout_minutes": IDLE, **route})
        if answer.status_code == 400:
            raise self.no_route() if self.proxy else Failed("browser-daemon could not start the browser.")
        try:
            session = str(answer.json()["id"])
        except (ValueError, KeyError, TypeError):
            raise Failed("Unexpected response from browser-daemon.") from None
        return {"node": node, "at": at, "session": session, "ours": not (old and old.get("session_id"))}

    def mesh(self, profile):
        """The profiles there are. A limited token only sees its own, on the node it is for."""
        answer = self.ask("GET", "/mesh/overview", fine=(403,))
        limited = answer.status_code == 403
        if limited:
            answer = self.ask("GET", f"/profiles/{quote(profile, safe='')}", fine=(404,))
        try:
            found = answer.json()
        except ValueError:
            raise Failed("Unexpected response from browser-daemon.") from None
        if not limited:
            return found
        here = str(self.client.base_url)
        own = [] if answer.status_code == 404 else [{**found, "is_local": True, "node_url": here}]
        return {"local_node": {"url": here}, "profiles": own}

    def close(self, place):
        try:
            self.ask("DELETE", f"/sessions/{quote(place['session'], safe='')}", place["node"], fine=(404,))
        except Failed:
            pass  # it ends by itself after a while

    def no_route(self):
        return Failed(f"browser-daemon does not use the proxy “{self.proxy}” for this browser. "
                      "Nothing was opened at the bank.")

    def run(self, place, args, tab=None):
        """One run of browser.js. The answer has `result`, or `error`."""
        session = quote(place["session"], safe="")
        if self.proxy:
            # What the browser really uses counts, not what was asked for: it may have been open already.
            state = self.ask("GET", f"/sessions/{session}", place["node"], fine=(404,))
            if state.status_code == 404:
                raise Gone
            try:
                used = state.json()["session"].get("proxy")
            except (ValueError, KeyError, TypeError, AttributeError):
                used = None
            if used != self.proxy:
                raise self.no_route()
        answer = self.ask("POST", "/run", place["node"], fine=(403, 404, 409, 422, 504), timeout=RUN + 45, json={
            "session_id": place["session"], **({"tab": tab} if tab else {}), "keep_open": True, "client": "Fuffies",
            "script": SCRIPT, "args": args, "timeout_seconds": RUN, "action_timeout_seconds": 20,
            "screenshot_on_error": False})
        if answer.status_code == 404:
            raise Gone
        if answer.status_code == 403:
            raise Failed("The access token does not allow the script of this version of Fuffies. "
                         "Add its checksum in browser-daemon.")
        if answer.status_code == 409:
            raise self.no_route() if self.proxy else Failed(
                "The access token requires a proxy that the open browser does not use. Nothing was opened at the bank.")
        try:
            out = dict(answer.json())
        except (ValueError, TypeError):
            raise Failed("Unexpected response from browser-daemon.") from None
        if re.fullmatch(r"tab \S* not found in the session", str(out.get("error") or "")):
            raise Gone
        if out.get("error") and self.ask("GET", f"/sessions/{session}", place["node"],
                                         fine=(404,)).status_code == 404:
            raise Gone  # the browser had to make room for somebody else, or was closed
        return out

    def download(self, place, patience):
        """The file the run has just downloaded. It does not stay there."""
        path = f"/sessions/{quote(place['session'], safe='')}/downloads"
        end = time.monotonic() + patience
        while True:
            answer = self.ask("GET", path, place["node"], fine=(404,))
            if answer.status_code == 404:
                raise Gone
            files = answer.json()
            newest = files[0] if isinstance(files, list) and files else {}
            if newest.get("state") == "completed":
                break
            if time.monotonic() > end:
                raise Failed("The download from the bank did not finish.")
            time.sleep(0.5)
        file = f"{path}/{quote(str(newest['id']), safe='')}"
        try:
            if (newest.get("received_bytes") or 0) > LARGEST:
                raise Failed("The bank's file is too large.")
            return self.ask("GET", file, place["node"]).content
        finally:
            try:
                self.ask("DELETE", file, place["node"])
            except Failed:
                pass  # it goes with the session


def refusal(recipe):
    return Failed(f"{recipe.title} rejected the user name or password. Fuffies will not try again until you "
                  "update them, because banks lock access after a few failed attempts.")


def question(recipe, waits):
    link = f"{waits['at'].rstrip('/')}/handoff/?page={quote(waits['page'], safe='')}"
    link = link if waits["page"] and link.startswith(("https://", "http://")) else None
    if waits["needs"] == "code":
        wrong = "That code was not accepted. " if waits["wrong"] else ""
        return NeedsYou(f"{wrong}Enter the code from {recipe.title}.", kind="code", link=link)
    if waits["needs"] == "approve":
        return NeedsYou(f"Approve the sign-in in the {recipe.title} app, then continue.", link=link)
    return NeedsYou(f"{recipe.title} wants to check that you are human. Open the browser, complete the check, "
                    "then continue here.", link=link)


def trouble(recipe, error, late):
    """A sentence for one of browser.js's own words. Anything else it says is not passed on."""
    word = re.fullmatch(r"fuffies:([a-z]+)(?::([\w ]+))?", str(error or ""))
    what, step = word.groups() if word else ("", None)
    if what == "step":
        return Failed(f"The {recipe.title} website has changed: “{step}” was not found.")
    return Failed({
        "user": f"{recipe.title} rejected the user name.",
        "elsewhere": f"The sign-in page was not on a {recipe.title} address, so nothing was entered.",
        "late": f"{recipe.title} has not finished the export yet. Fuffies will try again tomorrow.",
        "file": f"{recipe.title} did not provide a file.",
    }.get(what) or (f"The {recipe.title} website took too long." if late
                    else f"The {recipe.title} website did not open or has changed."))
