# Fuffies

Personal finance web app on top of a Beancount ledger. Python (Starlette) and
plain ES modules, no build step.

- **Public repository.** No real bookings, names, hostnames, addresses or
  account numbers in code, tests, docs, commit messages or screenshots.
  Tests and screenshots use the invented ledger of `tests/demo.py`.
- The ledger is never written. What the user decides goes into `store.py`.
- Beancount is GPL-2.0-only: only `fuffies/reader.py` (GPL-2.0-or-later, a
  program of its own) may import it. Everything else is GPL-3.0-or-later.
- `web/`: the content security policy allows no inline script or style. Text
  goes through `h()`, never through `innerHTML`.
- It has to stay fast: answers come from memory (`cached` in `app.py`).
- Check with `ruff check .` and `python -m pytest -q` (`nix develop` has both).
