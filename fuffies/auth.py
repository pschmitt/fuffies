"""Sign-in with OpenID Connect (authorization code with PKCE) and API tokens."""

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import time
from urllib.parse import urlencode

import httpx
import jwt
from starlette.concurrency import run_in_threadpool

from .pictures import LARGEST, square

log = logging.getLogger("fuffies")
SESSION = "__Host-fuffies"
FLOW = "__Host-fuffies-flow"
FLOW_SECONDS = 600
# Home Assistant shows its apps through a proxy of its own, always from this address.
SUPERVISOR = "172.30.32.2"
INGRESS = re.compile(r"/api/hassio_ingress/[A-Za-z0-9_-]+")


def ingress(request):
    """The path Home Assistant shows this app under, or "" for everybody else."""
    path = request.headers.get("x-ingress-path", "")
    inside = os.environ.get("FUFFIES_INGRESS") == "1" and request.client and request.client.host == SUPERVISOR
    return path if inside and INGRESS.fullmatch(path) else ""


class Auth:
    def __init__(self, store, *, issuer=None, client_id=None, client_secret=None, hosts=(), tokens=(), dev_user=None):
        self.store = store
        self.issuer, self.client_id, self.client_secret = issuer, client_id, client_secret
        self.hosts = tuple(hosts)
        self.tokens = [hashlib.sha256(t.encode()).digest() for t in tokens]
        self.dev_user = dev_user
        self.flows = {}
        self.endpoints = None

    def user(self, request):
        """Who is asking, as (name, right, subject): 'person' with a session, 'write' or 'read' with a token.

        The subject stays the same when somebody changes their name. Tokens have none.
        """
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            given = header[7:].strip()
            digest = hashlib.sha256(given.encode()).digest()
            if any([hmac.compare_digest(digest, t) for t in self.tokens]):
                return "api", "write", None
            right = self.store.token(given)
            return ("api", right, None) if right else None
        if ingress(request):  # Home Assistant has signed them in
            names = ("x-remote-user-display-name", "x-remote-user-name", "x-remote-user-id")
            name = next((request.headers[n] for n in names if request.headers.get(n)), None)
            return (name, "person", f"ha:{request.headers.get(names[2]) or name}") if name else None
        cookie = request.cookies.get(SESSION)
        known = self.store.session(cookie) if cookie else None
        if known is None and self.dev_user:
            known = self.dev_user, f"name:{self.dev_user}"
        return (known[0], "person", known[1]) if known else None

    async def discover(self, client):
        if self.endpoints is None:
            answer = await client.get(f"{self.issuer}/.well-known/openid-configuration")
            answer.raise_for_status()
            if answer.json()["issuer"] != self.issuer:
                raise ValueError("wrong issuer")
            self.endpoints = answer.json()
        return self.endpoints

    async def verify(self, client, endpoints, token, nonce):
        """Signature, issuer, audience, time and nonce of the ID token."""
        keys = await client.get(endpoints["jwks_uri"])
        keys.raise_for_status()
        try:
            wanted = jwt.get_unverified_header(token).get("kid")
            key = next(k for k in jwt.PyJWKSet.from_dict(keys.json()).keys if k.key_id == wanted)
            info = jwt.decode(
                token, key, algorithms=["ES256", "RS256"], audience=self.client_id, issuer=endpoints["issuer"],
                leeway=30, options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]})
        except (jwt.PyJWTError, StopIteration) as error:
            raise ValueError(f"ID token refused ({type(error).__name__})") from None
        if not hmac.compare_digest(info["nonce"], nonce):
            raise ValueError("ID token refused (nonce)")
        return info

    def redirect_uri(self, request):
        host = request.headers.get("host", "")
        if host not in self.hosts:
            raise ValueError("unknown host name")
        return f"https://{host}/auth/callback"

    async def start(self, request):
        redirect = self.redirect_uri(request)
        now = time.monotonic()
        self.flows = {k: v for k, v in self.flows.items() if v["until"] > now}
        if len(self.flows) > 200:
            raise ValueError("too many sign-ins at once")
        state, verifier, browser, nonce = (secrets.token_urlsafe(32) for _ in range(4))
        self.flows[state] = {"verifier": verifier, "browser": browser, "nonce": nonce,
                             "redirect": redirect, "until": now + FLOW_SECONDS}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        async with httpx.AsyncClient(timeout=10) as client:
            endpoints = await self.discover(client)
        query = urlencode({
            "response_type": "code", "client_id": self.client_id, "redirect_uri": redirect,
            "scope": "openid profile", "state": state, "nonce": nonce,
            "code_challenge": challenge, "code_challenge_method": "S256"})
        return f"{endpoints['authorization_endpoint']}?{query}", browser

    async def finish(self, request):
        """Exchange the code; returns (session token, subject, address of a picture or None) or raises ValueError."""
        flow = self.flows.pop(request.query_params.get("state", ""), None)
        browser = request.cookies.get(FLOW, "")
        if flow is None or flow["until"] < time.monotonic() or not hmac.compare_digest(flow["browser"], browser):
            raise ValueError("sign-in expired")
        code = request.query_params.get("code")
        if not code:
            raise ValueError("sign-in refused")
        async with httpx.AsyncClient(timeout=10) as client:
            endpoints = await self.discover(client)
            answer = await client.post(
                endpoints["token_endpoint"], auth=(self.client_id, self.client_secret),
                data={"grant_type": "authorization_code", "code": code, "redirect_uri": flow["redirect"],
                      "code_verifier": flow["verifier"]})
            if answer.status_code != 200:
                raise ValueError("sign-in refused")
            info = await self.verify(client, endpoints, answer.json().get("id_token", ""), flow["nonce"])
        subject, picture = f"id:{info['sub']}", str(info.get("picture") or "")
        token = self.store.open_session(info.get("name") or info.get("preferred_username") or "you", subject)
        return token, subject, picture if picture.startswith("https://") else None

    async def fetch_portrait(self, subject, address):
        """The picture the sign-in names, kept here like an uploaded one. Without it nothing is missing."""
        content = bytearray()
        try:
            async with httpx.AsyncClient(timeout=10) as client, client.stream("GET", address) as answer:
                answer.raise_for_status()
                async for part in answer.aiter_bytes():
                    content += part
                    if len(content) > LARGEST:
                        return
            picture = await run_in_threadpool(square, bytes(content))
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
            log.info("no picture from the sign-in: %s", type(error).__name__)
            return
        await run_in_threadpool(self.store.set_portrait, subject, picture, False)
