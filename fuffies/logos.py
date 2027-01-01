"""Company logos from logo.dev and Brandfetch, found by the name in a booking.

The search is a port of the Home Assistant integration Counterparty Logos by the
same author. It runs in the background and sends nothing but a shortened company
name: never an IBAN, a purpose or an amount, and no name that could be a person's.
Images are not fetched here. The browser loads them from the provider, as both ask for.
"""

import asyncio
import logging
import re
import time
from datetime import date, timedelta
from difflib import SequenceMatcher
from functools import lru_cache
from typing import NamedTuple
from urllib.parse import quote, urlencode

import httpx
from starlette.concurrency import run_in_threadpool

from .brands import TIGHT, brand
from .contacts import fold
from .ledger import spaced
from .names import by_bank, payment_kind, plain_name

log = logging.getLogger("fuffies")
SIZE = 128
PAUSE = 1.6  # seconds between two searches; Brandfetch allows 200 in five minutes
BACK_OFF = 300  # seconds of silence after a provider refused or failed
TIMEOUT = 15
A_DAY = 500  # searches
AGAIN = 30 * 86400  # a name nobody knew is tried again after this many seconds
LATELY, LONG_AGO = timedelta(days=60), timedelta(days=730)
MIN_QUALITY = .35  # below are parked domains and private websites
MIN_PREFIX_QUALITY = .6
MIN_PREFIX_LENGTH = 5
ALIKE = .9

# --- names -----------------------------------------------------------------

CARD = re.compile(r"^(?:visa|mastercard|maestro|girocard|ec)\s+(?:\d{3,5}\s+)?", re.IGNORECASE)
PROCESSOR = re.compile(r"^(?:sumup|sp|sq|paypal|klarna|zettle|iz|pp|lsp)\s*\*\s*", re.IGNORECASE)
SITE = re.compile(
    r"(?<![\w@.-])((?:[a-z0-9-]+\.)+(?:com|de|eu|net|org|io|ai|app|dev|fr|nl|at|ch|it|es|co\.uk|shop|store))\b",
    re.IGNORECASE)
NOISE = re.compile(
    r"\b(?:gmbh|ag|aktiengesell\w*|limited|ltd|b\.?v|s\.?a\.?r\.?l|et cie|s\.?c\.?a|co|ohg|kg|zrt|inc|se|llc|plc|sa"
    r"|spa|foundation|germany|deutschland|europe|international|ireland)\b\.?", re.IGNORECASE)
TOP = re.compile(r"\.(?:com|de|net|org|io|ai|co\.uk)$", re.IGNORECASE)

# Words that only companies and offices have in their name.
COMPANY = re.compile(
    r"\b(?:gmbh|mbh|ag|kg|ohg|ug|e\.? ?v|eg|se|inc|llc|ltd|limited|plc|corp|s\.?a\.?r\.?l|sas|sa|b\.?v|n\.?v|oy|aps|spa"
    r"|s\.?r\.?l|zrt|co|cie|foundation|stiftung|group|holding|company|international|germany|deutschland|europe"
    r"|bank|bankhaus|direktbank|\w*sparkasse|\w*versicherung(?:en)?|insurance|\w*krankenkasse|\w*kasse|finanzamt"
    r"|\w*apotheke|pharmacy|pharma|\w*klinik|klinikum|hospital|clinic|praxis|\w*b[äa]ckerei|bakery|metzgerei"
    r"|supermarkt|baumarkt|markt|market|supermarket|shop|store|\w*laden|\w*handel|\w*handlung|books|\w*verlag"
    r"|restaurant|pizzeria|bistro|caf[eé]|coffee|bar|grill|burger|pizza|hotel|hostel|kino|cinema|theater|theatre|museum"
    r"|\w*werke|energie|energy|telekom|telecom|mobil|mobile|internet|online|digital|software|systems|media|services?"
    r"|\w*bahn|airlines?|airways|transit|transport|\w*verkehr\w*|\w*betriebe|reisen|travel|tours|parking|parkhaus"
    r"|tankstelle|fitness|studio|salon|club|verein|gemeinde|landkreis|\w*universit[äa]t|university|schule|school)\b",
    re.IGNORECASE)
PERSON = re.compile(r"@|\b(?:herrn?|frau|mr|mrs|ms|mme|monsieur|madame|dr|prof|family|familie)\b", re.IGNORECASE)
# Nobody but a company takes a card or collects a direct debit.
BUSINESS = re.compile(
    r"\b(?:kartenzahlung|\w*kartenumsatz|card (?:payment|purchase)|paiement par carte|direct debit|\w*lastschrift"
    r"|pr[ée]l[èe]vement|gl[äa]ubiger-?id\w*|creditor id|mandats?-?ref\w*|mandate ref\w*)\b", re.IGNORECASE)


def without_prefix(name):
    return PROCESSOR.sub("", CARD.sub("", plain_name(name.strip()))).strip()


def embedded(name):
    """A domain in the name itself: Klarna*example.com."""
    found = SITE.search(without_prefix(name))
    return found[1].lower().removeprefix("www.") if found else None


def query(name):
    """What is left of a name when branch numbers, legal forms and signs are gone."""
    text = re.sub(r"^www\.", "", without_prefix(name), flags=re.IGNORECASE)
    for pattern in (r"\([^)]*\)", NOISE, r"\b\w*\d\w*\b", r"[*.+,/&|]+", r"\s+"):
        text = re.sub(pattern, " ", text)
    return text.strip(" -")


def compact(text):
    return fold(text).replace(" ", "")


@lru_cache(50_000)
def lookup(name):
    """(domain in the name, key of the search)"""
    return embedded(name), compact(query(name))


@lru_cache(50_000)
def famous(name):
    """The website of a company that everybody knows, without asking anybody."""
    words = fold(query(name)).split() or fold(without_prefix(name)).split()
    product = brand(fold(name.partition("*")[2]).split())  # "GOOGLE *YouTube" is YouTube
    site = product or brand(words) or brand(fold(without_prefix(name)).split())  # the second for "Century 21"
    if site is None and (COMPANY.search(name) or payment_kind(name) == "bought"):  # "Otto GmbH", not "Otto Example"
        site = brand(words[:1])
    return site


def could_be_person(name, note=""):
    """Two or more words and nothing that says company: better not ask anybody about it."""
    if PERSON.search(name):
        return True
    if payment_kind(name) == "sent":  # a surname alone is a person too
        return not (COMPANY.search(plain_name(name)) or famous(name))
    if (payment_kind(name) or CARD.match(name) or PROCESSOR.match(name) or embedded(name)
            or COMPANY.search(name) or BUSINESS.search(note)):
        return False
    return len(re.findall(r"[^\W\d_]+", name)) > 1


# --- providers -------------------------------------------------------------

class SearchError(Exception):
    """No answer; the name is tried again later."""


class Candidate(NamedTuple):
    name: str
    domain: str
    quality: float


async def get(client, address, **more):
    try:
        answer = await client.get(address, **more)
        if answer.status_code == 404:
            return []
        if answer.status_code != 200:
            raise SearchError(f"HTTP {answer.status_code}")
        found = answer.json()
    except (httpx.HTTPError, ValueError) as error:
        raise SearchError(type(error).__name__) from None
    found = found.get("data") if isinstance(found, dict) else found
    return [f for f in found or () if isinstance(f, dict) and f.get("name") and f.get("domain")]


async def search_logo_dev(client, secret, text):
    found = await get(client, "https://api.logo.dev/search", params={"q": text, "strategy": "match"},
                      headers={"Authorization": f"Bearer {secret}"})
    # No score there, but the best comes first.
    return [Candidate(str(f["name"]), str(f["domain"]).lower(), max(.8 - .1 * n, .3)) for n, f in enumerate(found)]


async def search_brandfetch(client, client_id, text):
    found = await get(client, f"https://api.brandfetch.io/v2/search/{quote(text, safe='')}", params={"c": client_id})
    return [Candidate(str(f["name"]), str(f["domain"]).lower(), float(f.get("qualityScore") or 0))
            for f in found if f.get("icon")]


def pick(text, candidates):
    """The hit that plausibly is this company, or None.

    Its name or domain must be the text, or its name must start with all words of it.
    The last is a weaker sign, so it needs a longer text and a better hit.
    """
    wanted, words, best = compact(text), fold(text).split(), None
    for c in candidates:
        name = compact(NOISE.sub(" ", TOP.sub("", c.name.strip())))
        if not name or c.quality < MIN_QUALITY:
            continue
        same = name == wanted or SequenceMatcher(None, wanted, name).ratio() >= ALIKE
        site = compact(c.domain.removeprefix("www.").split(".", 1)[0]) == wanted
        start = (len(wanted) >= MIN_PREFIX_LENGTH and c.quality >= MIN_PREFIX_QUALITY
                 and fold(c.name).split()[:len(words)] == words)
        if same or site or start:
            score = c.quality + .2 * same + .1 * site
            if best is None or score > best[0]:
                best = score, c
    return best[1] if best else None


class Logos:
    def __init__(self, store, *, key=None, secret=None, brandfetch=None, transport=None):
        self.store, self.key, self.brandfetch, self.transport = store, key, brandfetch, transport
        # Brandfetch does not allow to store what its search found: that stays in memory.
        self.searches = [(search, given, keep) for search, given, keep in (
            (search_logo_dev, secret, True), (search_brandfetch, brandfetch, False)) if given]
        self.found = store.logos()  # key of the search -> (domain or None, when)
        self.version, self.next, self.day, self.left = 0, 0.0, None, 0

    @property
    def shows(self):
        return bool(self.key or self.brandfetch)

    @property
    def looks(self):
        """Without a way to show a logo there is no reason to look for one."""
        return self.shows and bool(self.searches)

    @property
    def origin(self):
        """Where the browser may load images from."""
        return "https://img.logo.dev" if self.key else "https://cdn.brandfetch.io" if self.brandfetch else ""

    def url(self, domain):
        room = "#room" if domain in TIGHT else ""  # stays in the browser
        # A missing logo is an error on purpose: then the app shows the letters it draws itself.
        if self.key:
            more = urlencode({"token": self.key, "size": SIZE, "format": "png", "retina": "true", "fallback": "404"})
            return f"https://img.logo.dev/{quote(domain)}?{more}{room}"
        if self.brandfetch:
            return (f"https://cdn.brandfetch.io/domain/{quote(domain)}/w/{SIZE}/h/{SIZE}/fallback/404/icon.png?"
                    f"{urlencode({'c': self.brandfetch})}{room}")
        return None

    def known(self, name):
        domain, key = lookup(name)
        return domain or famous(name) or self.found.get(key, (None,))[0]  # what is known beats what was found

    def open(self, views):
        """Names worth a search now: accounts, coins and shares, then what was booked lately, then often."""
        names, _ = payees(views)
        order = sorted(names.items(), key=lambda n: (n[1][1] < views.today - LATELY, -n[1][0]))
        out = {}
        for name in [*banks(views), *views.held_names(), *(name for name, _ in order)]:
            domain, key = lookup(name)
            known = self.found.get(key)
            if domain or famous(name) or len(key) < 3:
                continue
            if known is None or not known[0] and time.time() - known[1] > AGAIN:
                out.setdefault(key, query(name))
        return out

    async def look_up(self, client, key, text):
        failed = None
        for search, given, keep in self.searches:
            await asyncio.sleep(max(self.next - time.monotonic(), 0))
            self.next = time.monotonic() + PAUSE
            try:
                hit = pick(text, await search(client, given, text))
            except SearchError as error:
                failed = error
                continue
            if hit:
                self.found[key] = hit.domain, time.time()
                self.version += 1
                if keep:
                    self.store.keep_logo(key, hit.domain)
                return
        if failed:  # nobody knows it only if everybody answered
            raise failed
        self.found[key] = None, time.time()
        self.store.keep_logo(key, None)

    async def round(self, views):
        """Searches for some names. True: there are more."""
        if self.day != date.today():
            self.day, self.left = date.today(), A_DAY
        names = list((await run_in_threadpool(self.open, views)).items())
        some = names[:min(self.left, 25)]
        async with httpx.AsyncClient(timeout=TIMEOUT, transport=self.transport) as client:
            for key, text in some:
                self.left -= 1
                await self.look_up(client, key, text)
        return len(names) > len(some) > 0

    async def loop(self, current):
        while self.looks:
            wait = 60
            try:
                if await self.round(await current()):
                    wait = 0
            except SearchError as error:
                log.warning("the logo search failed (%s), trying again later", error)
                wait = BACK_OFF
            except Exception as error:
                log.error("the logo search: %s", type(error).__name__)
                wait = BACK_OFF
            await asyncio.sleep(wait)


def payees(views):
    """Whom the bookings of two years name: {name: [count, newest day]}, and the same for possible people."""
    fine, unsure = {}, {}
    for b in views.bookings:  # the newest first
        if b.day < views.today - LONG_AGO:
            break
        contact, name = views.contacts.get(b.id), b.payee
        if contact:
            if contact["kind"] != "company" or contact["logo"] or contact["picture"]:
                continue
            name = contact["name"]
        if not name or by_bank(name) or b.kind not in ("expense", "income", "invest"):
            continue
        doubt = not contact and could_be_person(name, b.note)
        (unsure if doubt else fine).setdefault(name, [0, b.day])[0] += 1
    # One card payment is enough to know that it is a shop.
    return fine, {name: seen for name, seen in unsure.items() if name not in fine}


def banks(views):
    """Assets:Bank:Name: the second part is a bank or a broker."""
    given = {a for a, look in views.decided.accounts.items() if look["logo"] or look["picture"]}
    names = [[p for p in a.split(":")[1:] if p != "Joint"][:1] for a in views.account_names
             if a not in views.ledger.closed and a not in given]
    return list(dict.fromkeys(spaced(n[0]) for n in names if n))
