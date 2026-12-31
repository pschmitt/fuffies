# Sources and files

The ledger stays the source of truth and is never written. Whatever else knows
about your money is shown next to it, marked as not final, until the ledger has
it.

## How duplicates are avoided

Fuffies compares every list with the ledger, booking by booking: same account,
same amount, up to three days apart, the most similar text first, and each
booking of the ledger answers for one row only. Two equal purchases stay two.
Files are trusted more than connections, so a statement replaces what a
connection said about the same days.

Where dates are further apart, or a list has a booking that the ledger lacks in
the middle of days it covers, the balance of the bank decides. If your bookings
do not add up to that balance, the Sources page says by how much.

A category you pick for a booking that is not final stays with it when the
ledger gets it.

## Accounts

Fuffies does not guess silently which account of the ledger a list belongs to.
It matches clear cases by their bookings and asks for the others. Nothing of an
account shows up before that is settled. **Leave it out** ignores one.

## Files

Add files on the Sources page, share them with the installed app, or `POST` them
to `/api/v1/uploads`. CAMT.052 to .054, MT940, OFX, QIF, CSV of common banks,
PDF, and ZIP files of these are read. A file that is ambiguous, for example about
the order of day and month, is refused with the reason.

PDF files are read by an AI of your choice, any server with an OpenAI-compatible
API, also one on your own machine. It gets the full text of the statement. Its
answer counts only if the opening balance plus all bookings is the closing
balance. Without a configured AI, PDF files are refused.

## Watched folders

A folder source follows a folder and reads each new file once, right after it
was written, and looks through the folder every few minutes for places that send
no file events. The files themselves are never changed. The app can only watch
folders inside those the server allows with `services.fuffies.folders` or
`FUFFIES_FOLDERS` (separated by colons).

## Kinds

| Kind | What it reads |
|---|---|
| `homeassistant` | balance sensors with a `transactions` attribute, from the FinTS and Enable Banking components, and coin wallets (a sensor with a coin as its unit) |
| `folder` | statements in a folder |
| `mail` | statements attached to emails, over IMAP, read-only |
| `bitcoin` | addresses and extended public keys, through an Esplora server |
| `monero` | a wallet behind `monero-wallet-rpc` |
| `coinbase` | balances, with a read-only API key |
| `prices` | euro prices of coins from Kraken and CoinGecko |

## Coins your ledger already has

A new wallet is an account of its own. If your ledger already counts its coins,
choose that account on the Sources page (or write `sensor.coins =
Assets:Vault:Coins` in the settings): the amount the wallet reports then takes
the place of the ledger's from its last booking on, and nothing is counted twice.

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
are kept in the app's database, so protect that file.
