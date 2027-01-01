"""What sources report next to the ledger: nothing twice, nothing lost, nothing invented."""

import os
import random
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

import pytest

from fuffies.feed import Feed
from fuffies.ledger import Ledger
from fuffies.sources import Found, Price, Row, Statement, Wallet
from fuffies.store import Store
from fuffies.views import Views

ACCOUNT, SAVINGS = "Assets:Fernbank:Checking", "Assets:Fernbank:Savings"
IBAN, OTHER = "DE89370400440532013000", "DE02120300000000202051"
TODAY = date(2026, 6, 30)


def day(n):
    return date(2026, 6, 1) + timedelta(days=n)


def ledger_of(tmp_path, rows, opening="100.00", name="main.beancount"):
    """rows: (day, amount, payee, note)"""
    text = ['option "operating_currency" "EUR"']
    text += [f"2020-01-01 open {a}" for a in (
        ACCOUNT, SAVINGS, "Equity:Opening-Balances", "Expenses:Groceries", "Expenses:Uncategorized",
        "Income:Uncategorized")]
    text.append(f'2020-01-01 * "Opening"\n  {ACCOUNT}  {opening} EUR\n  Equity:Opening-Balances')
    for n, (when, amount, payee, note) in enumerate(rows):
        other = "Income:Uncategorized" if Decimal(amount) > 0 else "Expenses:Groceries"
        text.append(f'{when} * "{payee}" "{note}"\n  id: "b{n}-{when}-{amount}"\n  {ACCOUNT}  {amount} EUR\n  {other}')
    path = tmp_path / name
    path.write_text("\n\n".join(text) + "\n")
    return Ledger(path)


@pytest.fixture
def feed(tmp_path):
    feed = Feed(Store(tmp_path / "fuffies.db"))
    feed.bank = feed.add_source("fints", "Bank", {})
    return feed


def take(feed, rows, balance=None, since=None, source=None, key=IBAN, account=ACCOUNT, until=None, whole=True):
    since = since or (min(r.day for r in rows) if rows else None)
    feed.take(source or feed.bank, Found([Statement(
        key, "Checking", rows, since if whole else None, until,
        None if balance is None else Decimal(balance))]), TODAY)
    feed.assign(source or feed.bank, key, account)


def shown(feed, ledger):
    return [(b.day, b.amount, b.payee) for b in feed.overlay(ledger, TODAY).live.bookings]


def report(feed, ledger, source=None, key=IBAN):
    return feed.overlay(ledger, TODAY).reports[source or feed.bank, key]


SHOP = Row(day(3), Decimal("-10.00"), "Corner Shop", "card payment")
BAKER = Row(day(5), Decimal("-4.20"), "Bakery", "bread")


def test_new_bookings_come_on_top_of_the_ledger(feed, tmp_path):
    ledger = ledger_of(tmp_path, [(day(3), "-10.00", "Corner Shop", "card payment")])
    take(feed, [SHOP, BAKER], "85.80")
    assert shown(feed, ledger) == [(day(5), Decimal("-4.20"), "Bakery")]
    assert report(feed, ledger).difference == 0
    views = Views(ledger, feed.store.decided(), feed.overlay(ledger, TODAY).live, TODAY)
    assert views.balance(ACCOUNT) == Decimal("85.80")


def test_the_same_report_twice_changes_nothing(feed, tmp_path):
    ledger = ledger_of(tmp_path, [])
    take(feed, [SHOP, BAKER])
    before = feed.rows(feed.bank, IBAN)
    take(feed, [BAKER, SHOP])
    assert feed.rows(feed.bank, IBAN) == before
    assert len(shown(feed, ledger)) == 2


def test_two_equal_purchases_are_two(feed, tmp_path):
    take(feed, [SHOP, SHOP])
    assert len(shown(feed, ledger_of(tmp_path, []))) == 2
    assert len(shown(feed, ledger_of(tmp_path, [(day(4), "-10.00", "CORNER SHOP 12", "")], name="b.beancount"))) == 1


def test_export_with_another_day_and_text_replaces_the_live_one(feed, tmp_path):
    take(feed, [SHOP], "90.00")
    live = feed.overlay(ledger_of(tmp_path, []), TODAY).live.bookings[0]
    feed.store.choose(live.id, "Groceries")
    later = ledger_of(tmp_path, [(day(5), "-10.00", "CORNERSHOP GMBH", "ref 8812")], name="b.beancount")
    overlay = feed.overlay(later, TODAY)
    assert overlay.live.bookings == []
    assert overlay.live.was == {later.bookings[-1].id: live.id}
    views = Views(later, feed.store.decided(), overlay.live, TODAY)
    assert views.by_id[later.bookings[-1].id].splits[0].category == "Groceries"  # the user's choice came along


def test_booking_the_bank_took_back_goes(feed, tmp_path):
    ledger = ledger_of(tmp_path, [])
    take(feed, [SHOP, BAKER])
    take(feed, [SHOP], since=day(1))
    assert shown(feed, ledger) == [(day(3), Decimal("-10.00"), "Corner Shop")]
    take(feed, [], whole=False)  # an empty list of a bank that failed says nothing
    assert len(shown(feed, ledger)) == 1


def test_booking_older_than_the_list_stays(feed, tmp_path):
    take(feed, [SHOP, BAKER])
    take(feed, [Row(day(20), Decimal("-1.00"), "Kiosk")])
    assert len(shown(feed, ledger_of(tmp_path, []))) == 3


def test_pending_becomes_final_once(feed, tmp_path):
    ledger = ledger_of(tmp_path, [])
    take(feed, [Row(day(3), Decimal("-10.00"), "Corner Shop", pending=True)])
    name = feed.overlay(ledger, TODAY).live.bookings[0].id
    take(feed, [Row(day(4), Decimal("-10.00"), "Corner Shop", "card payment 4411")], since=day(1))
    assert [b.id for b in feed.overlay(ledger, TODAY).live.bookings] == [name]


def test_two_sources_for_one_account(feed, tmp_path):
    ledger = ledger_of(tmp_path, [])
    files = feed.add_source("files", "Files", {})
    take(feed, [SHOP, BAKER], "85.80")
    take(feed, [Row(day(2), Decimal("-10.00"), "CORNER SHOP", "statement text")], source=files)
    assert sorted(a for _, a, _ in shown(feed, ledger)) == [Decimal("-10.00"), Decimal("-4.20")]


def test_balance_tells_two_equal_amounts_days_apart(feed, tmp_path):
    ledger = ledger_of(tmp_path, [(day(1), "-10.00", "Corner Shop", "")])
    late = Row(day(10), Decimal("-10.00"), "Corner Shop")
    take(feed, [late], "80.00")  # both happened
    assert len(shown(feed, ledger)) == 1
    take(feed, [late], "90.00")  # one booking with two dates
    assert shown(feed, ledger) == []


def test_rows_the_better_list_denies_are_left_out_and_counted(feed, tmp_path):
    ledger = ledger_of(tmp_path, [(day(1), "-1.00", "A", ""), (day(25), "-2.00", "B", "")])
    take(feed, [Row(day(10), Decimal("-7.00"), "Ghost")], "97.00")
    assert shown(feed, ledger) == []
    assert report(feed, ledger).left_out == 1
    take(feed, [Row(day(10), Decimal("-7.00"), "Ghost")], "90.00")  # the bank's balance says it is real
    assert len(shown(feed, ledger)) == 1


def test_a_balance_that_is_ahead_of_its_transactions_counts(feed, tmp_path):
    ledger = ledger_of(tmp_path, [(day(3), "-10.00", "Market", "")])
    balance = lambda: Views(ledger, live=feed.overlay(ledger, TODAY).live, today=TODAY).accounts()[0]  # noqa: E731
    take(feed, [Row(day(3), Decimal("-10.00"), "Market")], "90.00")
    assert (balance()["balance"], balance()["unlisted"]) == (90, 0)
    take(feed, [Row(day(3), Decimal("-10.00"), "Market")], "1090.00")
    assert (balance()["balance"], balance()["unlisted"]) == (1090, 1000)
    take(feed, [Row(day(3), Decimal("-10.00"), "Market"), Row(day(6), Decimal("1000.00"), "Somebody")], "1090.00")
    assert (balance()["balance"], balance()["unlisted"], balance()["pending"]) == (1090, 0, 1000)
    # One that the bank counts already, although it is not final.
    take(feed, [Row(day(3), Decimal("-10.00"), "Market"), Row(day(6), Decimal("1000.00"), "Somebody"),
                Row(day(7), Decimal("-5.00"), "Cafe", pending=True)], "1085.00")
    assert (balance()["balance"], balance()["unlisted"]) == (1085, 0)


def test_the_balance_of_a_connection_that_fell_behind_does_not_count(feed, tmp_path):
    take(feed, [Row(day(3), Decimal("-10.00"), "Market")], "90.00")
    ledger = ledger_of(tmp_path, [(day(3), "-10.00", "Market", ""), (day(20), "-30.00", "Market", "")])
    assert feed.overlay(ledger, TODAY).live.unlisted == {}


def test_money_from_oneself_is_no_income(feed, tmp_path):
    path = tmp_path / "main.beancount"
    ledger_of(tmp_path, [])
    with path.open("a") as file:
        for n in range(3):
            file.write(f'\n{day(n)} * "Ida Example" "Savings"\n  {SAVINGS}  -5.00 EUR\n  {ACCOUNT}  5.00 EUR\n')
    ledger = Ledger(path)
    take(feed, [Row(day(9), Decimal("700.00"), "Ida Example")])
    assert [(b.kind, b.own, b.splits) for b in feed.overlay(ledger, TODAY).live.bookings] == [("unmatched", True, [])]
    take(feed, [Row(day(8), Decimal("-700.00"), "Ida Example", iban=IBAN)], key=OTHER, account=SAVINGS)
    assert [b.kind for b in feed.overlay(ledger, TODAY).live.bookings] == ["transfer"]


@pytest.mark.parametrize(("name", "kinds"), [("Ida Example", ["transfer"]), ("Market", ["expense", "unmatched"])])
def test_two_sides_that_only_name_the_user(feed, tmp_path, name, kinds):
    ledger_of(tmp_path, [])
    path = tmp_path / "main.beancount"
    with path.open("a") as file:
        for n in range(3):
            file.write(f'\n{day(n)} * "Ida Example" "Savings"\n  {SAVINGS}  -5.00 EUR\n  {ACCOUNT}  5.00 EUR\n')
    take(feed, [Row(day(9), Decimal("700.00"), "Ida Example")])
    take(feed, [Row(day(8), Decimal("-700.00"), name)], key=OTHER, account=SAVINGS)
    found = feed.overlay(Ledger(path), TODAY).live.bookings
    assert sorted(b.kind for b in found) == kinds
    assert sum(n for b in found for n in b.effect.values()) == 0


def test_cash_that_became_coins_or_came_from_another_account(feed, tmp_path):
    take(feed, [Row(day(3), Decimal("100.00"), note="Deposit", became="own"),
                Row(day(4), Decimal("-50.00"), note="Buy", became="coins")])
    found = feed.overlay(ledger_of(tmp_path, []), TODAY).live.bookings
    assert [(b.kind, b.splits, b.effect) for b in found] == [
        ("unmatched", [], {ACCOUNT: 100}), ("invest", [], {ACCOUNT: -50})]


def test_cash_that_became_a_share_is_no_spending(feed, tmp_path):
    path = tmp_path / "main.beancount"
    ledger_of(tmp_path, [])
    with path.open("a") as file:
        file.write(f'\n2020-01-01 open Assets:Broker:Shares\n{day(1)} * "Shares"\n'
                   f'  Assets:Broker:Shares  2 XX0000000001 {{10.00 EUR}}\n  {ACCOUNT}  -20.00 EUR\n')
    ledger = Ledger(path)
    take(feed, [Row(day(9), Decimal("-30.00"), "Shares", became="XX0000000001")])
    live = feed.overlay(ledger, TODAY).live
    assert [(b.kind, b.splits) for b in live.bookings] == [("invest", [])]
    views = Views(ledger, live=live, today=TODAY)
    assert views.balance("Assets:Broker:Shares") == 50 and views.summary("2026-06")["spent"] == 0


def test_a_difference_is_told(feed, tmp_path):
    take(feed, [SHOP], "50.00")
    assert report(feed, ledger_of(tmp_path, [])).difference == Decimal("-40.00")


def test_transfer_between_own_accounts_is_one_booking(feed, tmp_path):
    ledger = ledger_of(tmp_path, [])
    take(feed, [Row(day(3), Decimal("-50.00"), "Me", "saving", iban=OTHER)])
    take(feed, [Row(day(4), Decimal("50.00"), "Me", "saving", iban=IBAN)], key=OTHER, account=SAVINGS)
    overlay = feed.overlay(ledger, TODAY)
    (booking,) = overlay.live.bookings
    assert booking.kind == "transfer" and booking.accounts == [ACCOUNT, SAVINGS]
    views = Views(ledger, feed.store.decided(), overlay.live, TODAY)
    assert (views.balance(ACCOUNT), views.balance(SAVINGS)) == (Decimal("50.00"), Decimal("50.00"))


def waiting(tmp_path):
    """A ledger that has one side of a transfer and waits for the other bank's export."""
    ledger_of(tmp_path, [])
    path = tmp_path / "main.beancount"
    path.write_text(path.read_text() + f"""
2020-01-01 open Equity:Unmatched:InTransit
{day(3)} * "Me" "saving"
  id: "half"
  {ACCOUNT}  -50.00 EUR
  Equity:Unmatched:InTransit
""")
    return Ledger(path)


def test_the_other_side_of_a_transfer_the_ledger_waits_for(feed, tmp_path):
    ledger = waiting(tmp_path)
    take(feed, [Row(day(3), Decimal("-50.00"), "Me", "saving", iban=OTHER)])  # tells whose account it went to
    take(feed, [Row(day(4), Decimal("50.00"), "", "INSTANT TRANSFER ME")], key=OTHER, account=SAVINGS)
    overlay = feed.overlay(ledger, TODAY)
    views = Views(ledger, feed.store.decided(), overlay.live, TODAY)
    (booking,) = [b for b in views.bookings if b.kind != "opening"]
    assert (booking.kind, booking.payee, booking.accounts) == ("transfer", "Me", [ACCOUNT, SAVINGS])
    assert views.booking("half") is booking
    assert (views.balance(ACCOUNT), views.balance(SAVINGS)) == (Decimal("50.00"), Decimal("50.00"))
    assert views.summary("2026-06")["income"] == 0


def test_the_same_amount_alone_makes_no_transfer(feed, tmp_path):
    ledger = waiting(tmp_path)
    take(feed, [Row(day(4), Decimal("50.00"), "Aunt", "birthday")], key=OTHER, account=SAVINGS)
    (booking,) = feed.overlay(ledger, TODAY).live.bookings
    assert booking.kind == "income" and not feed.overlay(ledger, TODAY).live.settled


def test_account_without_a_ledger(feed, tmp_path):
    empty = Ledger(tmp_path / "missing.beancount")
    take(feed, [SHOP, BAKER], "500.00")
    views = Views(empty, feed.store.decided(), feed.overlay(empty, TODAY).live, TODAY)
    assert views.balance(ACCOUNT) == Decimal("500.00")
    assert [a["id"] for a in views.accounts()] == [ACCOUNT]


def test_ignored_and_new_accounts_show_nothing(feed, tmp_path):
    ledger = ledger_of(tmp_path, [])
    for account in (None, ""):
        take(feed, [SHOP], account=account)
        assert shown(feed, ledger) == []


def test_wallet_counts_back(feed, tmp_path):
    feed.take(feed.bank, Found(wallets=[Wallet("w", "Cold", "BTC", Decimal("0.5"), [
        Row(day(1), Decimal("0.2")), Row(day(4), Decimal("0.3"))])]), TODAY)
    feed.assign(feed.bank, "w", "w")
    (wallet,) = feed.overlay(ledger_of(tmp_path, []), TODAY).live.wallets
    assert wallet["days"] == [(day(1).isoformat(), Decimal("0.2")), (day(4).isoformat(), Decimal("0.5"))]


def test_coins_the_ledger_already_counts(feed, tmp_path):
    path = tmp_path / "coins.beancount"
    path.write_text('''option "operating_currency" "EUR"
2020-01-01 open Assets:Vault:Coins
2020-01-01 open Equity:Opening-Balances
2026-03-01 price BTC 50000.00 EUR
2026-03-01 * "Bought"
  Assets:Vault:Coins  2 BTC {30000.00 EUR}
  Equity:Opening-Balances
''')
    ledger = Ledger(path)

    def views():
        return Views(ledger, live=feed.overlay(ledger, TODAY).live, today=TODAY)

    def held():
        (account,) = [a for a in views().accounts() if a["id"] == "Assets:Vault:Coins"]
        return account["balance"], [(h["units"], h["cost"]) for h in account["holdings"]]
    assert held() == (100000, [(2, 60000)])
    feed.take(feed.bank, Found(wallets=[Wallet("w", "Cold", "BTC", Decimal("2.5"), [
        Row(date(2026, 5, 10), Decimal("0.4")), Row(date(2026, 6, 10), Decimal("0.1"))])]), TODAY)
    feed.assign(feed.bank, "w", "w")
    assert held() == (100000, [(2, 60000)]) and views().own() == 225000  # a wallet of its own, on top
    feed.assign(feed.bank, "w", "Assets:Vault:Coins")
    assert held() == (125000, [(2.5, 85000)]) and views().own() == 125000
    invested = {m["month"]: m["invested"] for m in views().wealth("2026-03")}
    assert invested == {"2026-03": 100000, "2026-04": 100000, "2026-05": 120000, "2026-06": 125000}
    feed.take(feed.bank, Found(wallets=[Wallet("w", "Cold", "BTC", Decimal(2))]), TODAY)
    assert held() == (100000, [(2, 60000)])  # the same amount: what it cost is known again
    feed.take(feed.bank, Found(wallets=[Wallet("w", "Cold", "BTC", Decimal(0))]), TODAY)
    assert held() == (0, [])
    feed.assign(feed.bank, "w", "")
    assert held() == (100000, [(2, 60000)]) and views().own() == 100000


@pytest.mark.parametrize("seed", range(int(os.environ.get("SEEDS", "6"))))
def test_random_banks_never_show_a_booking_twice(tmp_path, seed):
    """A bank with equal amounts, shifted days and changed texts; exports that follow later."""
    r = random.Random(seed)  # noqa: S311
    feed = Feed(Store(tmp_path / "fuffies.db"))
    feed.bank = feed.add_source("fints", "Bank", {})
    truth = sorted((r.randrange(29), Decimal(r.choice([-5, -5, -10, -10, 20, r.randint(-90, -1)])),
                    r.choice(["Shop", "Baker", "Kiosk", "Cafe"])) for _ in range(r.randint(5, 40)))
    truth = [(n, amount, f"{who} {k}") for k, (n, amount, who) in enumerate(truth)]
    exported = 0
    for now in range(3, 30, 3):
        listed = [Row(day(n), amount, who.upper(), f"note {who}") for n, amount, who in truth if now - 14 <= n <= now]
        booked = [t for t in truth if t[0] <= now]
        balance = Decimal(100) + sum(t[1] for t in booked)
        take(feed, listed, str(balance), since=day(max(0, now - 14)))
        if r.random() < .5:
            exported = now
        rows = [(day(min(28, n + r.choice([0, 0, 1]))), amount, who, "") for n, amount, who in truth if n <= exported]
        ledger = ledger_of(tmp_path, rows)
        overlay = feed.overlay(ledger, TODAY)
        got = Counter(b.amount for b in overlay.live.bookings) + Counter(Decimal(x[1]) for x in rows)
        assert got == Counter(t[1] for t in booked), (seed, now, exported)
        assert overlay.reports[feed.bank, IBAN].difference == 0


def test_a_closed_account_is_not_compared_with_the_bank(feed, tmp_path):
    ledger = ledger_of(tmp_path, [(day(3), "-90.00", "Closing", "")])
    take(feed, [SHOP], "70.00")
    assert report(feed, ledger).difference is not None
    path = tmp_path / "main.beancount"
    path.write_text(path.read_text() + f"\n2026-06-29 close {ACCOUNT}\n")
    assert report(feed, Ledger(path)).difference is None


def test_left_is_what_came_in_minus_what_was_spent(feed, tmp_path):
    rows = [(date(2026, m, 1), "1000", "Work", "salary") for m in (1, 2, 3, 4)]
    rows += [(date(2026, 4, 2), "5000", "Work", "bonus"), (date(2026, 4, 3), "-1200", "Shop", ""),
             (date(2026, 5, 3), "-300", "Shop", ""), (date(2026, 6, 3), "-200", "Shop", "")]
    ledger = ledger_of(tmp_path, rows)

    def left(month, today=TODAY):
        found = Views(ledger, feed.store.decided(), today=today).summary(month)
        return found["left"], found["allowanceSource"]
    assert left("2026-04") == (4800, "income")  # the bonus counts
    assert left("2026-05") == (-300, "income")  # nothing came in
    assert left("2026-06") == (800, "usual")  # the salary may still come
    assert left("2026-04", date(2026, 4, 20)) == (4800, "income")


def test_what_made_a_month_more_expensive(feed, tmp_path):
    rows = [(date(2026, 1, 31), "-300", "Shop", ""), (date(2026, 2, 5), "-300", "Shop", ""),
            (date(2026, 4, 3), "-500", "Shop", ""), (date(2026, 5, 20), "-30", "Shop", "")]

    def month(name, today=TODAY):
        found = Views(ledger_of(tmp_path, rows), feed.store.decided(), today=today).summary(name)
        return found["usualByNow"], [(c["id"], c["by"]) for c in found["changes"]]
    assert month("2026-04") == (200, [("Groceries", 300)])  # all of January counts, though April is shorter
    assert month("2026-05") == (266.67, [("Groceries", -236.67)])
    assert month("2026-06") == (176.67, [("Groceries", -176.67)])  # nothing spent at all
    assert month("2026-05", date(2026, 5, 2))[0] == 0  # a month that goes on: only up to the same day


def test_what_a_coin_cost_when_the_amount_moved():
    from fuffies.views import cost_now
    held, cost, price = Decimal(2), Decimal(600), Decimal(500)
    assert cost_now(held, cost, Decimal("2.1"), price) == 650  # more than booked: at today's price, no gain
    assert cost_now(held, cost, Decimal("1.5"), price) == 450  # sold a quarter
    assert cost_now(held, cost, Decimal(3), price) is None and cost_now(held, None, Decimal("2.1"), price) is None


# --- an account money only passes through -----------------------------------

PAYPAL = "Assets:PayPal"


def through(feed, shops, extra=()):
    """What PayPal reports: each payment and, the same day, the money for it from the bank."""
    rows = [r for n, amount, shop in shops for r in (
        Row(day(n), Decimal(amount), shop), Row(day(n), -Decimal(amount), ""))]
    source = feed.add_source("browser", "PayPal", {})
    take(feed, [*rows, *extra], source=source, key="paypal", account=PAYPAL, whole=False)
    return source


SHOPS = [(1, "-20.00", "Book corner"), (5, "-7.50", "Cinema"), (9, "-12.00", "Hotel Seeblick"), (12, "-3.99", "Kiosk")]


def test_a_payment_through_paypal_is_not_counted_twice(feed, tmp_path):
    ledger = ledger_of(tmp_path, [
        (day(3), "-20.00", "PayPal (merchant unknown)", ""), (day(6), "-7.50", "PAYPAL *CINEMA", ""),
        (day(11), "-12.00", "Hotel Seeblick", "PayPal"), (day(14), "-3.99", "PayPal", ""),
        (day(12), "-20.00", "Greengrocer", "")])
    source = through(feed, SHOPS)
    overlay = feed.overlay(ledger, TODAY)
    assert overlay.live.bookings == [] and overlay.reports[source, "paypal"].provisional == 0
    views = Views(ledger, None, overlay.live, TODAY)
    assert sorted(b.payee for b in views.bookings if b.kind == "expense") == [
        "Book corner", "Greengrocer", "Hotel Seeblick", "Kiosk", "PAYPAL *CINEMA"]
    # A choice made while only PayPal knew of it stays with the bank's booking.
    first = next(b for b in views.bookings if b.payee == "Book corner")
    assert any(r.id in views.names_of(first) for r in feed.rows(source, "paypal"))


def test_a_payment_through_paypal_the_bank_does_not_have_yet(feed, tmp_path):
    ledger = ledger_of(tmp_path, [(day(n + 2), a, "PayPal", "") for n, a, _ in SHOPS])
    through(feed, [*SHOPS, (28, "-50.00", "Florist")])
    kinds = {(b.kind, b.payee, b.amount) for b in feed.overlay(ledger, TODAY).live.bookings}
    assert kinds == {("expense", "Florist", Decimal("-50.00")), ("unmatched", "", Decimal("50.00"))}
    # Then a connection reports the debit.
    take(feed, [Row(day(29), Decimal("-50.00"), "PayPal Europe")], whole=False)
    overlay = feed.overlay(ledger, TODAY)
    (one,) = overlay.live.bookings
    assert one.effect == {ACCOUNT: Decimal("-50.00")} and overlay.live.names == {one.id: "Florist"} | {
        i: n for i, n in overlay.live.names.items() if i != one.id}


@pytest.mark.parametrize(("others", "left"), [([], 0), ([(day(16), "30.00", "Somebody", "")], 2)])
def test_a_refund_that_went_on_to_the_bank(feed, tmp_path, others, left):
    ledger = ledger_of(tmp_path, [(day(17), "30.00", "Transfer", ""), *others])
    through(feed, SHOPS, [Row(day(15), Decimal("30.00"), "Bookshop"), Row(day(15), Decimal("-30.00"), "")])
    live = feed.overlay(ledger, TODAY).live.bookings
    assert sum(abs(b.amount) == 30 for b in live) == left  # two of them: nobody knows which


def test_the_same_amount_at_a_bank_that_pays_nothing_through_paypal(feed, tmp_path):
    ledger = ledger_of(tmp_path, [(day(2), "-20.00", "Greengrocer", "")])
    through(feed, SHOPS)
    assert sum(b.kind == "expense" for b in feed.overlay(ledger, TODAY).live.bookings) == 4


def test_an_ordinary_account_is_none_that_money_passes_through(feed, tmp_path):
    ledger = ledger_of(tmp_path, [(day(n), a, "PayPal", "") for n, a, _ in SHOPS])
    rows = [Row(day(n), Decimal(a), shop) for n, a, shop in SHOPS] + [
        Row(day(n), Decimal(100 + n), "Somebody") for n in range(4)] + [Row(day(1), Decimal("20.00"), "Refund")]
    take(feed, rows, source=feed.add_source("files", "Other", {}), key=OTHER, account=SAVINGS, whole=False)
    assert len(feed.overlay(ledger, TODAY).live.bookings) == len(rows)


def test_an_old_account_with_missing_months_and_an_end(feed, tmp_path):
    """Every statement tells a balance, and nothing is left after the day it was closed."""
    ledger = ledger_of(tmp_path, [])
    folder, old = feed.add_source("folder", "Folder", {}), "Assets:Fernbank:Old"
    for month, amount, balance in ((1, "50", "50"), (3, "-10", "240"), (4, "5", "245")):
        first = date(2026, month, 1)
        feed.take(folder, Found([Statement(OTHER, "Old", [Row(first, Decimal(amount), "Shop")], first,
                                           first + timedelta(days=27), Decimal(balance),
                                           first + timedelta(days=27))]), TODAY)
    feed.assign(folder, OTHER, old)
    store = Store(tmp_path / "views.db")

    def views():
        return Views(ledger, store.decided(), feed.overlay(ledger, TODAY).live, TODAY)

    months = ("2025-12", "2026-01", "2026-02", "2026-03", "2026-04", "2026-05", None)
    assert [views().balance(old, m) for m in months] == [0, 50, 50, 240, 245, 245, 245]
    feed.assign(folder, OTHER, old, date(2026, 5, 20))
    assert [views().balance(old, m) for m in months] == [0, 50, 50, 240, 245, 0, 0]
    account = next(a for a in views().accounts() if a["id"] == old)
    assert account["closed"] and not account["inLedger"]


def test_a_card_that_topped_up_paypal_is_no_second_purchase(feed, tmp_path):
    """The ledger has the purchase and waits for the bank that paid. Only a name proves that it is this one."""
    path = tmp_path / "main.beancount"
    path.write_text("""
option "operating_currency" "EUR"
2020-01-01 open Assets:PayPal
2020-01-01 open Equity:Unmatched:Funding
2020-01-01 open Expenses:Groceries
2026-06-02 * "Corner Shop GmbH" ""
  id: "a"
  Assets:PayPal  -20.00 EUR
  Expenses:Groceries
2026-06-02 * "Deposit" ""
  id: "b"
  Assets:PayPal  20.00 EUR
  Equity:Unmatched:Funding
2026-06-02 * "Lamps" ""
  id: "c"
  Assets:PayPal  -30.00 EUR
  Expenses:Groceries
2026-06-02 * "Deposit" ""
  id: "d"
  Assets:PayPal  30.00 EUR
  Equity:Unmatched:Funding
2026-06-02 * "Books" ""
  id: "e"
  Assets:PayPal  -40.00 EUR
  Expenses:Groceries
2026-06-02 * "Deposit" ""
  id: "f"
  Assets:PayPal  40.00 EUR
  Equity:Unmatched:Funding
""")
    ledger = Ledger(path)
    take(feed, [Row(day(3), Decimal(-20), "0815 Corner Shop"), Row(day(4), Decimal(-30), "PAYPAL *X 35314369001"),
                Row(day(4), Decimal(-40), "Somebody else")], account="Assets:Fernbank:Old")
    live = feed.overlay(ledger, TODAY).live.bookings
    assert sorted((int(b.amount), b.kind) for b in live) == [(-40, "expense"), (20, "transfer"), (30, "transfer")]


def test_prices_of_what_was_bought(feed, tmp_path):
    def trade(when, *postings):
        return f'{when} * "Broker" "x"\n' + "".join(f"  {p}\n" for p in postings)
    ledger_of(tmp_path, [])
    path = tmp_path / "main.beancount"
    path.write_text(path.read_text() + "2024-01-01 open Assets:Broker:Depot\n2024-01-01 open Assets:Wallet:Coins\n"
                    + trade("2026-01-05", "Assets:Broker:Depot  2 ABC {10.00 EUR}", f"{ACCOUNT}  -20 EUR")
                    + trade("2026-02-05", "Assets:Broker:Depot  1 ABC {12.00 EUR}", f"{ACCOUNT}  -12 EUR")
                    + trade("2026-02-06", "Assets:Broker:Depot  0.001 ABC {20.00 EUR}", f"{ACCOUNT}  -0.02 EUR")
                    + trade("2026-02-07", "Assets:Broker:Depot  -1 ABC {12.00 EUR}",
                            "Assets:Wallet:Coins  1 ABC {12.00 EUR}")
                    + "2026-02-05 price ABC 12.50 EUR\n")
    ledger = Ledger(path)
    assert ledger.since["ABC"] == "2026-01-05"
    views = Views(ledger, feed.store.decided(), feed.overlay(ledger, TODAY).live, TODAY)
    assert views.prices("ABC")["prices"] == [["2026-01-05", 10.0], ["2026-02-05", 12.5]]
    feed.take(1, Found(prices=[Price("ABC", Decimal("13"), date(2026, 3, 1))]))
    views = Views(ledger, feed.store.decided(), feed.overlay(ledger, TODAY).live, TODAY)
    assert views.prices("ABC")["prices"][-1] == ["2026-03-01", 13.0]
    assert views.prices("nothing")["prices"] == []


def test_a_live_purchase_of_a_coin_is_shown_by_its_name(feed, tmp_path):
    ledger = ledger_of(tmp_path, [])
    take(feed, [Row(day(3), Decimal(-50), note="Bought 0.0012 BTC", became="coins BTC 0.0012")])
    views = Views(ledger, feed.store.decided(), feed.overlay(ledger, TODAY).live, TODAY)
    found, = views.search(text="bitcoin", kind="invest")["bookings"]
    assert found["traded"] == {"currency": "BTC", "name": "Bitcoin", "units": 0.0012,
                               "icon": "/s/-/icons/coins/btc.svg"}
