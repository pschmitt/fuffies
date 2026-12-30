# Container

`ghcr.io/pschmitt/fuffies` for `linux/amd64` and `linux/arm64`, built with Nix
(`nix build .#docker`). It listens on port 5050 and keeps its data in `/data`.

Sign-in needs an OpenID Connect provider and a reverse proxy with TLS, as
described in [install.md](install.md#sign-in).

## Compose

```yaml
services:
  fuffies:
    image: ghcr.io/pschmitt/fuffies
    restart: unless-stopped
    ports:
      - 127.0.0.1:5050:5050
    volumes:
      - fuffies:/data
      - /srv/finance/ledger:/ledger:ro
    environment:
      FUFFIES_LEDGER: /ledger/main.beancount
      FUFFIES_HOSTS: fuffies.example.com
      FUFFIES_OIDC_ISSUER: https://id.example.com
      FUFFIES_OIDC_SECRET_FILE: /run/secrets/oidc
    secrets:
      - oidc
    # The published image has no health check of its own.
    healthcheck:
      test: [CMD, /bin/fuffies-container, health]
volumes:
  fuffies:
secrets:
  oidc:
    file: ./oidc-secret
```

Mount the folder of the ledger, not the single file: an editor or an import
that replaces the file would otherwise go unnoticed.

## Defaults

| Variable | In the image |
|---|---|
| `FUFFIES_LEDGER` | `/data/ledger/main.beancount` |
| `FUFFIES_DATABASE` | `/data/fuffies.sqlite` |
| `FUFFIES_INBOX` | `/data/inbox` |

The other variables are listed in [install.md](install.md#anywhere-else).

## User

The container starts as root, takes over `/data` and the inbox, copies the
secret files and then runs Fuffies as uid 1000. Other folders you mount
below `/data` keep their owner. The ledger must be readable by uid 1000. With `--user`, nothing is changed and `/data` must already be
writable by the user you give.

## Home Assistant

The same image is the [Home Assistant app](../home-assistant/DOCS.md).
