# Install

Fuffies needs Python 3.12, an OpenID Connect provider and a reverse proxy with TLS. It sets
`Secure` cookies, so it does not work over plain HTTP. A
[Beancount](https://github.com/beancount/beancount) ledger is the best base; without
one the app starts empty and lives from its [sources](sources.md).

## NixOS

```nix
{
  inputs.fuffies.url = "github:pschmitt/fuffies";

  # in a host's modules:
  imports = [ inputs.fuffies.nixosModules.default ];
  services.fuffies = {
    enable = true;
    ledger = "/srv/finance/main.beancount";
    inbox = "/srv/finance/inbox";
    hostNames = [ "fuffies.example.com" ];
    oidc = {
      issuer = "https://id.example.com";
      clientSecretFile = "/run/secrets/fuffies";
    };
  };
}
```

The service listens on `127.0.0.1:5050`. By default it runs as its own user
`fuffies`, which must be able to read the ledger.

## Anywhere else

```sh
git clone https://github.com/pschmitt/fuffies && cd fuffies
python -m venv .venv
.venv/bin/pip install .
.venv/bin/python -m uvicorn --factory fuffies.app:create_app --port 5050
```

| Variable | Meaning |
|---|---|
| `FUFFIES_LEDGER` | path of the Beancount ledger, only ever read |
| `FUFFIES_DATABASE` | SQLite file for your categories, rules, limits, goals and tokens |
| `FUFFIES_INBOX` | folder for files added in the app; without it the app takes none |
| `FUFFIES_FOLDERS` | folders the app may watch, separated by colons |
| `FUFFIES_SOURCES` | TOML file with [sources](sources.md) and the AI for PDF files |
| `FUFFIES_LOGO_DEV_KEY_FILE` | file with the publishable key of logo.dev, see [Contacts](contacts.md) |
| `FUFFIES_LOGO_DEV_SECRET_FILE` | file with its secret key, for the search |
| `FUFFIES_BRANDFETCH_ID_FILE` | file with the client id of Brandfetch |
| `FUFFIES_HOSTS` | host names people use, separated by spaces |
| `FUFFIES_OIDC_ISSUER` | issuer, as in its discovery document |
| `FUFFIES_OIDC_CLIENT` | client id, `fuffies` by default |
| `FUFFIES_OIDC_SECRET_FILE` | file with the client secret |

## Sign-in

Register a confidential client with PKCE (S256) and the redirect address
`https://<host name>/auth/callback`. Everybody the provider lets in sees
everything, so limit the client to the right people there. ID tokens signed
with ES256 and RS256 are accepted. A session lasts seven days, so
somebody you remove at your provider can keep an open session until then.

## How the ledger should look

| Account | Shown as |
|---|---|
| `Assets:Bank:Name` | your account |
| `Assets:Joint:Bank:Name` | shared account, kept apart from your own money |
| `Expenses:*`, `Income:*` | categories |
| `Expenses:Uncategorized` | transactions the app asks you to sort |
| `Equity:Unmatched:*` | the other side is not known |

Amounts are in euros. Shares and coins need a cost or a `price` directive.
An `id` in a transaction's metadata keeps your choices attached to it when the
ledger is rebuilt; `was: "<old id>"` hands them over from an earlier id. An
`iban` there is the account of the other side, for [contacts](contacts.md).
