"""Writes a made-up ledger: nobody's data, but every kind of booking."""

import random
import sys
from datetime import date, timedelta
from pathlib import Path

SHOPS = [("Corner Market", "Groceries", 12, 70, 9), ("Bean & Leaf", "Restaurants", 4, 28, 7),
         ("City Transit", "Transport", 3, 49, 3), ("Paper Lantern Books", "Shopping", 9, 60, 2),
         ("Northlight Cinema", "Entertainment", 11, 30, 1), ("Old Town Pharmacy", "HealthAndDrugstore", 5, 35, 1)]
OPENS = ["Assets:Fernbank:Checking", "Assets:Fernbank:Savings", "Assets:Oldbank:Checking", "Assets:Broker:Cash",
         "Assets:Broker:Shares", "Assets:Joint:Fernbank:Household", "Equity:Opening-Balances",
         "Equity:Unmatched:Cash", "Income:Salary", "Income:Interest", "Income:Uncategorized",
         "Income:Joint:PartnerContribution", "Income:Rent", "Expenses:Housing", "Expenses:Mortgage",
         "Expenses:Uncategorized", "Expenses:Fees",
         "Expenses:Joint:Groceries", "Expenses:Joint:Uncategorized"]

INSTALMENT = 516.12  # of the loan below, insurance included


def loan(today, months=26):
    """The mortgage of a small flat that is let. Its instalments are in the ledger below."""
    first = date(today.year - months // 12 - 3, today.month, 5)
    return {"name": "Flat at the harbour", "lender": "Pinewood Bank", "amount": 96000, "first": first.isoformat(),
            "rate": 2.35, "months": 240, "insurance": 14.4,
            "rates": [{"from": first.replace(year=first.year + 10).isoformat(), "rate": 3.9, "keep": "end",
                       "assumed": True}],
            "property": [{"day": first.isoformat(), "value": 128000},
                         {"day": first.replace(year=first.year + 3).isoformat(), "value": 139000}],
            "match": {"category": "Mortgage", "account": OPENS[0]}}


def ledger(today, months=26, seed=50):
    rnd = random.Random(seed)
    first = date(today.year - months // 12, today.month, 1)
    lines = ['option "operating_currency" "EUR"', ""]
    lines += [f"{first} open {a}" for a in OPENS + [f"Expenses:{c}" for _, c, *_ in SHOPS]]
    number = 0

    def book(day, payee, note, *postings):
        nonlocal number
        if day > today:
            return
        number += 1
        lines.extend(["", f'{day} * "{payee}" "{note}"', f'  id: "demo-{number}"'])
        lines.extend(f"  {account}  {amount}" for account, amount in postings)

    def eur(value):
        return f"{value:.2f} EUR"

    checking, savings, joint = OPENS[0], OPENS[1], OPENS[5]
    book(first, "", "Opening balance", (checking, eur(1800)), ("Equity:Opening-Balances", eur(-1800)))
    book(first, "", "Opening balance", (savings, eur(6000)), ("Equity:Opening-Balances", eur(-6000)))
    book(first, "Oldbank", "Left over", (OPENS[2], eur(40)), ("Equity:Unmatched:Cash", eur(-40)))
    book(first + timedelta(9), "Me", "Close the account", (OPENS[2], eur(-40)), (checking, eur(40)))
    lines.append(f"\n{first + timedelta(10)} close {OPENS[2]}")
    month = first
    while month <= today:
        book(month, "Harbour Homes", "Rent", (checking, eur(-890)), ("Expenses:Housing", eur(890)))
        book(month + timedelta(3), "Tenant", "Rent for the flat", (checking, eur(560)), ("Income:Rent", eur(-560)))
        book(month + timedelta(4), "Pinewood Bank", "Loan instalment", (checking, eur(-INSTALMENT)),
             ("Expenses:Mortgage", eur(INSTALMENT)))
        book(month + timedelta(1), "Me", "Household", (checking, eur(-400)), (joint, eur(400)))
        book(month + timedelta(1), "Robin Example", "Household", (joint, eur(400)),
             ("Income:Joint:PartnerContribution", eur(-400)))
        book(month + timedelta(2), "Me", "Savings", (checking, eur(-250)), (savings, eur(250)))
        book(month + timedelta(3), "Me", "To the broker", (checking, eur(-152)), (OPENS[3], eur(152)))
        book(month + timedelta(4), "Broker", "World fund", (OPENS[3], eur(-151)),
             (OPENS[4], "1.5 FUND {100.00 EUR}"), ("Expenses:Fees", eur(1)))
        for shop, category, low, high, often in SHOPS:
            for _ in range(rnd.randint(max(often - 2, 0), often + 2)):
                price = rnd.uniform(low, high)
                book(month + timedelta(rnd.randint(0, 27)), shop, "Card payment",
                     (checking, eur(-round(price, 2))), (f"Expenses:{category}", eur(round(price, 2))))
        for _ in range(7):
            price = round(rnd.uniform(15, 80), 2)
            book(month + timedelta(rnd.randint(0, 27)), "Corner Market", "Card payment",
                 (joint, eur(-price)), ("Expenses:Joint:Groceries", eur(price)))
        book(month + timedelta(12), "QX-4471", "Direct debit", (checking, eur(-19.9)),
             ("Expenses:Uncategorized", eur(19.9)))
        book(month + timedelta(24), "Example Works", "Salary", (checking, eur(2950)), ("Income:Salary", eur(-2950)))
        month = (month + timedelta(32)).replace(day=1)
    # Two coins and a share with prices; the fund above has none and counts at what it cost.
    lines += [f'{first} commodity FUND', '  name: "World fund"', f"{first} commodity DE0000000001",
              '  name: "Harbour Works"', f"{first} open Assets:Coinhouse:Coins", f"{first} open Assets:Broker:Depot"]
    bought = today - timedelta(200)
    book(bought, "Coinhouse", "Coins", ("Assets:Coinhouse:Coins", "0.0125 BTC {52000.00 EUR}"),
         ("Assets:Coinhouse:Coins", "0.31 ETH {2100.00 EUR}"), (savings, eur(-1301)))
    book(bought, "Broker", "Shares", ("Assets:Broker:Depot", "3.5 DE0000000001 {88.00 EUR}"),
         ("Assets:Broker:Depot", "2 FUND {100.00 EUR}"), (savings, eur(-508)))
    wave = random.Random(7)
    for what, price in (("BTC", 61250), ("ETH", 1890.5), ("DE0000000001", 97.4)):
        for ago in range(0, 500, 3):  # invented backwards from today
            lines.append(f"{today - timedelta(ago)} price {what} {price:.2f} EUR")
            price *= 1 + wave.uniform(-.032, .031)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(ledger(date.today()), encoding="utf-8")
