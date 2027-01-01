"""Names without what a bank writes around them."""

import pytest

from fuffies.logos import could_be_person, famous
from fuffies.names import by_bank, payment_kind, plain_name


@pytest.mark.parametrize("name, plain", [
    ("VIR SEPA CENTURY 21 PINEWOOD", "CENTURY 21 PINEWOOD"), ("Prlv Sepa Fernbank Energy", "Fernbank Energy"),
    ("CARTE X1234 05/12 CORNER MARKET", "CORNER MARKET"), ("Carte 05/12/26 Corner Market Cb*1234", "Corner Market"),
    ("CB 051226 CB*123456789 CORNER MARKET", "CORNER MARKET"),
    ("VIR RECU 1234567890S DE: ROBIN EXAMPLE MOTIF: RENT", "ROBIN EXAMPLE"),
    ("PRELEVEMENT EUROPEEN 1234567890 DE: City Gym ID: XX00", "City Gym"),
    ("Lastschrift Einzug CORNER MARKET EC 12345678 99", "CORNER MARKET"),
    ("PRET IMMOBILIER ECH 05/12/26", "PRET IMMOBILIER"), ("VISA 1234 CORNER MARKET", "CORNER MARKET"),
    ("VISA PAYPAL *CORNER", "PAYPAL *CORNER"),
    # Nothing would be left, or it is no such prefix.
    ("VIR SEPA 123", "VIR SEPA 123"), ("VIR LOYER", "VIR LOYER"),
    ("Virement interne depuis Livret", "Virement interne depuis Livret"),
    ("Carte Blanche Bistro", "Carte Blanche Bistro"), ("Corner Market", "Corner Market"), ("", "")])
def test_plain_names(name, plain):
    assert plain_name(name) == plain


def test_logos_see_the_plain_name():
    assert famous("VIR SEPA CENTURY 21 PINEWOOD") == "century21.fr"
    assert famous("Century Cinema") is None
    assert famous("GOOGLE *YouTubePremium") == "youtube.com" and famous("GOOGLE *Something") == "google.com"
    assert famous("Telefonica Germany GmbH + Co. OHG") == "o2online.de"
    # A first name alone says little, unless it was paid by card.
    assert famous("VISA PENNY PINEWOOD") and famous("Penny Example") is None


@pytest.mark.parametrize("name, kind, person", [
    ("VIR SEPA EXAMPLE", "sent", True), ("VIR SEPA ROBIN EXAMPLE", "sent", True),  # a surname alone is a person too
    ("VIR SEPA FERNBANK GMBH", "sent", False), ("PRLV SEPA CITY GYM PINEWOOD", "bought", False),
    ("CARTE X1234 05/12 CORNER MARKET", "bought", False), ("Example", None, False)])
def test_people_stay_private(name, kind, person):
    assert payment_kind(name) == kind and could_be_person(name) is person


def test_payments_to_the_bank_itself():
    assert by_bank("PRET IMMOBILIER ECH 05/12/26") and by_bank("COTISATION MENSUELLE CARTE 1234")
    assert not by_bank("Pret a Manger") and not by_bank("Corner Market")
