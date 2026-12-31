# Loans

A loan lives on the **Plan** page. Fuffies computes every instalment from the
terms in the contract, compares them with the transactions in your ledger, and shows
what an extra repayment, another rate or another bank would change. The ledger
itself is only read. Loans are kept in the database of the app.

## Add a loan

Take these from the contract:

| Field | Meaning |
|---|---|
| Amount, rate | What you borrowed and the **nominal** rate per year. The effective rate (TAEG, Effektivzins) contains costs and gives a wrong schedule. |
| First instalment | The day the first instalment is due. |
| Term or instalment | One of them. French contracts state the term, German ones often the instalment: a year's rate plus the initial repayment, divided by 12. |
| Insurance | The monthly premium (assurance emprunteur). Say so if the insurer collects it and not the bank. A premium that changes over the years gets a start day under **Changes**. |
| Payout date | Only if the first period is not one month long. |
| Interest-only months | Months at the start in which you pay interest only. |

If the ledger has a regular monthly payment in a category that sounds like a
loan, the Plan page suggests it. It never guesses the terms.

## How the schedule is computed

- Interest for a month is a twelfth of the year's interest on the remaining
  debt (30/360), rounded to the cent. Half a cent is rounded up.
- The instalment stays the same. The last one takes what rounding left over.
- If the time from the payout to the first instalment is not a month, its days
  count: real days over 365, or 30-day months over 360. The bank collects the
  difference with the first instalment.
- An extra repayment lowers the debt on its day. The interest it caused until
  then comes with the next instalment. You choose whether the loan ends sooner or
  the instalment gets smaller.
- A new rate counts from the first period that begins on its day or later.
  Either the end stays and the instalment changes, or the other way round.

Your bank may round in another way. Enter the **remaining debt from a
statement** and the schedule goes on from there. Fuffies tells you how far off
it was.

Everything is whole cents. The server (`fuffies/loans.py`) and the browser
(`web/loan.js`) follow the same rules, so "What if" also works without a
connection. A test compares the two, and another one compares the schedule with
the tables in
[Principles of Finance](https://openstax.org/books/principles-finance-2e/pages/8-3-loan-amortization)
by OpenStax.

## Planned and paid

A transaction belongs to a loan when it fits everything you entered: category,
account, a text in the name or note, and an amount from and to. It counts for
the instalment whose day is nearest, at most 15 days away. The loan's page lists
instalments without a transaction, transactions with another amount, and transactions that
are near no instalment. Instalments before the first transaction are not called
missing.

## What if

- **Extra repayment**: once, every month or every year.
- **New rate**: what happens when the fixed rate ends.
- **Refinance**: a new loan for the remaining debt from an instalment day
  on. Costs and charges are paid from your own money.

The result counts interest, insurance, fees and charges until both loans are
paid back. "It pays for itself from" names the day from which you stay ahead. It
does not count what the money could have earned elsewhere.

### The early repayment fee

- **France**: a lender may ask at most six months' interest on the amount
  repaid, at the average rate of the loan, and at most 3 % of the debt before
  the repayment. "Legal maximum in France" takes the lower one, with the
  rate in force on that day. No charge is due when the home is sold because of
  a new place of work, the forced end of a job, or a death. Your contract may
  ask less. Source:
  [service-public.fr](https://www.service-public.gouv.fr/particuliers/vosdroits/F1669).
- **Germany**: the law asks for an appropriate compensation
  ([§ 502 BGB](https://www.gesetze-im-internet.de/bgb/__502.html)) and sets no
  percentage for mortgages, so enter the bank's figure. Ten years after the full
  payout you may give notice with six months to go
  ([§ 489 BGB](https://www.gesetze-im-internet.de/bgb/__489.html)).

This is a calculation, not advice.

## Property and wealth

Enter a value for the property and the **Wealth** page shows it, the debt and
the difference. They count only if you turn on **Include in net worth**. If two
loans paid for one property, enter its value on one of them.

## API

`GET /api/v1/loans`, `/loans/{id}`, `/loans/{id}/schedule` and
`/loans/{id}/what-if` read. `POST /loans`, `PUT` and `DELETE /loans/{id}` need a
token that may write. All fields are in `/api/v1/openapi.json`.
