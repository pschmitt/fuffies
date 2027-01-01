# Contacts and logos

Banks write names in odd ways. A contact gives a shop or a person one name and
one picture, everywhere in the app: transactions, search, plan and the CSV file.
Your ledger is not changed, and a transaction still shows what the bank calls it.

Open a transaction and choose **Create contact**, or go to **Settings**, then
**Manage contacts and icons**. Your accounts can get a name and an icon there
too. Your own picture is in the settings.

## Which transactions belong to a contact

| Rule | Belongs to the contact |
|---|---|
| IBAN | transactions whose other side has this account |
| Name | the exact name; case, accents, card and branch numbers do not matter |
| Words | names that contain these whole words, in this order |

An IBAN counts more than a name, a name more than words, and of several words
the longest win. A rule belongs to one contact: add it to another one and it
moves there.

IBAN rules need the IBAN. Transactions have it when

- a [source](sources.md) reported it, also after the ledger took the transaction over,
- the ledger has `iban` in the transaction's metadata, or
- the transaction's text names exactly one valid IBAN.

A category you gave to all transactions of a name stays with that name. For a
contact, "Use for all transactions with this name" covers all of its names, and new ones.

## Icons

Fuffies takes the first of these:

1. the picture you uploaded (PNG, JPEG or WebP, up to 10 MB)
2. the logo of the website you entered
3. the logo of a company found by its name: some 300 well-known ones are built in,
   others need a [search](#logo-services)
4. the first letters of the name

Uploaded pictures are cut to 256 pixels and stored without metadata such as the
place of a photo. If your sign-in provider puts a `picture` address into the ID
token, that picture is used until you choose one.

What a bank writes around a name does not count: `VIR SEPA PINEWOOD BANK` and
`CARTE X1234 05/12 CORNER MARKET` are shown, and looked up, as `PINEWOOD BANK` and
`CORNER MARKET`. The dialog of a transaction still has the name from the bank. Loan
instalments and fees that the bank books for itself get the icon of the account.

## Logo services

Without a key, nothing is asked and only letters and your pictures are shown.

| NixOS option | Variable | Value |
|---|---|---|
| `services.fuffies.logos.logoDevKeyFile` | `FUFFIES_LOGO_DEV_KEY_FILE` | publishable key of [logo.dev](https://www.logo.dev): shows logos |
| `services.fuffies.logos.logoDevSecretFile` | `FUFFIES_LOGO_DEV_SECRET_FILE` | its secret key: finds them by name |
| `services.fuffies.logos.brandfetchIdFile` | `FUFFIES_BRANDFETCH_ID_FILE` | client ID of [Brandfetch](https://brandfetch.com): shows and finds |

Each option takes the path of a file with the value. With both services,
logo.dev shows the logos and Brandfetch helps with the search. The search needs
a key that shows logos too.

## What leaves your server

- **The search** sends a shortened name such as "Corner Market" to the services
  you set up. It runs in the background, at most 500 times a day, for names of
  the last two years, for the banks of your accounts and for the shares and coins you
  hold. A result is kept; a
  name nobody knows is tried again after 30 days. What Brandfetch finds is only
  kept until a restart, as its rules ask for.
- **Never sent**: IBANs, purposes, amounts, how much you hold, and contacts that are a person or you.
- **Names that could be a person's** are skipped: two or more words without a
  sign of a company, such as a legal form, a card payment or a direct debit.
  A person with a single name, or one who takes card payments, can slip
  through. The contacts page lists the skipped names, and you can say which are
  companies.
- **Your browser** loads the logos from the service itself, as both require. The
  service sees your address and the websites whose logos you look at.
  Brandfetch also gets the address of your Fuffies, because it refuses images
  without it.
