# SPDX-License-Identifier: GPL-3.0-or-later
"""Start Fuffies in its container: `serve [uvicorn options]` or `health`.

As a Home Assistant app the settings come from /data/options.json. Started as
root, it hands the folders Fuffies writes to uid 1000 and runs as that user.
"""

import json
import os
import sys
import urllib.request
from functools import partial
from pathlib import Path

OPTIONS = Path("/data/options.json")
DATA = Path("/data")
RUN = Path("/run/fuffies")
PORT = 5050
UID = GID = 1000
LOGOS = {
    "logo_dev_key": "FUFFIES_LOGO_DEV_KEY_FILE",
    "logo_dev_secret": "FUFFIES_LOGO_DEV_SECRET_FILE",
    "brandfetch_id": "FUFFIES_BRANDFETCH_ID_FILE",
}


def health():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=4):  # noqa: S310
            return 0
    except OSError:
        return 1


STARTER = """; A ledger to begin with. Fuffies never changes it after this.
; Rename the accounts as you like, see https://beancount.github.io/docs/
option "title" "My money"
option "operating_currency" "EUR"

2000-01-01 open Assets:Bank:Checking
2000-01-01 open Assets:Bank:Savings
2000-01-01 open Equity:Opening-Balances
2000-01-01 open Income:Salary
2000-01-01 open Income:Uncategorized
2000-01-01 open Expenses:Groceries
2000-01-01 open Expenses:Restaurants
2000-01-01 open Expenses:Housing
2000-01-01 open Expenses:Transport
2000-01-01 open Expenses:Health
2000-01-01 open Expenses:Shopping
2000-01-01 open Expenses:Entertainment
2000-01-01 open Expenses:Fees
2000-01-01 open Expenses:Uncategorized
"""


def starter(ledger):
    """So that somebody without a ledger can start. One that is there is never touched."""
    try:
        with open(ledger, "x", encoding="utf-8") as handle:
            handle.write(STARTER)
        ledger.chmod(0o644)  # other apps, such as an editor, should be able to read it
    except FileExistsError:
        pass
    except OSError as error:
        print(f"warning: no ledger, and none could be made: {error.strerror}", file=sys.stderr, flush=True)


def inside(path, roots):
    real = Path(os.path.realpath(path))
    return any(real.is_relative_to(root) for root in roots)


def app_path(value, what, roots=("/share", "/config")):
    """A path from the app options: only folders the user can reach."""
    if not inside(value, roots):
        sys.exit(f"{what} must be a path under {' or '.join(roots)}")
    return value


def home_assistant(env):
    options = json.loads(OPTIONS.read_text(encoding="utf-8"))
    env["FUFFIES_INGRESS"] = "1"
    env["FUFFIES_LEDGER"] = app_path(options.get("ledger") or "/share/fuffies/main.beancount", "ledger")
    inbox = options.get("inbox")
    env["FUFFIES_INBOX"] = app_path(inbox, "inbox") if inbox else ""
    env["FUFFIES_HOSTS"] = " ".join(options.get("allowed_hosts") or [])
    oidc = options.get("oidc") or {}
    if oidc.get("issuer_url"):
        env["FUFFIES_OIDC_ISSUER"] = oidc["issuer_url"]
        env["FUFFIES_OIDC_CLIENT"] = oidc.get("client_id") or "fuffies"
        if oidc.get("client_secret"):
            env["FUFFIES_OIDC_SECRET_FILE"] = private_file("oidc", oidc["client_secret"])
    logos = options.get("logos") or {}
    for option, variable in LOGOS.items():
        if logos.get(option):
            env[variable] = private_file(option, logos[option])
    folders = [app_path(folder, "folders", ("/share", "/media", "/config")) for folder in options.get("folders") or []]
    env["FUFFIES_FOLDERS"] = ":".join(folders)
    token = env.pop("SUPERVISOR_TOKEN", None)
    sources = own_sources(options.get("sensors") or [], folders, token) + own_ai(options.get("ai") or {})
    if sources:
        env["FUFFIES_SOURCES"] = private_file("sources.toml", sources)


def own_sources(sensors, folders, token):
    """The sensors of this Home Assistant, read through the Supervisor, and the watched folders."""
    # A JSON string is a TOML string too.
    text = partial(json.dumps, ensure_ascii=False)
    lines = []
    if sensors and token:
        secret = text(private_file("supervisor", token))
        lines += ["[[source]]", 'kind = "homeassistant"', 'name = "Home Assistant"', 'url = "http://supervisor/core"',
                  f"token = {{ file = {secret} }}", f"entities = {text(list(sensors))}"]
    for folder in folders:
        lines += ["[[source]]", 'kind = "folder"', f"name = {text(folder)}", f"path = {text(folder)}"]
    return "".join(f"{line}\n" for line in lines)


def own_ai(ai):
    """The AI that reads PDF statements. Without an address there is none."""
    if not ai.get("url"):
        return ""
    lines = ["[ai]", f"url = {json.dumps(ai['url'])}", f"model = {json.dumps(ai.get('model') or '')}"]
    if ai.get("key"):
        lines.append(f"key = {{ file = {json.dumps(private_file('ai', ai['key']))} }}")
    return "".join(f"{line}\n" for line in lines)


def private_file(name, content):
    make_folder(RUN)
    path = RUN / name
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400), "w") as handle:
        handle.write(content)
    if os.getuid() == 0:
        os.chown(path, UID, GID)
    return str(path)


def mounts():
    """What the host mounts into the container: its owner stays as it is."""
    lines = Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines()
    return {line.split()[4].replace("\\040", " ") for line in lines}


def make_folder(folder):
    """Create what is missing and give only that to the user."""
    new = [p for p in (folder, *folder.parents) if not p.exists()]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.getuid() == 0:
        for path in new:
            os.chown(path, UID, GID)


def prepare_as_root(env):
    # Docker secrets are often readable by root only.
    for variable in ("FUFFIES_OIDC_SECRET_FILE", "FUFFIES_API_TOKENS_FILE", "FUFFIES_SOURCES", *LOGOS.values()):
        path = env.get(variable)
        if path and Path(path).parent != RUN:
            env[variable] = private_file(variable.lower(), Path(path).read_text(encoding="utf-8"))
    mounted = mounts()
    os.chown(DATA, UID, GID)
    for folder, folders, files in os.walk(DATA):
        folders[:] = [name for name in folders if os.path.join(folder, name) not in mounted]
        for name in (*folders, *files):
            path = os.path.join(folder, name)
            if path != str(OPTIONS) and path not in mounted:
                os.chown(path, UID, GID, follow_symlinks=False)
    inbox = env.get("FUFFIES_INBOX")
    if inbox and inside(inbox, ("/data", "/share", "/config")):
        for folder in (Path(inbox), Path(inbox) / "done"):
            make_folder(folder)
            os.chown(folder, UID, GID, follow_symlinks=False)


def drop_privileges():
    os.setgroups([])
    os.setgid(GID)
    os.setuid(UID)


def serve(extra):
    env = dict(os.environ)
    os.umask(0o077)
    if OPTIONS.is_file():
        home_assistant(env)
    ledger = Path(env["FUFFIES_LEDGER"])
    if inside(ledger.parent, ("/data", "/share", "/config")):
        make_folder(ledger.parent)
        if OPTIONS.is_file():
            starter(ledger)
    if os.getuid() == 0:
        prepare_as_root(env)
        drop_privileges()
    if ledger.exists() and not os.access(ledger, os.R_OK):
        print(f"warning: uid {os.getuid()} may not read {ledger}", file=sys.stderr, flush=True)
    command = [env["FUFFIES_BIN"], "--host", "0.0.0.0", "--port", str(PORT)]  # noqa: S104
    # The address of the caller decides whether the ingress headers count.
    command.append("--no-proxy-headers")
    os.execve(command[0], command + extra, env)  # noqa: S606


if __name__ == "__main__":
    if sys.argv[1:2] == ["health"]:
        sys.exit(health())
    serve(sys.argv[2:])
