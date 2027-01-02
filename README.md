<p align="center"><img src="web/icons/logo.svg" alt="A crow with a 50 euro note in its beak" width="160"></p>

<p align="center">
  <a href="https://github.com/pschmitt/fuffies/actions/workflows/test.yaml"><img src="https://github.com/pschmitt/fuffies/actions/workflows/test.yaml/badge.svg" alt="test"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue" alt="GPL-3.0-or-later"></a>
</p>

<h1 align="center">Fuffies</h1>

<p align="center">A personal finance app on top of a Beancount ledger, exact to the cent.</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/month-dark.png">
  <img src="docs/images/month-light.png" alt="The month: what is left, where it went and the latest transactions, from an invented ledger">
</picture>

Fuffies shows what is left this month, where the money went and what you own.
The numbers come from a plain-text
[Beancount](https://github.com/beancount/beancount) ledger, which Fuffies reads
and never changes. The name is German slang for 50 euro notes, and the app draws
yours as a pile. All amounts are exact, nothing is rounded to fifties.

## Features

- **The month at a glance**: what is left, what is still to come and where it
  went, next to what you usually spend.
- **Transactions**: search 20 years of them while you type, by shop, amount, category
  or month, sort the open ones and let a rule remember the shop.
- **Find anything**: `Ctrl K`, or a swipe up on the bottom bar, goes to a page, an account, a contact, a category or a
  transaction.
- **Contacts**: your own names, logos and pictures for shops, people and
  accounts.
- **Plan**: fixed costs found by themselves with their next date, limits per
  category and savings goals.
- **Loans**: the schedule of your mortgage to the cent, planned against paid, and
  what an extra repayment, another rate or another bank would save. See
  [Loans](docs/loans.md).
- **Data comes in by itself**: bank accounts over FinTS, Enable Banking or Home
  Assistant, watched folders, email attachments (IMAP or a Bichon archive),
  Bitcoin and Monero wallets. See [Sources and files](docs/sources.md).
- **Bank websites**: for banks with nothing but a website, a browser of your
  [browser-daemon](https://github.com/pschmitt/browser-daemon) signs in once a
  day and fetches the export. So far for PayPal, and untested for Trade Republic.
- **BoursoBank and LCL**: optionally through [Woob](https://woob.tech), which signs
  in to their websites once a day. Not tried with a real account yet.
- **Statement files**: CSV, CAMT, MT940, OFX, QIF and PDF, read on your server and
  without counting anything twice. A PDF counts only if its transactions add up to
  its balances; an AI of your choice can help with scans.
- **Statements on demand**: any account and period as PDF, CSV, CAMT.053, OFX or QIF,
  or the bank's own file. See [Statements](docs/statements.md).
- **Bills**: the invoice of a payment opens next to it, found in the emails of your
  [Bichon](https://github.com/rustmailer/bichon) archive.
- **Linked transactions**: a purchase through PayPal and the money for it from your bank
  find each other; link any others yourself.
- **Comments**: write notes on a transaction, with name and time. The search finds
  their text, and they are in the CSV export.
- **Transfers**: a GiroCode that your banking app scans; Fuffies moves no money.
- **Shared accounts**: kept apart from your own money.
- **Wealth**: cash, shares and coins month by month.
- **Installable web app**: opens at once, also without a connection, by day and
  by night.
- **OpenID Connect sign-in**: authorization code flow with PKCE.
- **HTTP API**: everything the app shows, described with OpenAPI.
- **Works offline**: a copy of the figures on your device answers while the
  server is out of reach, also when the VPN is off. Categories you change
  meanwhile are sent later. Signing out removes the copy, and you can turn it
  off.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/phones-dark.png">
  <img src="docs/images/phones-light.png" alt="Transactions, plan and wealth on a phone">
</picture>

## Install

On NixOS add the flake input `github:pschmitt/fuffies` and set
`services.fuffies`. See [Install](docs/install.md) for the options and for
other systems.

## Quick start

Try it with an invented ledger, without a sign-in and on this machine only:

```sh
git clone https://github.com/pschmitt/fuffies && cd fuffies
nix develop                                        # or install the Python packages yourself
python -m tests.demo demo.beancount                # writes two years of made-up bookings
export FUFFIES_LEDGER=demo.beancount FUFFIES_DEV_USER=me
python -m uvicorn --factory fuffies.app:create_app # http://127.0.0.1:8000
```

`FUFFIES_DEV_USER` switches the sign-in off. Never set it on a server.

## Documentation

| Topic | |
|---|---|
| [Install](docs/install.md) | NixOS module, settings, sign-in, how the ledger should look |
| [Container](docs/container.md) | Image for Docker and Podman |
| [Home Assistant app](home-assistant/DOCS.md) | Installing it in Home Assistant |
| [Home Assistant integration](https://github.com/pschmitt/homeassistant-fuffies) | sensors for balances, loans and the month, events for transactions |
| [Contacts and logos](docs/contacts.md) | names, matches, logo search and what it sends |
| [Loans](docs/loans.md) | terms, how the schedule is computed, what if |
| [Statements](docs/statements.md) | the bank's files, and PDF, CSV, CAMT, OFX and QIF made by Fuffies |
| [Sources and files](docs/sources.md) | connections, statements, watched folders, duplicates |

## License

[GPL-3.0-or-later](LICENSE). `fuffies/reader.py` is a separate program under
GPL-2.0-or-later, because Beancount is GPL-2.0-only. The font Archivo is under
the [SIL Open Font License](web/fonts/archivo-LICENSE.txt). The pictures of coins are
from [cryptocurrency-icons](https://github.com/spothq/cryptocurrency-icons) (CC0).
