"""Names as people know them: some banks put the kind of payment, card and mandate numbers around them."""

import re
from functools import lru_cache

CARD = (r"carte\s+(?:x\d{4}\s+\d\d/\d\d|\d\d/\d\d/\d\d|\d{6,8}(?:\s+(?:[a-z]{2}|\d\d?)(?=\s))?)"
        r"|cb\s+\d{6}\s+(?:cb|sc):?\*+\d+|paiement\s+cb\s+\d{4}|avoir\s+\d\d/\d\d/\d\d")
DEBIT = (r"(?:prlv|prelevement)(?:\s+(?:sepa|europeen))?(?:\s+\d{8,}\w?)?(?:\s+de:)?"
         r"|lastschrift(?:\s+einzug|/belast\.)")
TRANSFER = (r"vir(?:ement)?\s+(?:sepa|inst|instantane|recu)(?:\s+\d{8,}\w?)?(?:\s+de:)?"
            r"|[uü]bertrag/[uü]berweisung")
PLASTIC = r"(?:visa|mastercard|maestro|girocard)(?:\s+\d{3,5}(?=\s))?"
FRONT = re.compile(
    rf"^(?:(?P<bought>{CARD}|{DEBIT}|{PLASTIC})|{TRANSFER})\s+(?!(?:de|vers|depuis|interne|permanent)\b)",
    re.IGNORECASE)
BACK = re.compile(r"\s+(?:cb\*\d+|carte\s+\d{8,}|(?:motif|id):.*|ec\s+\d{8}\s.*)$", re.IGNORECASE)
# What a bank books for itself: loans, fees, interest.
OWN = re.compile(
    r"^(?:pr[eê]t\s+(?:immo\w*|conso\w*|personnel|\d)|[eé]ch[eé]ance\s+(?:de\s+)?pr[eê]t|remboursement\s+(?:de\s+)?pr[eê]t"
    r"|cotisation\s+(?:mensuelle|carte|compte|option)|frais\s+(?:de\s+)?(?:tenue|compte|bancaires?)|abon(?:nement|t)?\s+lcl"
    r"|int[eé]r[eê]ts\s+(?:d[eé]biteurs|cr[eé]diteurs|\d)|kontof[uü]hrung\w*|kontoabschluss|entgeltabschluss|zinsabschluss"
    r"|darlehens?(?:rate|zinsen)|kontoabrechnung|abschluss|rechnungsabschluss|zinsen|kapitalertrags?steuer"
    r"|solidarit[aä]tszuschlag|(?:loan|mortgage) (?:payment|instalment)|account fee|debit interest)\b", re.IGNORECASE)
# Banknotes from a machine or a counter.
CASH = re.compile(
    r"^(?:carte\s+x\d+\s+)?(?:cb\s+)?retrait\s+(?:dab|visa|mastercard|carte|du)\b|\bret\s+dab\b|^auszahlung\s+gaa\b"
    r"|\b(?:geldautomat|geldausgabeautomat|bargeldauszahlung|bargeldabhebung|bargeldbezug)\b|^barauszahlung\b|\bec-ga\b"
    r"|^(?:(?:\d{6}\s+)?cb\*+\d+\s+)?atm\b|\b(?:atm|cash)\s+withdrawal\b", re.IGNORECASE)
CLOSING = re.compile(r"^(saldo der abschlussposten)\b.*", re.IGNORECASE | re.DOTALL)
DUE = re.compile(r"\s+[eé]ch(?:\.|[eé]ance)?\s+(?:du\s+)?\d\d/\d\d(?:/\d{2,4})?$", re.IGNORECASE)


def is_cash(*texts):
    return any(CASH.search(text) for text in texts)


def by_bank(name):
    """The other side of this payment is the bank of the account."""
    return bool(OWN.match(name) or CLOSING.match(name))


@lru_cache(50_000)
def plain_name(name):
    """“VIR SEPA PINEWOOD BANK” is Pinewood Bank. What would leave no name stays as it is."""
    name, found = CLOSING.sub(r"\1", name), FRONT.match(name)
    if not found:
        return DUE.sub("", name)
    rest = BACK.sub("", name[found.end():]).strip(" -,")
    return rest if re.search(r"[^\W\d_]{2}", rest) else name


def payment_kind(name):
    """"bought" for cards and direct debits, which only companies take, "sent" for transfers, or None."""
    found = FRONT.match(name)
    return ("bought" if found["bought"] else "sent") if found else None
