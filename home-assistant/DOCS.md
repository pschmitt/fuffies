# Fuffies

## Setup

1. Put your Beancount ledger at `/share/fuffies/main.beancount` (for example
   with the Samba app), or set the `ledger` option to where it is.
2. Start the app and open **Fuffies** in the sidebar.

Fuffies only reads the ledger. What you decide in the app (categories, rules,
limits, goals, tokens) is kept in the app's own data, which Home Assistant
backs up. The ledger and the inbox under `/share` belong to the `share`
folder of the backup.

The app runs as uid 1000, so the ledger and the files it includes must be
readable by everybody or by that user.

## Options

| Option | Meaning |
|---|---|
| `ledger` | path of the ledger under `/share` or `/config` |
| `inbox` | folder under `/share` or `/config` for files added in the app; empty to take none |
| `allowed_hosts` | host names people use for the direct port |
| `oidc.issuer_url` | OpenID Connect issuer, for the direct port |
| `oidc.client_id` | client id, `fuffies` by default |
| `oidc.client_secret` | client secret |

`/config` is this app's own configuration folder (`addon_configs/..._fuffies`
as other apps see it), not the folder of Home Assistant itself.

## Who can see it

In the sidebar, Home Assistant signs you in. Fuffies has no separate accounts:
everybody who can open it sees everything. The app is for administrators only.
An old Home Assistant hides the panel from others but does not refuse them, so
keep the Supervisor up to date.

## Direct port

To open Fuffies outside Home Assistant:

1. Register a confidential client with PKCE (S256) at your OpenID Connect
   provider, with the redirect address `https://<host name>/auth/callback`.
   Limit it to the people who may see your money.
2. Set the `oidc` options and add the host name to `allowed_hosts`.
3. Set a port for `5050/tcp` under **Network** and put a reverse proxy with
   TLS in front of it. Sign-in does not work over plain HTTP.
