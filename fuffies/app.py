"""HTTP: the API under /api/v1, the sign-in and the web app."""

import asyncio
import contextlib
import gzip
import hashlib
import json
import logging
import mimetypes
import os
import re
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from . import __version__, loans, statements
from .auth import FLOW, FLOW_SECONDS, SESSION, Auth, ingress
from .contacts import KINDS, logo_of, match_key
from .feed import Feed, Overlay, suggest
from .inbox import LARGEST, Inbox
from .ledger import Ledger
from .logos import Logos
from .openapi import document
from .pay import clean_iban, transfer
from .pdf import Unreadable, picture_of
from .pictures import LARGEST as LARGEST_PICTURE
from .pictures import square
from .runner import FILES, Runner
from .sources import Failed
from .store import SESSION_DAYS, Store
from .views import OWN_MOVE, SHARED_CATEGORY, Live, Views

log = logging.getLogger("fuffies")
MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])$")
WEB = Path(os.environ.get("FUFFIES_WEB", Path(__file__).resolve().parent.parent / "web"))
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:{logos}; "
       "connect-src 'self'; manifest-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'self'; "
       "frame-ancestors 'none'")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("application/manifest+json", ".webmanifest")


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


class State:
    """Keeps the ledger in memory and every computed answer until something changes."""

    def __init__(self, path, store, feed, logos):
        self.path, self.store, self.feed, self.logos, self.logos_seen = Path(path), store, feed, logos, 0
        self.ledger = self.views = self.stamp = None
        self.key, self.compared, self.answers, self.hints = None, None, {}, {}
        self.overlay = Overlay(Live())
        self.lock = asyncio.Lock()

    def files(self):
        known = map(Path, self.ledger.files) if self.ledger else [self.path]
        return tuple((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in sorted(known) if f.exists())

    async def refresh(self):
        """Load the ledger again when its files changed. The old one answers meanwhile."""
        stamp = await run_in_threadpool(self.files)
        if stamp != self.stamp or self.ledger is None:
            ledger = await run_in_threadpool(Ledger, self.path)
            if self.ledger is not None and (ledger.errors or not (ledger.files or not self.ledger.files)):
                log.warning("ledger has %d errors, keeping the previous one", len(ledger.errors))
            else:
                self.ledger = ledger
                log.info("ledger loaded: %d bookings", len(ledger.bookings))
            # The new ledger may include other files than the old one.
            self.stamp = await run_in_threadpool(self.files) if self.ledger is ledger else stamp

    async def current(self):
        key = (self.stamp, self.store.version, self.feed.version, date.today())
        if key != self.key:
            async with self.lock:
                if key != self.key:
                    # A category or a limit changes nothing about what the sources said.
                    compare = (self.stamp, self.feed.version, date.today())
                    if compare != self.compared:
                        self.overlay = await run_in_threadpool(self.feed.overlay, self.ledger)
                        self.compared, self.hints = compare, {}
                    self.views = await run_in_threadpool(
                        Views, self.ledger, self.store.decided(), self.overlay.live, logos=self.logos,
                        bills=await run_in_threadpool(self.feed.bills))
                    self.key, self.answers = key, {}
        if self.logos.version != self.logos_seen:  # only the icons are new, no number changed
            self.logos_seen, self.answers = self.logos.version, {}
        return self.views

    async def watch(self):
        while True:
            await asyncio.sleep(3)
            try:
                await self.refresh()
                await self.current()
            except Exception:
                log.exception("could not read the ledger")


def month_of(request, default=None):
    month = request.query_params.get("month", default)
    if month is not None and not MONTH.fullmatch(month):
        raise Problem(400, "month must look like 2026-12")
    return month


def number(request, name, default, low, high):
    try:
        given = request.query_params.get(name, default)
        return None if given is None else min(max(int(given), low), high)
    except ValueError:
        raise Problem(400, f"{name} must be a number") from None


def day_of(request, name):
    try:
        return date.fromisoformat(given) if (given := request.query_params.get(name)) else None
    except ValueError:
        raise Problem(400, f"{name} must look like 2026-12-31") from None


def sum_of(request, name):
    given = request.query_params.get(name)
    if given and not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", given):
        raise Problem(400, f"{name} must be an amount like 12.50")
    return Decimal(given) if given else None


def cached(compute, slow=False):
    """Answer from memory while nothing changed; 304 when the client has it already."""
    async def endpoint(request: Request):
        state = request.app.state.data
        views = await state.current()
        address = f"{request.url.path}?{request.url.query}"
        if address not in state.answers:
            def work():
                body = json.dumps(compute(request, views), separators=(",", ":"), ensure_ascii=False).encode()
                return body, gzip.compress(body, 5), f'"{hashlib.sha256(body).hexdigest()[:20]}"'
            answers, made = state.answers, await run_in_threadpool(work) if slow else work()
            if len(answers) > 500:
                answers.clear()
            answers[address] = made
        else:
            made = state.answers[address]
        body, packed, tag = made
        headers = {"ETag": tag, "Cache-Control": "private, no-cache", "Vary": "Accept-Encoding, Cookie"}
        if request.headers.get("if-none-match", "").removeprefix("W/") == tag:
            return Response(status_code=304, headers=headers)
        if "gzip" in request.headers.get("accept-encoding", ""):
            body, headers["Content-Encoding"] = packed, "gzip"
        return Response(body, media_type="application/json", headers=headers)
    return endpoint


def filters(request):
    q = request.query_params
    if q.get("scope") not in (None, "own", "shared"):
        raise Problem(400, "scope must be own or shared")
    return {"since": day_of(request, "since"), "until": day_of(request, "until"), "least": sum_of(request, "min"),
            "most": sum_of(request, "max"), "name": q.get("name", "")[:100], "text": q.get("q", "")[:100],
            "month": month_of(request), "category": q.get("category"),
            "account": q.get("account"), "scope": q.get("scope"), "kind": q.get("kind"),
            "contact": number(request, "contact", None, 0, 10**9), "only_open": q.get("open") == "1",
            "commented": q.get("commented") == "1"}


def get_bookings(request, views):
    return views.search(**filters(request), offset=number(request, "offset", 0, 0, 10**6),
                        limit=number(request, "limit", 60, 1, 500))


def get_trend(request, views):
    return views.trend(number(request, "count", 12, 1, 240), **filters(request))


def get_booking(request, views):
    booking = views.booking(request.path_params["id"])
    if booking is None:
        raise Problem(404, "transaction not found")
    return views.details(booking)


async def get_table(request):
    views = await request.app.state.data.current()
    text = await run_in_threadpool(lambda: views.table(**filters(request)))
    return Response(text, media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="bookings-{views.today}.csv"', "Cache-Control": "no-store"})


# --- statements ------------------------------------------------------------

def period(request):
    days = []
    for name in ("from", "to"):
        try:
            days.append(date.fromisoformat(request.query_params.get(name, "")))
        except ValueError:
            raise Problem(400, f"{name} must be a date like 2026-01-31") from None
    if days[0] > days[1]:
        raise Problem(400, "the first day is after the last one")
    return days


async def extract_of(request):
    state = request.app.state.data
    views, (since, until) = await state.current(), period(request)
    account = request.path_params["id"]
    if account not in views.account_names or views.invested(account):
        raise Problem(404, "there are no statements for this account")

    def work():
        iban = statements.iban_of(state.feed.streams(), account)
        return statements.extract(views, account, since, min(until, views.today), iban, request.scope["fuffies.user"])
    return await run_in_threadpool(work)


async def get_statements(request):
    x = await extract_of(request)
    files = await run_in_threadpool(statements.originals, request.app.state.data.feed, request.path_params["id"],
                                    x.since, x.until)
    return JSONResponse({"iban": x.iban, "transactions": len(x.lines), "opening": float(x.opening),
                         "closing": float(x.closing), "formats": list(statements.FORMATS), "files": files},
                        headers={"Cache-Control": "no-store"})


def download(name, content, kind):
    return Response(content, media_type=kind, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}", "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff"})


async def get_statement(request):
    kind = request.path_params["format"]
    if kind not in statements.FORMATS:
        raise Problem(404, "this format is not available")
    x = await extract_of(request)
    content = await run_in_threadpool(statements.make, kind, x, request.query_params.get("decimal") == ",")
    return download(f"{x.name}.{kind}", content, statements.FORMATS[kind])


async def get_original(request):
    state, runner = request.app.state.data, request.app.state.runner
    found = await run_in_threadpool(statements.original, state.feed, request.path_params["id"], runner.config_of)
    if found is None:
        raise Problem(404, "this file is not there any more")
    name, content = found
    kind = "application/pdf" if content.startswith(b"%PDF") else "application/octet-stream"
    return download(name, content, kind)


async def bill_of(request):
    found = await run_in_threadpool(request.app.state.data.feed.bill, request.path_params["id"])
    if found is None:
        raise Problem(404, "this bill is not there any more")
    return found


async def get_bill(request):
    name, content = await bill_of(request)
    return download(name if name.lower().endswith(".pdf") else f"{name}.pdf", content, "application/pdf")


async def get_bill_page(request):
    _, content = await bill_of(request)
    try:
        picture = await run_in_threadpool(picture_of, content, request.path_params["page"])
    except Unreadable:
        raise Problem(422, "this page cannot be shown") from None
    if picture is None:
        raise Problem(404, "the bill has no such page")
    return Response(picture, media_type="image/webp", headers={
        "Cache-Control": "private, max-age=600", "Vary": "Cookie", "X-Content-Type-Options": "nosniff"})


async def change_bill(request):
    state, data = request.app.state.data, await body_of(request)
    await bill_of(request)
    booking = (await state.current()).booking(data.get("booking")) if isinstance(data.get("booking"), str) else None
    if booking is None:
        raise Problem(404, "transaction not found")
    if not isinstance(data.get("fits"), bool):
        raise Problem(400, "fits must be true or false")
    for name in (await state.current()).names_of(booking):
        state.store.refuse_bill(request.path_params["id"], name, False)
    if not data["fits"]:
        state.store.refuse_bill(request.path_params["id"], booking.id, True)
    return JSONResponse((await state.current()).details(booking))


async def body_of(request):
    try:
        data = json.loads(await request.body() or b"{}")
    except ValueError:
        raise Problem(400, "the body must be JSON") from None
    if not isinstance(data, dict):
        raise Problem(400, "the body must be a JSON object")
    return data


async def patch_booking(request):
    state = request.app.state.data
    views = await state.current()
    booking = views.booking(request.path_params["id"])
    if booking is None:
        raise Problem(404, "transaction not found")
    kind = views.moved.get(booking.id, booking.kind)
    if kind not in ("expense", "income") or not booking.splits and booking.id not in views.moved:
        raise Problem(409, "this transaction cannot have a category")
    data = await body_of(request)
    category = data.get("category")
    if category == OWN_MOVE:
        if data.get("always") or len(booking.splits) > 1:
            raise Problem(400, "only a single transaction without parts can be marked as a transfer")
    elif category is not None and category not in views.ledger.categories[kind]:
        raise Problem(400, "unknown category")
    before = {}
    if data.get("always"):
        keys, old = views.rule_keys(booking), data.get("before")
        if not keys:
            raise Problem(409, "this transaction has no payee")
        old = old if isinstance(old, dict) else {}
        if any(c is not None and c not in views.ledger.categories[kind] for c in old.values()):
            raise Problem(400, "unknown category")
        rules = state.store.rules()
        with state.store.together():
            for key in keys:
                before[key] = rules.get((kind, key))
                state.store.set_rule(kind, key, old.get(key, category))
    for name in views.names_of(booking):
        state.store.choose(name, None)
    if category is not None and not data.get("always"):
        state.store.choose(booking.id, category)
    views = await state.current()
    # `before` undoes a rule for several names at once.
    return JSONResponse({**views.as_json(views.by_id[booking.id]), **({"before": before} if before else {})})


def author_of(request):
    """Tells people apart without giving away how they sign in."""
    who = request.scope["fuffies.subject"] or f"name:{request.scope['fuffies.user']}"
    return hashlib.sha256(f"comments:{who}".encode()).hexdigest()[:16]


def comment_from(data):
    text = data.get("text")
    text = re.sub(r"[^\S\n]+", " ", text.replace("\r\n", "\n")).strip() if isinstance(text, str) else ""
    if not text or len(text) > 2000:
        raise Problem(400, "a comment needs 1 to 2000 characters")
    return text


async def comments(request):
    """Writes, changes or deletes a comment. Only who wrote it can change it."""
    state, author = request.app.state.data, author_of(request)
    booking = (await state.current()).booking(request.path_params["id"])
    if booking is None:
        raise Problem(404, "transaction not found")
    if request.method == "POST":
        data = await body_of(request)
        made = data.get("at")  # of a deleted one that comes back
        made = float(made) if type(made) in (int, float) and 0 < made <= time.time() else None
        state.store.add_comment(booking.id, comment_from(data), request.scope["fuffies.user"], author, made)
    else:
        number = request.path_params["comment"]
        found = next((c for c in (await state.current()).comments.get(booking.id, ()) if c["id"] == number), None)
        if found is None:
            raise Problem(404, "comment not found")
        if found["author"] != author:
            raise Problem(403, "only its author can change a comment")
        text = None if request.method == "DELETE" else comment_from(await body_of(request))
        state.store.change_comment(number, text)
    views = await state.current()
    return JSONResponse({**views.as_json(views.by_id[booking.id]), "comments": views.comments.get(booking.id, [])})


def get_likely_links(request, views):
    booking = views.booking(request.path_params["id"])
    if booking is None:
        raise Problem(404, "transaction not found")
    return {"bookings": views.likely_links(booking)}


async def change_link(request):
    """Links two transactions, or separates them."""
    state = request.app.state.data
    views = await state.current()
    one, other = (views.booking(request.path_params[name]) for name in ("id", "other"))
    if one is None or other is None:
        raise Problem(404, "transaction not found")
    if one is other:
        raise Problem(400, "a transaction cannot be linked to itself")
    joined = request.method == "PUT"
    found = other.id == getattr(views.funds.get(one.id), "id", "") or one.id == getattr(
        views.funds.get(other.id), "id", "")
    # What Fuffies finds by itself needs no word from the user.
    state.store.set_link(views.names_of(one), views.names_of(other), None if joined == found else joined)
    views = await state.current()
    return JSONResponse(views.details(views.by_id[one.id]))


def euros(value, what, optional=False):
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 < value < 10_000_000:
        raise Problem(400, f"{what} must be an amount in euros{' or null' if optional else ''}")
    return float(value)


async def settings(request):
    store = request.app.state.data.store
    if request.method == "PATCH":
        data = await body_of(request)
        if "allowance" in data:
            store.set_setting("allowance", euros(data["allowance"], "allowance", optional=True))
        if "countProperty" in data:
            store.set_setting("countProperty", "1" if data["countProperty"] is True else None)
    value = store.setting("allowance")
    rules = (await request.app.state.data.current()).rules()
    return JSONResponse({"allowance": float(value) if value else None, "rules": rules,
                         "countProperty": store.setting("countProperty") == "1"})


async def put_limit(request):
    state, category = request.app.state.data, request.path_params["category"]
    views = await state.current()
    if category != SHARED_CATEGORY and category not in views.ledger.categories["expense"]:
        raise Problem(404, "unknown category")
    state.store.set_limit(category, euros((await body_of(request)).get("limit"), "limit", optional=True))
    return Response(status_code=204)


async def save_goal(request):
    state, data = request.app.state.data, await body_of(request)
    views = await state.current()
    name, account, due = str(data.get("name") or "").strip()[:80], data.get("account") or None, data.get("due") or None
    if not name:
        raise Problem(400, "enter a name for the goal")
    if account is not None and account not in views.account_names:
        raise Problem(400, "unknown account")
    try:
        due = date.fromisoformat(due).isoformat() if due else None
    except (ValueError, TypeError):
        raise Problem(400, "due must be a date like 2027-06-30") from None
    number = request.path_params.get("id")
    if number is not None and number not in [g["id"] for g in state.store.goals()]:
        raise Problem(404, "goal not found")
    saved = state.store.save_goal(number, name, euros(data.get("target"), "target"), account, due)
    return JSONResponse({"id": number or saved}, 200 if number else 201)


async def drop_goal(request):
    request.app.state.data.store.drop_goal(request.path_params["id"])
    return Response(status_code=204)


def loan_of(request, views):
    loan = next((one for one in views.decided.loans if one["id"] == request.path_params["id"]), None)
    if loan is None:
        raise Problem(404, "loan not found")
    return loan


def get_schedule(request, views):
    schedule = loans.Schedule(loan_of(request, views)["terms"])
    return {"rows": schedule.table(), "events": schedule.happened()}


def get_what_if(request, views):
    try:
        return loans.what_if(loan_of(request, views)["terms"], loans.change_in(request.query_params))
    except ValueError as error:
        raise Problem(400, str(error)) from None


async def save_loan(request):
    state, data = request.app.state.data, await body_of(request)
    number = request.path_params.get("id")
    if number is not None:
        loan_of(request, await state.current())
    try:
        terms = await run_in_threadpool(loans.clean, data)
    except ValueError as error:
        raise Problem(400, str(error)) from None
    saved = state.store.save_loan(number, terms)
    return JSONResponse({"id": number or saved}, 200 if number else 201)


async def drop_loan(request):
    request.app.state.data.store.drop_loan(request.path_params["id"])
    return Response(status_code=204)


# --- paying ----------------------------------------------------------------

async def recipients(request):
    """People paid before, then contacts with an IBAN."""
    state = request.app.state.data
    book = (await state.current()).book
    known = state.store.recipients()
    ibans = {r["iban"] for r in known}
    known += [{"iban": iban, "name": c["name"]} for iban, c in book.ibans.items() if iban not in ibans]
    out = []
    for r in known:
        contact = book.find(r["name"], r["iban"])
        # Whom one pays by hand is mostly a person: no logo by the name alone.
        out.append({**r, "contact": contact["id"] if contact else None,
                    "icon": book.icon(contact["name"], contact) if contact else None})
    return JSONResponse(out)


async def forget_recipient(request):
    request.app.state.data.store.forget_recipient(request.path_params["iban"])
    return Response(status_code=204)


async def pay(request):
    data = await body_of(request)
    try:
        answer = transfer(data)
    except ValueError as error:
        raise Problem(400, str(error)) from None
    if data.get("remember"):
        if request.scope["fuffies.right"] == "read":
            raise Problem(403, "this token is read-only")
        request.app.state.data.store.remember_recipient(clean_iban(data["iban"]), answer["name"])
    return JSONResponse(answer)


# --- files -----------------------------------------------------------------

async def uploads(request):
    inbox = request.app.state.inbox
    if request.method == "GET":
        return JSONResponse({"enabled": inbox.folder is not None, "files": await run_in_threadpool(inbox.list)})
    if inbox.folder is None:
        raise Problem(409, "file upload is not enabled on this server")
    content = await upload(request, LARGEST, "the file is larger than 25 MB")
    try:
        name = await run_in_threadpool(inbox.add, request.query_params.get("name", ""), content)
    except ValueError as error:
        raise Problem(400, str(error)) from None
    request.app.state.runner.wake.set()
    return JSONResponse({"id": name}, 201)


def person(request):
    if request.scope["fuffies.right"] != "person":
        raise Problem(403, "sign in to change this")


# --- contacts and pictures -------------------------------------------------

def matches_from(data):
    given = data.get("matches") or []
    if not isinstance(given, list) or len(given) > 100 or not all(isinstance(m, dict) for m in given):
        raise Problem(400, "matches must be a list of kind and value")
    out = {}
    for m in given:
        kind, value = str(m.get("kind")), " ".join(str(m.get("value") or "").split())[:140]
        try:
            key = match_key(kind, value)
        except ValueError as error:
            raise Problem(400, f"{value or 'an empty rule'}: {error}") from None
        out[kind, key] = {"kind": kind, "value": key if kind == "iban" else value}
    return list(out.values())


def logo_from(data):
    try:
        return logo_of(data.get("logo"))
    except ValueError as error:
        raise Problem(400, str(error)) from None


def contact_of(request):
    contact = next((c for c in request.app.state.data.store.contacts() if c["id"] == request.path_params["id"]), None)
    if contact is None:
        raise Problem(404, "contact not found")
    return contact


async def save_contact(request):
    person(request)
    store, data = request.app.state.data.store, await body_of(request)
    number = contact_of(request)["id"] if "id" in request.path_params else None
    name, kind = " ".join(str(data.get("name") or "").split())[:80], data.get("kind") or KINDS[0]
    if not name:
        raise Problem(400, "enter a name for the contact")
    if kind not in KINDS:
        raise Problem(400, "a contact is a company, a person or own")
    saved = store.save_contact(number, name, kind, logo_from(data), matches_from(data))
    return JSONResponse({"id": saved}, 200 if number else 201)


async def drop_contact(request):
    person(request)
    request.app.state.data.store.drop_contact(contact_of(request)["id"])
    return Response(status_code=204)


async def preview_contact(request):
    data = await body_of(request)
    views, matches = await request.app.state.data.current(), matches_from(data)
    return JSONResponse(await run_in_threadpool(views.preview, matches, data.get("id")))


async def upload(request, longest, message):
    content = bytearray()
    async for part in request.stream():
        content += part
        if len(content) > longest:
            raise Problem(413, message)
    return bytes(content)


async def picture_from(request, crop=True):
    """The uploaded picture, made small and clean; None to remove it."""
    person(request)
    if request.method == "DELETE":
        return None
    content = await upload(request, LARGEST_PICTURE, "the picture is larger than 10 MB")
    try:
        return await run_in_threadpool(square, content, crop)
    except ValueError as error:
        raise Problem(400, str(error)) from None


async def contact_picture(request):
    person(request)
    contact = contact_of(request)
    picture = await picture_from(request, contact["kind"] != "company")
    request.app.state.data.store.set_contact_picture(contact["id"], picture)
    return Response(status_code=204)


async def account_of(request):
    person(request)
    views, account = await request.app.state.data.current(), request.path_params["id"]
    if account not in views.account_names and account not in [w["id"] for w in views.live.wallets]:
        raise Problem(404, "account not found")
    return account


async def change_account(request):
    account, data = await account_of(request), await body_of(request)
    name = " ".join(str(data.get("name") or "").split())[:80]
    request.app.state.data.store.set_look(account, name, logo_from(data))
    return Response(status_code=204)


async def account_picture(request):
    account = await account_of(request)
    request.app.state.data.store.set_account_picture(account, await picture_from(request, crop=False))
    return Response(status_code=204)


async def my_picture(request):
    picture = await picture_from(request)
    request.app.state.data.store.set_portrait(request.scope["fuffies.subject"], picture)
    return Response(status_code=204)


async def get_picture(request):
    content = await run_in_threadpool(request.app.state.data.store.picture, request.path_params["name"])
    if content is None:
        raise Problem(404, "image not found")
    return Response(content, media_type="image/webp",
                    headers={"Cache-Control": "private, max-age=31536000, immutable"})


# --- sources ---------------------------------------------------------------

def source_of(request):
    source = request.app.state.data.feed.source(request.path_params["id"])
    if source is None:
        raise Problem(404, "data source not found")
    return source


def config_from(kind, given, old=None):
    """The values of a source's form. An empty secret keeps the old one.

    Not for another address: whoever changes it must know the secret, or a stored PIN could be sent anywhere.
    """
    config, old = {}, old or {}
    moved = any(old.get(name) and str(given.get(name) or "").strip().rstrip("/") != old[name].rstrip("/")
                for name in kind.address)
    for f in kind.fields:
        value = given.get(f.name)
        value = "" if value is None else str(value).strip()
        if not value and f.kind == "secret":
            value = old.get(f.name, "")
            if value and moved:
                raise Problem(400, f"The address has changed. Please enter this again: {f.label}")
        if f.needed and not value and not f.default:
            raise Problem(400, f"{f.label} is missing")
        if f.choices and value and value not in [c[0] for c in f.choices]:
            raise Problem(400, f"{f.label}: unknown choice")
        config[f.name] = value or f.default
    if kind.kind == "folder" and not any(Path(config["path"]).resolve().is_relative_to(Path(root).resolve())
                                         for root in os.environ.get("FUFFIES_FOLDERS", "").split(":") if root):
        raise Problem(400, "this folder is not allowed on this server")
    try:
        kind(config, {}).check()
    except Failed as error:
        raise Problem(400, str(error)) from None
    return config


async def sources(request):
    state, runner = request.app.state.data, request.app.state.runner
    if request.method == "GET":
        views = await state.current()
        answer = await run_in_threadpool(runner.describe, state.overlay.reports)
        logos = views.book.logos
        for k in answer["kinds"]:
            k["icon"] = logos.url(k["site"]) if logos and k["site"] else None
        icons = {k["kind"]: k["icon"] for k in answer["kinds"]}
        for s in answer["sources"]:
            s["icon"] = (views.book.account_icon(None, s["bank"]) if s["bank"] else None) or icons.get(s["kind"])
            for t in s["streams"]:
                t["icon"] = views.book.account_icon(None, t["currency"] if t["wallet"] else t["name"])
                t["suggest"] = None
                if t["account"] is None and not t["wallet"]:
                    hints, place = state.hints, (s["id"], t["key"])
                    if place not in hints:
                        rows = await run_in_threadpool(state.feed.rows, *place)
                        hints[place] = await run_in_threadpool(suggest, views.ledger, rows)
                    t["suggest"] = hints[place]
        return JSONResponse(answer)
    person(request)
    data = await body_of(request)
    kind = runner.kinds.get(data.get("kind"))
    if kind is None:
        raise Problem(400, "unknown type of data source")
    name = str(data.get("name") or "").strip()[:60] or kind.title
    number = state.feed.add_source(kind.kind, name, config_from(kind, data.get("config") or {}))
    runner.start(number)
    return JSONResponse({"id": number}, 201)


async def attention(request):
    """The sources that need the user or have not worked for some hours."""
    troubles = request.app.state.runner.troubles()
    return JSONResponse({"count": len(troubles), "asks": sum(t["asks"] for t in troubles), "troubles": troubles})


async def change_source(request):
    person(request)
    state, runner, source = request.app.state.data, request.app.state.runner, source_of(request)
    if source["fixed"]:
        raise Problem(409, "this data source is configured on the server")
    if request.method == "DELETE":
        state.feed.drop_source(source["id"])
        return Response(status_code=204)
    data = await body_of(request)
    config = config_from(runner.kinds[source["kind"]], data.get("config") or {}, source["config"])
    name = str(data.get("name") or "").strip()[:60] or source["name"]
    # Corrected values deserve a new try, also after the bank refused the old ones.
    memory = {k: v for k, v in source["memory"].items() if k not in ("refused", "waits")}
    state.feed.change_source(source["id"], name=name, config=config, memory=memory, state="new", message="",
                             question=None, missing="", good=None)
    runner.start(source["id"])
    return Response(status_code=204)


async def run_source(request):
    source = source_of(request)
    if source["kind"] == FILES:
        raise Problem(409, "files are imported automatically")
    if (await body_of(request)).get("renew") is True:  # ask the bank for a new consent before the old one ends
        person(request)
        memory = {k: v for k, v in source["memory"].items() if k != "session"}
        request.app.state.data.feed.change_source(source["id"], memory=memory)
    request.app.state.runner.start(source["id"])
    return Response(status_code=202)


async def answer_source(request):
    person(request)
    source, text = source_of(request), str((await body_of(request)).get("text") or "").strip()[:200]
    if source["state"] != "asks":
        raise Problem(409, "this data source is not waiting for an answer")
    request.app.state.runner.start(source["id"], text)
    return Response(status_code=202)


async def answer_link(request):
    """The query string a bank sent the user back with."""
    person(request)
    if request.app.state.runner.answer_link(str((await body_of(request)).get("query") or "")[:4000]) is None:
        raise Problem(404, "no bank connection is waiting for this")
    return Response(status_code=202)


ACCOUNT = re.compile(r"(Assets|Liabilities)(:[A-Z0-9][\w-]*)+$")


async def assign_stream(request):
    person(request)
    state, source, data = request.app.state.data, source_of(request), await body_of(request)
    key, account = data.get("key"), data.get("account")
    if (source["id"], key) not in [(s["source"], s["key"]) for s in state.feed.streams()]:
        raise Problem(404, "this data source has no such account")
    if account and account != key and not ACCOUNT.fullmatch(account):
        raise Problem(400, "an account must look like Assets:Bank:Checking")
    try:
        closed = date.fromisoformat(data["closed"]) if data.get("closed") and account else None
    except (TypeError, ValueError):
        raise Problem(400, "the closing date must look like 2026-01-31") from None
    state.feed.assign(source["id"], key, account, closed)
    return Response(status_code=204)


# --- access tokens ---------------------------------------------------------

async def tokens(request):
    """People only: a token cannot make another one."""
    if request.scope["fuffies.right"] != "person":
        raise Problem(403, "sign in to manage tokens")
    store = request.app.state.data.store
    if request.method == "GET":
        return JSONResponse(store.tokens())
    if request.method == "DELETE":
        store.drop_token(request.path_params["id"])
        return Response(status_code=204)
    data = await body_of(request)
    name = str(data.get("name") or "").strip()[:60]
    if not name:
        raise Problem(400, "enter a name for the token")
    return JSONResponse({"name": name, "token": store.add_token(name, bool(data.get("writes")))}, 201)


async def put_rule(request):
    data, state = await body_of(request), request.app.state.data
    kind, payee, category = (data.get(name) for name in ("kind", "payee", "category"))
    if category not in (await state.current()).ledger.categories.get(kind if isinstance(kind, str) else "", ()):
        raise Problem(400, "unknown category")
    if not isinstance(payee, str) or not payee.strip() or len(payee) > 200:
        raise Problem(400, "enter a payee for the rule")
    state.store.set_rule(kind, payee, category)
    return Response(status_code=204)


async def delete_rule(request):
    data = await body_of(request)
    request.app.state.data.store.set_rule(str(data.get("kind")), str(data.get("payee")), None)
    return Response(status_code=204)


async def me(request):
    right = request.scope["fuffies.right"]
    subject = request.scope["fuffies.subject"]
    picture = request.app.state.data.store.portrait(subject) if subject else None
    return JSONResponse({"name": request.scope["fuffies.user"], "version": __version__,
                         "server": request.app.state.data.store.server(),
                         "icon": f"/api/v1/pictures/{picture}" if picture else None,
                         "author": author_of(request), "writes": right != "read", "ingress": bool(ingress(request))})


async def health(request):
    ledger = request.app.state.data.ledger
    return JSONResponse({"ok": bool(ledger and not ledger.errors)}, status_code=200 if ledger else 503)


async def health_of_sources(request):
    """For monitoring, without a sign-in: only how many, never which bank."""
    count = sum(not t["first"] for t in request.app.state.runner.troubles())  # one that never ran is no failure
    return JSONResponse({"ok": not count, "troubles": count}, status_code=503 if count else 200)


# --- sign-in ---------------------------------------------------------------

COOKIE = {"httponly": True, "secure": True, "path": "/"}


async def login(request):
    try:
        address, browser = await request.app.state.auth.start(request)
    except ValueError as error:
        raise Problem(400, str(error)) from None
    answer = RedirectResponse(address, 303)
    answer.set_cookie(FLOW, browser, max_age=FLOW_SECONDS, samesite="lax", **COOKIE)
    return answer


async def callback(request):
    try:
        token, subject, picture = await request.app.state.auth.finish(request)
    except ValueError as error:
        log.warning("sign-in failed: %s", error)
        return RedirectResponse("/?signin=failed", 303)
    portrait = BackgroundTask(request.app.state.auth.fetch_portrait, subject, picture) if picture else None
    answer = RedirectResponse("/", 303, background=portrait)
    answer.set_cookie(SESSION, token, max_age=SESSION_DAYS * 86400, samesite="lax", **COOKIE)
    answer.delete_cookie(FLOW, **COOKIE)
    return answer


async def logout(request):
    if request.cookies.get(SESSION):
        request.app.state.data.store.close_session(request.cookies[SESSION])
    # Inside Home Assistant the storage is Home Assistant's.
    answer = Response(status_code=204, headers={} if ingress(request) else {"Clear-Site-Data": '"cache", "storage"'})
    answer.delete_cookie(SESSION, **COOKIE)
    return answer


# --- web app ---------------------------------------------------------------

class Files:
    """The web app from memory, packed once. Its address changes with its content."""

    def __init__(self, folder):
        raw = {f.relative_to(folder).as_posix(): f.read_bytes() for f in sorted(folder.rglob("*")) if f.is_file()}
        self.version = hashlib.sha256(b"".join(k.encode() + v for k, v in raw.items())).hexdigest()[:12]
        self.files = {}
        for name, content in raw.items():
            if name in ("index.html", "sw.js", "manifest.webmanifest"):
                content = content.replace(b"__VERSION__", self.version.encode())
            if name == "sw.js":
                wanted = (".js", ".css", ".woff2", "logo.svg", "crow.svg")
                shell = [n for n in raw if n.endswith(wanted) and n != "sw.js"]
                content = content.replace(b"__FILES__", json.dumps(shell).encode())
            kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
            packed = None if kind.startswith(("font/", "image/png")) else gzip.compress(content, 9)
            self.files[name] = (content, packed, kind)

    def answer(self, request, name, forever=False):
        if name not in self.files:
            raise Problem(404, "not found")
        content, packed, kind = self.files[name]
        base = ingress(request)
        if base and name == "index.html":
            text = re.sub(r'<link rel="manifest"[^>]*>\n', "", content.decode())
            text = text.replace('"/s/', f'"{base}/s/').replace("<body ", f'<body data-base="{base}" ')
            return Response(text, media_type=kind, headers={"Cache-Control": "no-store"})
        headers = {"Vary": "Accept-Encoding",
                   "Cache-Control": "public, max-age=31536000, immutable" if forever else "no-cache"}
        if packed and "gzip" in request.headers.get("accept-encoding", ""):
            content, headers["Content-Encoding"] = packed, "gzip"
        return Response(content, media_type=kind, headers=headers)


async def static(request):
    files = request.app.state.files
    return files.answer(request, request.path_params["name"], request.path_params["version"] == files.version)


async def top_level(request):
    name = request.url.path.lstrip("/")
    return request.app.state.files.answer(request, name if name in ("sw.js", "manifest.webmanifest") else "index.html")


class Guard:
    """Sign-in for the API, and headers that keep other sites out."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        csp = scope["app"].state.csp
        if ingress(request):
            csp = csp.replace("frame-ancestors 'none'", "frame-ancestors 'self'")

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] += [
                    (b"content-security-policy", csp.encode()), (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"), (b"cross-origin-opener-policy", b"same-origin")]
            await send(message)

        answer = None
        if scope["path"].startswith("/api/"):
            user = await run_in_threadpool(scope["app"].state.auth.user, request)
            writes = scope["method"] not in ("GET", "HEAD")
            if user is None:
                answer = JSONResponse({"error": "sign in first"}, 401)
            elif writes and user[1] == "read" and scope["path"] != "/api/v1/transfers":  # makes a picture only
                answer = JSONResponse({"error": "this token is read-only"}, 403)
            elif (writes and user[1] == "person"
                  and request.headers.get("sec-fetch-site", "same-origin") != "same-origin"):
                answer = JSONResponse({"error": "wrong origin"}, 403)
            else:
                scope["fuffies.user"], scope["fuffies.right"], scope["fuffies.subject"] = user
        await (answer or self.app)(scope, receive, send_with_headers)


async def problem(_request, error):
    return JSONResponse({"error": error.message}, error.status)


def secret(name):
    path = os.environ.get(name)
    return Path(path).read_text(encoding="utf-8").strip() if path else None


def create_app(ledger=None, database=None, auth=None):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs addresses, and they can hold a name or a key
    env = os.environ
    store = Store(database or env.get("FUFFIES_DATABASE", "fuffies.sqlite"))
    feed = Feed(store)
    logos = Logos(store, key=secret("FUFFIES_LOGO_DEV_KEY_FILE"), secret=secret("FUFFIES_LOGO_DEV_SECRET_FILE"),
                  brandfetch=secret("FUFFIES_BRANDFETCH_ID_FILE"))
    state = State(ledger or env.get("FUFFIES_LEDGER", "main.beancount"), store, feed, logos)
    inbox, hosts = Inbox(env.get("FUFFIES_INBOX")), env.get("FUFFIES_HOSTS", "").split()
    auth = auth or Auth(
        store, issuer=env.get("FUFFIES_OIDC_ISSUER"), client_id=env.get("FUFFIES_OIDC_CLIENT", "fuffies"),
        client_secret=secret("FUFFIES_OIDC_SECRET_FILE"), hosts=hosts,
        tokens=(secret("FUFFIES_API_TOKENS_FILE") or "").split(), dev_user=env.get("FUFFIES_DEV_USER"))

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        await state.refresh()
        await state.current()
        address = f"https://{hosts[0]}" if hosts else None
        app.state.runner = Runner(feed, state, inbox, env.get("FUFFIES_SOURCES"), address)
        tasks = [asyncio.create_task(state.watch()), asyncio.create_task(app.state.runner.loop()),
                 asyncio.create_task(logos.loop(state.current))]
        yield
        app.state.runner.close()
        for task in tasks:
            task.cancel()

    api = "/api/v1"
    app = Starlette(lifespan=lifespan, exception_handlers={Problem: problem}, middleware=[Middleware(Guard)], routes=[
        Route(f"{api}/overview", cached(lambda r, v: v.overview(month_of(r) or v.month))),
        Route(f"{api}/copy", cached(lambda r, v: v.copy(), slow=True)),
        Route(f"{api}/summary", cached(lambda r, v: v.summary(month_of(r) or v.month))),
        Route(f"{api}/months", cached(
            lambda r, v: v.months(number(r, "count", 12, 1, 240), month_of(r), r.query_params.get("category")))),
        Route(f"{api}/wealth", cached(lambda r, v: v.wealth(month_of(r)))),
        Route(f"{api}/prices/{{currency}}", cached(lambda r, v: v.prices(r.path_params["currency"]))),
        Route(f"{api}/accounts", cached(lambda r, v: v.accounts())),
        Route(f"{api}/accounts/{{id}}", change_account, methods=["PUT"]),
        Route(f"{api}/accounts/{{id}}/picture", account_picture, methods=["PUT", "DELETE"]),
        Route(f"{api}/contacts", save_contact, methods=["POST"]),
        Route(f"{api}/contacts", cached(lambda r, v: v.contact_list())),
        Route(f"{api}/contacts/preview", preview_contact, methods=["POST"]),
        Route(f"{api}/contacts/{{id:int}}", save_contact, methods=["PUT"]),
        Route(f"{api}/contacts/{{id:int}}", drop_contact, methods=["DELETE"]),
        Route(f"{api}/contacts/{{id:int}}/picture", contact_picture, methods=["PUT", "DELETE"]),
        Route(f"{api}/pictures/{{name}}", get_picture),
        Route(f"{api}/categories", cached(lambda r, v: v.categories())),
        Route(f"{api}/bookings", cached(get_bookings)),
        Route(f"{api}/bookings/months", cached(get_trend)),
        Route(f"{api}/bookings/{{id}}", patch_booking, methods=["PATCH"]),
        Route(f"{api}/bookings/{{id}}", cached(get_booking)),
        Route(f"{api}/bookings/{{id}}/links", cached(get_likely_links)),
        Route(f"{api}/bookings/{{id}}/links/{{other}}", change_link, methods=["PUT", "DELETE"]),
        Route(f"{api}/bookings/{{id}}/comments", comments, methods=["POST"]),
        Route(f"{api}/bookings/{{id}}/comments/{{comment:int}}", comments, methods=["PUT", "DELETE"]),
        Route(f"{api}/bookings.csv", get_table),
        Route(f"{api}/accounts/{{id}}/statements", get_statements),
        Route(f"{api}/accounts/{{id}}/statement.{{format}}", get_statement),
        Route(f"{api}/statements/{{id}}", get_original),
        Route(f"{api}/bills/{{id}}", change_bill, methods=["PATCH"]),
        Route(f"{api}/bills/{{id}}", get_bill),
        Route(f"{api}/bills/{{id}}/pages/{{page:int}}", get_bill_page),
        Route(f"{api}/plan", cached(lambda r, v: v.plan())),
        Route(f"{api}/limits/{{category}}", put_limit, methods=["PUT"]),
        Route(f"{api}/goals", save_goal, methods=["POST"]),
        Route(f"{api}/goals/{{id:int}}", save_goal, methods=["PUT"]),
        Route(f"{api}/goals/{{id:int}}", drop_goal, methods=["DELETE"]),
        Route(f"{api}/loans", save_loan, methods=["POST"]),
        Route(f"{api}/loans", cached(lambda r, v: loans.listed(v))),
        Route(f"{api}/loans/{{id:int}}", save_loan, methods=["PUT"]),
        Route(f"{api}/loans/{{id:int}}", drop_loan, methods=["DELETE"]),
        Route(f"{api}/loans/{{id:int}}", cached(lambda r, v: loans.details(v, loan_of(r, v)))),
        Route(f"{api}/loans/{{id:int}}/schedule", cached(get_schedule)),
        Route(f"{api}/loans/{{id:int}}/what-if", cached(get_what_if)),
        Route(f"{api}/recipients", recipients),
        Route(f"{api}/recipients/{{iban}}", forget_recipient, methods=["DELETE"]),
        Route(f"{api}/transfers", pay, methods=["POST"]),
        Route(f"{api}/uploads", uploads, methods=["GET", "POST"]),
        Route(f"{api}/sources", sources, methods=["GET", "POST"]),
        Route(f"{api}/sources/attention", attention),
        Route(f"{api}/sources/link", answer_link, methods=["POST"]),
        Route(f"{api}/sources/{{id:int}}", change_source, methods=["PUT", "DELETE"]),
        Route(f"{api}/sources/{{id:int}}/run", run_source, methods=["POST"]),
        Route(f"{api}/sources/{{id:int}}/answer", answer_source, methods=["POST"]),
        Route(f"{api}/sources/{{id:int}}/account", assign_stream, methods=["PUT"]),
        Route(f"{api}/tokens", tokens, methods=["GET", "POST"]),
        Route(f"{api}/tokens/{{id:int}}", tokens, methods=["DELETE"]),
        Route(f"{api}/settings", settings, methods=["GET", "PATCH"]),
        Route(f"{api}/rules", delete_rule, methods=["DELETE"]),
        Route(f"{api}/rules", put_rule, methods=["PUT"]),
        Route(f"{api}/me", me),
        Route(f"{api}/me/picture", my_picture, methods=["PUT", "DELETE"]),
        Route(f"{api}/openapi.json", lambda r: JSONResponse(document(api, SHARED_CATEGORY))),
        Route(f"{api}/logout", logout, methods=["POST"]),
        Route("/healthz", health),
        Route("/healthz/sources", health_of_sources),
        Route("/auth/login", login),
        Route("/auth/callback", callback),
        Route("/s/{version}/{name:path}", static),
        # Shared files normally end in the service worker; without one there is nothing to read them.
        Route("/share", lambda r: RedirectResponse("/", 303), methods=["POST"]),
        Route("/{path:path}", top_level),
    ])
    app.state.data, app.state.auth, app.state.files = state, auth, Files(WEB)
    app.state.inbox, app.state.logos = inbox, logos
    app.state.csp = CSP.replace("{logos}", f" {logos.origin}" if logos.origin else "")
    return app
