"""Who is on the other side: names, pictures and logos the user gave, and whose booking is whose."""

import re
import unicodedata
from collections import defaultdict
from functools import lru_cache

from .patterns import payee_key
from .pay import clean_iban
from .sources.prices import coin_picture

KINDS = ("company", "person", "own")
NO_LOGO = "none"
DOMAIN = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]")


@lru_cache(50_000)
def fold(text):
    """Words only: case, accents and signs do not matter."""
    text = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c))))


@lru_cache(50_000)
def name_key(name):
    """The same name with another card or branch number is the same name."""
    return fold(payee_key(name)) or fold(name)


def match_key(kind, value):
    """What a match is compared by. Raises ValueError with a sentence for the user."""
    if kind == "iban":
        return clean_iban(value)
    if kind not in ("name", "text"):
        raise ValueError("a match is an iban, a name or a text")
    key = name_key(value) if kind == "name" else fold(value)
    if len(key) < 2:
        raise ValueError("a match needs at least two letters")
    return key


def logo_of(value):
    """A domain, "none" for no logo, or "" to let Fuffies look for one."""
    value = re.sub(r"^https?://|^www\.|/.*$", "", str(value or "").strip().lower())
    value = value.removeprefix("www.")
    if value not in ("", NO_LOGO) and not DOMAIN.fullmatch(value):
        raise ValueError("the logo needs a domain like example.com")
    return value


class Book:
    """Finds the contact of a booking: its IBAN counts most, then the exact name, then the longest text."""

    def __init__(self, contacts=(), accounts=None, logos=None):
        self.contacts, self.accounts, self.logos = {c["id"]: c for c in contacts}, accounts or {}, logos
        self.ibans, self.names, self.texts, self.known = {}, {}, defaultdict(list), {}
        for contact in contacts:
            for match in contact["matches"]:
                key = match_key(match["kind"], match["value"])
                if match["kind"] == "iban":
                    self.ibans[key] = contact
                elif match["kind"] == "name":
                    self.names[key] = contact
                else:
                    self.texts[key.split()[0]].append((f" {key} ", contact))

    def find(self, name, iban=""):
        if iban and iban in self.ibans:
            return self.ibans[iban]
        if not self.names and not self.texts:
            return None
        if name not in self.known:
            self.known[name] = self.names.get(name_key(name)) or self._text(name)
        return self.known[name]

    def _text(self, name):
        words = fold(name)
        hits = [hit for word in set(words.split()) for hit in self.texts.get(word, ()) if hit[0] in f" {words} "]
        return max(hits, key=lambda hit: len(hit[0]))[1] if hits else None

    # --- icons -------------------------------------------------------------

    def _given(self, look):
        """(the user decided, address or None)"""
        if look and look["picture"]:
            return True, f"/api/v1/pictures/{look['picture']}"
        if look and look["logo"] == NO_LOGO:
            return True, None
        if look and look["logo"]:
            return True, self.logos.url(look["logo"]) if self.logos else None
        return False, None

    def icon(self, name, contact=None):
        """The address of a picture, or None: then the app draws the first letters."""
        decided, address = self._given(contact)
        if decided or not self.logos or (contact and contact["kind"] != "company"):
            return address
        domain = (self.logos.known(contact["name"]) if contact else None) or self.logos.known(name)
        return self.logos.url(domain) if domain else None

    def account_icon(self, account, bank):
        decided, address = self._given(self.accounts.get(account))
        if decided:
            return address
        drawn = coin_picture(bank)
        if drawn or not self.logos:
            return drawn
        domain = self.logos.known(bank)
        return self.logos.url(domain) if domain else None
