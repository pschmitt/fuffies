# Sources and files

The ledger stays the source of truth and is never written. Whatever else knows
about your money is shown next to it, marked as not final, until the ledger has
it.

You manage them under Settings, Data sources. Each source is a card, and the accounts
it brings in are listed inside it.

## How duplicates are avoided

Fuffies compares every list with the ledger, transaction by transaction: same account,
same amount, up to three days apart, the most similar text first, and each
transaction of the ledger answers for one row only. Two equal purchases stay two.
Files are trusted more than connections, so a statement replaces what a
connection said about the same days.

Where dates are further apart, or a list has a transaction that the ledger lacks in
the middle of days it covers, the balance of the bank decides. If your transactions
do not add up to that balance, the Data sources page says by how much.

A category you pick for a transaction that is not final stays with it when the
ledger gets it.

## Accounts

Fuffies does not guess silently which account of the ledger a list belongs to.
It matches clear cases by their transactions and asks for the others. Nothing of an
account shows up before that is settled. **Ignore** hides one.

## When something stops working

A banner on every page names a source that needs you, for example to approve a
sign-in, or that has not worked for six hours. Shorter failures only show on the
Data sources page, as banks are often away at night. An account that is missing while
the rest of its source still answers counts too.

For monitoring, `/healthz/sources` answers 200, or 503 when there is such a
source. It needs no sign-in and says how many there are, not which:

```json
{"ok": false, "troubles": 1}
```

## Files

Add files on the Data sources page, share them with the installed app, or `POST` them
to `/api/v1/uploads`. CAMT.052 to .054, MT940, OFX, QIF, CSV of common banks,
PDF, and ZIP files of these are read. A file that is ambiguous, for example about
the order of day and month, is refused with the reason.

Fuffies reads PDF statements by itself, on your server, from where the words
stand on the page. There is no list of banks: it finds the transactions, the columns
for money out and in, and the balances in German, English and French. A
statement counts only if it names its account and the opening balance plus all
transactions is the closing balance, to the cent.

For the rest, such as scans, you can name an AI: any server with an
OpenAI-compatible API, also one on your own machine. It gets the full text or
pictures of the pages, and its answer has to pass the same test. The dates are
checked too: against the text of the document, or, for a scan, by their order.
Without an AI, these files wait and the source says how many there are. What the
AI finds to be something else, such as an invoice, is left out without a message,
unless you added the file yourself.

## Watched folders

A folder source follows a folder and reads each new file once, right after it
was written, and looks through the folder every few minutes for places that send
no file events. The files themselves are never changed. The app can only watch
folders inside those the server allows with `services.fuffies.folders` or
`FUFFIES_FOLDERS` (separated by colons).

## Bank websites

Some banks have no interface at all, only an export on their website. A
`browser` source signs in there once a day with a browser of your
[browser-daemon](https://github.com/pschmitt/browser-daemon) and downloads it.
There are recipes for **PayPal** (the activity report as CSV) and **Trade
Republic** (the transaction export). The one for Trade Republic follows public
descriptions and has not been tried on the real site yet. If a site looks
different, the source names the step it did not find and does nothing else.

An account like PayPal takes in from a bank what it pays, on the same day. If the
bank's debit is known already, that debit stays the one purchase: Fuffies counts
nothing twice and only adds the shop's name where the bank does not know it.

browser-daemon has to allow runs (`services.browser-daemon.run.enable`). Give
Fuffies a **run token** of it, not its cluster secret: the token only works for
the profiles, the script, the websites and the proxy you name, while the cluster
secret controls every browser there. Fuffies types your bank password in a
browser of that machine, so use one you trust with it.

```nix
# On the machine that runs browser-daemon. Create the token with `openssl rand -hex 32`.
services.browser-daemon.run.tokens.fuffies = {
  tokenFile = "/run/secrets/browser-daemon-fuffies";
  profiles = [ "fuffies-paypal" ];
  sites = [ "paypal.com" ]; # traderepublic.com for Trade Republic
  proxy = "home-line"; # optional; then set the same proxy in Fuffies
  scripts = [ inputs.fuffies.packages.${system}.default.browserScript ];
};
```

`browserScript` is the SHA-256 of `fuffies/sources/browser.js`. It changes when an
update changes that file, and then has to be updated here as well, or
browser-daemon refuses the run. The address must be the one of that machine
itself, because other machines of a mesh do not know the token. If browser-daemon
has no free browser, or needs this one for something else, Fuffies tries again
after half an hour.

- **First time.** A source from the configuration waits until you select **Sign in
  now** on the Data sources page, because the bank may want a code or an approval.
- **Sign-in.** The password is typed only on the bank's own address and is in no
  log. A password the bank has refused is not sent again until you change the
  settings.
- **Approvals.** The browser has a profile of its own, so the bank knows it the
  next time. When the bank wants a code or an approval, the Data sources page asks you.
- **Bot checks** are never worked around. **Open browser** takes you to the
  live view, where you do what the page asks for, then press **Done**.
- **Proxy.** With `proxy` set to the id of a proxy that browser-daemon knows, the
  bank is only opened when the browser really uses it. Otherwise nothing is
  opened, and the source says so.

```nix
{
  kind = "browser";
  name = "PayPal";
  bank = "paypal"; # or traderepublic
  user = "ada@example.org";
  password.file = "/run/secrets/paypal";
  url = "https://browser.example.com";
  secret.file = "/run/secrets/browser-daemon-fuffies"; # the run token
  profile = "fuffies-paypal"; # created if it does not exist; this is the default
  proxy = "home-line"; # optional
}
```

## When the balance is ahead

Some banks change the balance before they list the transaction. Fuffies then shows
the bank's balance and says how much of it is not listed yet. Money between your own
accounts does not count as income while the other side is missing.

## BoursoBank and LCL

[Woob](https://woob.tech) uses the websites of French banks like a customer does.
Fuffies can start it once a day to read checking, savings and deposit accounts at
**BoursoBank** and **LCL**. Both are in use with real accounts. If Enable Banking reaches your bank, prefer that: it is an official
interface, while a website can change any day.

Woob is a program of its own (LGPL) and not part of Fuffies. The NixOS module adds
it when you ask for it:

```nix
services.fuffies = {
  woob.enable = true;
  sources = [
    {
      kind = "woob";
      name = "LCL";
      bank = "lcl"; # or boursorama
      user = "1234567890";
      password.file = "/run/secrets/lcl";
      proxy = "socks5h://192.0.2.1:1080"; # optional
    }
  ];
};
```

Elsewhere, set `FUFFIES_WOOB` to a folder with two things in it: `bin/python`, a
Python environment with `woob` (and `pysocks` for a SOCKS proxy), and `modules/`,
the folder of that name from Woob's source code. Without `FUFFIES_WOOB` this kind of source
is not offered.

- **Sign-in.** The login goes to Woob's process directly, never through a command line,
  the environment or a log. A login the bank has rejected is not sent again until
  you change the settings.
- **Approvals.** BoursoBank may ask for a code or an approval in its app; the Data
  sources page then asks you. The answer has to come within ten minutes, otherwise the
  bank is asked for a new one. Woob cannot do LCL's strong authentication: Fuffies
  asks you to sign in on LCL's website once and then continue.
- **Session.** Woob's session is kept in the database of Fuffies, so that the bank does
  not need an approval each day. Protect that file like a password.
- **Cards.** A card with deferred debit shows up as the monthly sum on its account.
- **History.** The first run goes back 180 days at BoursoBank and 400 at LCL, later
  ones 60 days.
- **Statements.** Each run also downloads up to twelve PDF statements that Fuffies does
  not have yet, the newest first and up to three years back, for [Get
  statement](statements.md). LCL has them for current accounts only. If that fails, the
  accounts are updated anyway and the statements are tried again a week later.
- **Proxy.** With `proxy` set, a request that would not go through it is refused.
- **Updates.** Woob normally downloads its bank modules and updates them by itself.
  Here it never does: it uses the modules in that folder, which the Nix package pins to
  one commit. When a bank changes its website, update Fuffies, or that folder.

## The login from an rbw vault

Instead of a file, a declared source can take its login from
[rbw](https://github.com/pschmitt/rbw)'s
[remote API](https://github.com/pschmitt/rbw/blob/main/docs/remote-api.md). Fuffies
reads it when the source runs and keeps it nowhere. Give Fuffies a client
certificate of its own, with a policy that allows the fields it needs and nothing
else:

```sh
rbw api client create fuffies
printf '%s\n' 'default:' '  items:' '    "<item id>": [username, password]' > policy.yaml
rbw api policy import fuffies policy.yaml
rbw api policy assign '<client id>' fuffies
```

```nix
services.fuffies.vault = {
  url = "https://vault.example.com:24871";
  ca.file = "/run/secrets/rbw-ca.pem";
  cert.file = "/run/secrets/rbw-client.pem";
  key.file = "/run/secrets/rbw-client-key.pem";
};
```

In the source, write `user = { rbw = "<item id>"; field = "username"; };` and
`password.rbw = "<item id>";`. For a bank website, `code = { rbw = "<item id>"; field
= "totp"; };` also answers its question for a one-time code: Fuffies then reads the
current code (the policy needs `totp`), and the first sign-in does not wait for you.
Password and second factor are then in the same hands. While the vault is locked the source waits and
looks again every 15 minutes. Fuffies cannot unlock it.

## Banks without any of these

A program of yours can also sign in to a bank with a browser and download the
statements. Let it save them in a watched
folder, or send each file:

```sh
curl --fail -H "Authorization: Bearer $(cat token)" \
  --data-binary @statement.pdf \
  "https://fuffies.example.com/api/v1/uploads?name=statement.pdf"
```

Create the token in the settings and turn on **Allow changes**. The same
statement twice, or once as PDF and once as CSV, adds nothing twice.

## Kinds

| Kind | What it reads |
|---|---|
| `fints` | all accounts of one online banking login at a German bank |
| `enablebanking` | accounts at banks in Europe, with your consent given at the bank |
| `homeassistant` | balance sensors with a `transactions` attribute, from the FinTS, Enable Banking and Trade Republic components, coin wallets (a sensor with a coin as its unit), the euro wallet of a Coinbase sensor, and share prices (a sensor in euros with the attributes `isin` and `price`) |
| `folder` | statements in a folder |
| `mail` | statements attached to emails, over IMAP, read-only |
| `bichon` | statements attached to emails in a [Bichon](https://github.com/rustmailer/bichon) archive, only from the senders you name |
| `bills` | the bills for your payments, from the PDF files attached to emails in a Bichon archive |
| `browser` | the export on a bank's website, through a browser-daemon |
| `woob` | accounts at BoursoBank or LCL, through [Woob](https://woob.tech), if it is installed |
| `bitcoin` | addresses and extended public keys, through an Esplora server |
| `monero` | a wallet behind `monero-wallet-rpc` |
| `coinbase` | balances, with a read-only API key |
| `prices` | euro prices of coins from Kraken and CoinGecko, back to the day each was first held |

## Banks

Both kinds only read. Neither can start a payment.

**FinTS** needs the bank code, the bank's FinTS address, your login and a product
ID, which the German Banking Industry Committee gives out for free at
[fints.org](https://www.fints.org). The bank may ask for a TAN. The source then
waits on the Data sources page until you have typed it, or approved it in the bank's
app. A TAN method that shows a picture to scan does not work. A PIN the bank has
refused is not sent again until you change the settings, because banks lock the
access after three wrong ones.

**Enable Banking** needs a free application of your own at
[enablebanking.com](https://enablebanking.com). Register
`https://<your Fuffies>/connect` there as its redirect address, and enter the
application ID and the private key. A link then takes you to your bank, where you
give your consent. It holds for up to 180 days; Fuffies tells you two weeks
before it ends, and **Renew consent** asks for a new one.

Banks show about 90 days without another TAN. What is older comes from statements
or the ledger.

## Coins your ledger already has

A new wallet is an account of its own. If your ledger already counts its coins,
choose that account on the Data sources page (or write `sensor.coins =
Assets:Vault:Coins` in the settings): the amount the wallet reports then takes
the place of the ledger's from its last transaction on, and nothing is counted twice.

## In the configuration

Sources can be added in the app, or on the server:

```nix
services.fuffies = {
  folders = [ "/srv/statements" ];
  sources = [
    {
      kind = "homeassistant";
      name = "Home Assistant";
      url = "http://homeassistant.local:8123";
      token.file = "/run/secrets/home-assistant";
      # the account can be named here, or picked in the app
      entities = [ "sensor.checking_balance = Assets:Bank:Checking" ];
    }
  ];
  ai = {
    url = "http://localhost:11434/v1";
    model = "qwen3";
  };
};
```

A value of the form `{ file = …; }` is read from that file and is not stored.
Without NixOS, `FUFFIES_SOURCES` names a TOML file with the same content:
`[[source]]` tables and one `[ai]` table. Secrets of sources added in the app
are kept in the app's database, so protect that file. Nobody can read them back
through the app, and a changed server address asks for them again.
