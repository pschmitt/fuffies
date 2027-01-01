"""Statements in PDF files that Fuffies reads by itself. All of them are invented."""

import io
from datetime import date
from decimal import Decimal

import pytest

from fuffies.documents import NoReader, Shelf, read
from fuffies.pay import clean_iban

MINE, SAVINGS, THEIRS = "DE89370400440532013000", "DE02120300000000202051", "DE02100500000054540402"
FRENCH = "FR7630006000011234567890189"


def pdf(*pages):
    """Pages of lines, a line is a list of (x, text); x below 0 is the right edge."""
    from reportlab.pdfgen.canvas import Canvas
    out = io.BytesIO()
    canvas = Canvas(out)
    for lines in pages:
        for n, line in enumerate(lines):
            for x, text in line:
                (canvas.drawRightString if x < 0 else canvas.drawString)(abs(x), 800 - 14 * n, text)
        canvas.showPage()
    canvas.save()
    return out.getvalue()


def one(*pages):
    [statement] = read("x.pdf", pdf(*pages)).statements
    return statement


def rows(statement):
    return [(r.day.isoformat(), str(r.amount), r.payee, r.note) for r in statement.rows]


def german(*bookings, closing="1.169,50", more=()):
    return [[(50, f"IBAN {MINE}")], [(50, "Kontoauszug vom 01.02.2026 bis 28.02.2026")],
            [(50, "Alter Saldo"), (-540, "1.200,00")], [(50, "Buchung"), (120, "Text"), (-540, "Betrag (EUR)")],
            *bookings, [(50, "Neuer Saldo"), (-540, closing)], *more]


SHOP = [(50, "03.02.2026"), (120, "Lastschrift Laden"), (-540, "-30,50")], [(120, "Rechnung 7"), (300, "vom 1,00")]


def test_signed_amounts_and_text():
    s = one(german(*SHOP))
    assert (s.key, s.balance, s.balance_day, s.since, s.currency) == (
        MINE, Decimal("1169.50"), date(2026, 2, 28), date(2026, 2, 1), "EUR")
    assert rows(s) == [("2026-02-03", "-30.50", "Lastschrift Laden", "Rechnung 7 vom 1,00")]


def test_what_does_not_add_up_is_refused():
    with pytest.raises(NoReader):
        one(german(*SHOP, closing="1.169,51"))
    # A booking without a day would be lost without a word if the sum did not tell.
    with pytest.raises(NoReader):
        one(german(*SHOP, [(120, "Gebühr"), (-540, "-1,00")], closing="1.168,50"))


def test_two_columns_without_years():
    head = [[(50, "du 31/12/2025 au 31/01/2026")], [(50, f"IBAN {FRENCH}")],
            [(50, "Date"), (120, "Libellé"), (430, "Débit"), (510, "Crédit")], [(50, "en euros")]]
    s = one([*head, [(50, "31/12"), (120, "ANCIEN SOLDE"), (-545, "1 000,00")],
             [(50, "31/12"), (120, "CARTE BOULANGERIE"), (-460, "4,20")], [(120, "PARIS")],
             [(50, "05/01"), (120, "VIREMENT RECU"), (-545, "2 000,00")]],
            [head[2], [(50, "06/01"), (120, "LOYER"), (-460, "1 500,80")],
             [(120, "TOTAUX"), (-460, "1 505,00"), (-545, "2 000,00")],
             [(120, "N O U V E A U  S O L D E"), (-545, "1 495,00")]])
    assert s.key == FRENCH
    assert rows(s) == [("2025-12-31", "-4.20", "CARTE BOULANGERIE", "PARIS"),
                       ("2026-01-05", "2000.00", "VIREMENT RECU", ""),
                       ("2026-01-06", "-1500.80", "LOYER", "")]


def test_a_debt_stays_a_debt():
    s = one([[(50, f"IBAN {FRENCH}")], [(50, "en euros")],
             [(50, "Date"), (120, "Libellé"), (430, "Débit"), (510, "Crédit")],
             [(120, "SOLDE PRECEDENT AU 31/12/2025"), (-460, "100,00")],
             [(50, "05/01/2026"), (120, "LOYER"), (-460, "50,00")],
             [(120, "NOUVEAU SOLDE AU 31/01/2026"), (-460, "150,00")]])
    assert (s.balance, s.balance_day) == (Decimal("-150.00"), date(2026, 1, 31))
    assert [r.amount for r in s.rows] == [Decimal("-50.00")]


def test_day_in_a_narrow_column_and_running_balance():
    booking = [[(50, "05 Jan.")], [(130, "Karte"), (200, "Kiosk"), (-450, "2,50 €"), (-540, "97,50 €")], [(50, "2026")],
               [(50, "06")], [(130, "Eingang")], [(50, "Jan."), (200, "Lohn"), (-450, "500,00 €"), (-540, "597,50 €")],
               [(130, "Danke")], [(50, "2026")]]
    s = one([[(50, "IBAN"), (100, MINE)], [(50, "ANFANGSSALDO"), (-540, "ENDSALDO")],
             [(-130, "100,00 €"), (-540, "597,50 €")],
             [(50, "DATUM"), (130, "TYP"), (400, "BETRAG"), (500, "SALDO")], *booking])
    assert [(r.day, r.amount) for r in s.rows] == [
        (date(2026, 1, 5), Decimal("-2.50")), (date(2026, 1, 6), Decimal("500.00"))]


def test_balance_under_its_name_in_english():
    s = one([[(50, f"IBAN: {MINE}")], [(400, "Balance on 1 Jan 2026")], [(-540, "1 000.00 EUR")],
             [(50, "05.01.2026"), (120, "Shop"), (-540, "-9.99 EUR")],
             [(50, "07.01.2026"), (120, "Pay"), (-540, "20.00 EUR")],
             [(400, "Balance on 31 Jan 2026")], [(-540, "1 010.01 EUR")]])
    assert [str(r.amount) for r in s.rows] == ["-9.99", "20.00"] and s.balance_day == date(2026, 1, 31)


def account(name, day, opening, amount, closing):
    return [[(50, name)], [(50, f"Alter Saldo 01.{day[3:]}"), (-540, opening)],
            [(50, day), (120, "Überweisung"), (-540, amount)], [(120, f"IBAN {THEIRS}")],
            [(50, f"Neuer Saldo 28.{day[3:]}"), (-540, closing)]]


def test_two_accounts_keep_their_own_numbers():
    overview = [[(50, "Girokonto"), (200, MINE), (-540, "+90,00")],
                [(50, "Tagesgeld"), (200, SAVINGS), (-540, "+510,00")]]
    both = [[(50, "Alle Beträge in EUR")], *account("Girokonto", "03.02.2026", "+100,00", "-10,00", "+90,00"),
            *account("Tagesgeld", "03.02.2026", "+500,00", "+10,00", "+510,00")]
    found = {s.key: s.balance for s in read("x.pdf", pdf([*overview, *both])).statements}
    assert found == {MINE: Decimal("90.00"), SAVINGS: Decimal("510.00")}
    # Without the overview only the IBAN of somebody else is there.
    with pytest.raises(NoReader):
        read("x.pdf", pdf(both))


def test_a_pocket_without_a_number_keeps_its_name():
    first = account("Girokonto", "03.02.2026", "+100,00", "-10,00", "+90,00")
    second = account("Kontoname: Rainy day", "03.02.2026", "+500,00", "+10,00", "+510,00")
    head = [[(50, "Alle Beträge in EUR")], [(50, f"IBAN: {MINE}")]]
    found = read("x.pdf", pdf([*head, *first], second)).statements
    assert [(s.key, s.name) for s in found] == [(MINE, "Account 3000"), ("file:Rainy day", "Rainy day")]
    with pytest.raises(NoReader):  # two of the same name could be mixed up
        read("x.pdf", pdf([*head, *first], second, second))


def test_no_account_no_statement():
    with pytest.raises(NoReader):
        one(german(*SHOP)[1:])


def test_a_letter_is_no_statement():
    with pytest.raises(NoReader):
        one([[(50, f"IBAN {MINE}")], [(50, "03.02.2026"), (120, "Ihre Karte kostet jetzt"), (-540, "9,99 €")]])


def test_waiting_files_are_read_again_when_fuffies_learned_more():
    content = pdf(german(*SHOP))
    memory = {"read": {Shelf.digest(content): {"waits": True, "statements": []}}}  # as an older version left it
    shelf = Shelf(memory)
    assert not shelf.has(Shelf.digest(content), None)
    assert shelf.add(Shelf.digest(content), "x.pdf", content, None) == ""
    assert len(shelf.statements()) == 1 and shelf.has(Shelf.digest(content), None)


def test_iban_has_the_length_of_its_country():
    with pytest.raises(ValueError, match="22 characters"):
        clean_iban("DE" + "893704004405320130")


def middle(*rows, closing, height=10):
    """A page whose cells stand in the middle of their row, as (day, kind, lines, amount)."""
    from reportlab.pdfgen.canvas import Canvas
    out = io.BytesIO()
    canvas, y = Canvas(out), 780
    canvas.setFont("Helvetica", height)
    for x, text in ((24, "Accounting period 1 Jan 2026 - 31 Jan 2026"), (400, "Balance on 1 Jan 2026 1 000.00 EUR")):
        canvas.drawString(x, y, text)
    y -= 40
    for x, text in ((24, "Booking Date"), (114, "Value Date"), (204, "Type"), (351, "Description"), (520, "Amount")):
        canvas.drawString(x, y, text)
    for day, kind, lines, amount in rows:
        y -= 11.6 * max(len(lines), len(kind)) / 2 + 12
        canvas.drawString(24, y, day)
        canvas.drawString(114, y, day)
        canvas.drawRightString(570, y, f"{amount} EUR")
        for x, cell in ((204, kind), (304, lines)):
            for n, text in enumerate(cell):
                canvas.drawString(x, y + 11.6 * ((len(cell) - 1) / 2 - n), text)
        y -= 11.6 * max(len(lines), len(kind)) / 2 + 2
    canvas.drawString(24, y - 40, f"Balance on 31 Jan 2026 {closing} EUR")
    canvas.drawString(24, y - 80, f"IBAN: {MINE}")
    canvas.save()
    return out.getvalue()


def test_cells_in_the_middle_of_their_row():
    """What stands above the day of a booking belongs to it, not to the one before."""
    content = middle(
        ("02.01.2026", ["SEPA Credit", "Transfer"], ["Rent January", "to Ada Beispiel", THEIRS], "-500.00"),
        ("03.01.2026", ["Card purchase"], ["CORNER SHOP", "FERNSTADT DE"], "-20.00"),
        ("04.01.2026", ["Card purchase"], ["BAKERY FERNSTADT DE"], "-3.00"),
        ("05.01.2026", ["SEPA Direct Debit"], ["Contract 77", "phone.example", "to Max Muster", MINE], "-10.00"),
        ("06.01.2026", ["SEPA Credit", "Transfer"], ["from Example Works", THEIRS], "1 200.00"), closing="1 667.00")
    s = one_of_bytes(content)
    assert (s.key, s.balance, s.balance_day) == (MINE, Decimal("1667.00"), date(2026, 1, 31))
    assert [(str(r.amount), r.payee, r.note, r.iban) for r in s.rows] == [
        ("-500.00", "Ada Beispiel", "Rent January SEPA Credit Transfer", THEIRS),
        ("-20.00", "CORNER SHOP FERNSTADT DE", "Card purchase", ""),
        ("-3.00", "BAKERY FERNSTADT DE", "Card purchase", ""),
        ("-10.00", "Contract 77 phone.example", "SEPA Direct Debit", ""),
        ("1200.00", "Example Works", "SEPA Credit Transfer", THEIRS)]


def one_of_bytes(content):
    [statement] = read("x.pdf", content).statements
    return statement
