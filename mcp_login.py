"""Signing in to MCP servers that ask for it, instead of pasting a token.

Modeled on Noesis, and on the MCP standard: the server says who signs people in, Resonance registers itself there, and the
owner allows it on that page. The console keeps the sign-in. An agent's worker borrows the short-lived part for one
request at a time, and no model ever sees it.
"""

import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import time
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import httpx
from mcp.client.auth import oauth2
from mcp.shared.auth import OAuthMetadata, ProtectedResourceMetadata

from cloud import Fault

TLS = httpx.create_ssl_context()
HELLO = dict(jsonrpc="2.0", id=1, method="initialize", params=dict(protocolVersion="2025-06-18", capabilities={}, clientInfo=dict(name="Resonance", version="1")))
ASK_AGAIN = "The sign-in to this server ended. Ask the owner to sign in again under Settings, Connections."
borrowed = {}  # in a worker: the newest access token of each connection, and until when


def trusted(url, server):
    """An address the server named. It must be encrypted, or be on the server's own host when that is at home without HTTPS."""
    try:
        at, home = urlsplit(str(url)), urlsplit(server)
        plain = at.scheme == "http" and home.scheme == "http" and at.hostname == home.hostname
        if at.hostname and at.username is None and not at.fragment and (at.scheme == "https" or plain) and str(url).isprintable():
            return str(url)
    except ValueError:
        pass
    raise Fault("This server sends people to an unsafe address to sign in, so Resonance stopped.")


def same_place(a, b):
    a, b = urlsplit(str(a)), urlsplit(str(b))
    return (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower())


class Logins:
    def __init__(self, path, library):
        self.path, self.library = path, library
        self.saved = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
        self.waiting, self.locks = {}, {}

    def save(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.saved), encoding="utf8")
        temp.chmod(0o600)
        temp.replace(self.path)

    @staticmethod
    def client():
        return httpx.AsyncClient(timeout=20, trust_env=False, verify=TLS, follow_redirects=False, headers={"Accept": "application/json"})

    def settle(self, item, body):
        """Keep what the owner typed. A sign-in belongs to one address and never follows a changed one."""
        was = self.saved.get(item["id"], {})
        ident, secret = str(body.get("client") or "").strip()[:300], str(body.get("secret") or "").strip()[:500]
        if secret == "********":
            secret = was.get("own", ["", ""])[1]
        if was.get("url") != item["url"] or was.get("own") != [ident, secret]:
            self.saved[item["id"]] = dict(url=item["url"], own=[ident, secret])
            self.save()

    def about(self, item):
        a, wait = self.saved.get(item["id"], {}), self.waiting.get(item["id"])
        if wait and wait["expires"] < time.time():
            wait = self.waiting.pop(item["id"]) and None
        own = a.get("own", ["", ""])
        return dict(client=own[0], secret="********" if own[1] else "", signed=bool(a.get("access")), account="", missing=[],
                    waiting=dict(link=wait["link"]) if wait else None, problem=a.get("problem", ""))

    async def forget(self, key, keep=False):
        a = self.saved.pop(key, None)
        self.waiting.pop(key, None)
        if keep and a:
            self.saved[key] = dict(url=a["url"], own=a["own"])
        self.save()
        if a and a.get("revoke") and (a.get("refresh") or a.get("access")):
            try:
                async with self.client() as c:
                    await self.post(c, a, a["revoke"], dict(token=a.get("refresh") or a["access"]))
            except httpx.HTTPError:
                pass  # it is gone here either way

    # Finding out where to sign in

    async def discover(self, c, server):
        r = await c.post(server, json=HELLO, headers={"Accept": "application/json, text/event-stream"})
        if r.is_success:
            raise Fault("This server works without signing in. Turn off the sign-in on this connection.")
        if r.status_code not in (401, 403):
            raise Fault(f"The server answered with error {r.status_code} instead of asking for a sign-in. Check the address.")
        scope, resource, where = oauth2.extract_scope_from_www_auth(r), None, None
        named = oauth2.extract_resource_metadata_from_www_auth(r)
        for url in oauth2.build_protected_resource_metadata_discovery_urls(named, server):
            found = await self.read(c, trusted(url, server), ProtectedResourceMetadata)
            if found:
                if not oauth2.check_resource_allowed(oauth2.resource_url_from_server_url(server), str(found.resource)):
                    raise Fault("This server describes the sign-in of another server, so Resonance stopped.")
                resource, where = found, str(found.authorization_servers[0])
                break
        meta = None
        for url in oauth2.build_oauth_authorization_server_metadata_discovery_urls(where, server):
            meta = await self.read(c, trusted(url, server), OAuthMetadata)
            if meta:
                break
        if meta and where:
            try:
                oauth2.validate_metadata_issuer(meta, where)
            except oauth2.OAuthFlowError:
                raise Fault("The sign-in service does not match what this server named, so Resonance stopped.") from None
        if not meta and where:
            raise Fault("The server's sign-in service did not answer. Try again later.")
        if meta and meta.code_challenge_methods_supported and "S256" not in meta.code_challenge_methods_supported:
            raise Fault("This server's sign-in lacks a protection that Resonance needs.")
        root = urlunsplit(urlsplit(server)._replace(path="", query="", fragment=""))
        at = lambda name, usual: trusted(getattr(meta, name) or "" if meta else root + usual, server)
        scope = oauth2.get_client_metadata_scopes(scope, resource, None) or ""
        if meta and "offline_access" in (meta.scopes_supported or []) and "offline_access" not in scope.split():
            scope = (scope + " offline_access").strip()  # without it some services end the sign-in within the hour
        return dict(authorize=at("authorization_endpoint", "/authorize"), token=at("token_endpoint", "/token"), scope=scope, issuer=str(meta.issuer) if meta else "",
                    register=at("registration_endpoint", "/register") if not meta or meta.registration_endpoint else "",
                    revoke=at("revocation_endpoint", "") if meta and meta.revocation_endpoint else "",
                    methods=(meta.token_endpoint_auth_methods_supported or []) if meta else [])

    @staticmethod
    async def read(c, url, model):
        try:
            r = await c.get(url)
            return model.model_validate_json(r.content) if r.status_code == 200 and len(r.content) < 200_000 else None
        except (httpx.HTTPError, ValueError):
            return None

    @staticmethod
    async def enroll(c, found, back):
        """Introduce Resonance to the sign-in service."""
        r = await c.post(found["register"], json=dict(client_name="Resonance", redirect_uris=[back], grant_types=["authorization_code", "refresh_token"],
                         response_types=["code"], token_endpoint_auth_method="none", **({"scope": found["scope"]} if found["scope"] else {})))
        got = r.json() if r.is_success else {}
        ident = got.get("client_id")
        if not isinstance(ident, str) or not ident:
            return None
        return [ident, str(got.get("client_secret") or ""), str(got.get("token_endpoint_auth_method") or "")]

    async def start(self, item, host, secure):
        a = self.saved.get(item["id"])
        if not a or a["url"] != item["url"]:
            raise Fault("Save this connection again first.")
        a.pop("problem", None)
        here = urlsplit("//" + host)
        local = f"http://{here.netloc}/oauth/callback" if here.hostname in ("127.0.0.1", "localhost") else "http://127.0.0.1:8765/oauth/callback"
        backs = [f"https://{here.netloc}/oauth/callback", local] if secure else [local]
        try:
            async with self.client() as c:
                found = await self.discover(c, item["url"])
                app = None
                if a["own"][0]:
                    app, back = [*a["own"], "client_secret_post" if a["own"][1] else "none"], local
                elif found["register"]:
                    for back in backs:  # some services only send people back to their own computer
                        if app := await self.enroll(c, found, back):
                            break
        except (httpx.HTTPError, ValueError):
            raise Fault("The server could not be reached, or its sign-in is not readable.") from None
        if not app:
            raise Fault("This server does not accept new programs by itself. Create an app or client there, and enter its client ID on this connection.")
        proof, state = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
        at = urlsplit(found["authorize"])
        ask = dict(parse_qsl(at.query), response_type="code", client_id=app[0], redirect_uri=back, state=state, resource=oauth2.resource_url_from_server_url(item["url"]),
                   code_challenge=base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).rstrip(b"=").decode(), code_challenge_method="S256", **({"scope": found["scope"]} if found["scope"] else {}))
        self.waiting[item["id"]] = dict(link=urlunsplit(at._replace(query=urlencode(ask))), state=state, proof=proof, back=back, app=app, found=found, url=item["url"], expires=time.time() + 900)

    def waits(self, state):
        return next((k for k, w in self.waiting.items() if state.isascii() and secrets.compare_digest(w["state"], state) and w["expires"] > time.time()), None)

    async def finish(self, state, code, error="", issuer=""):
        key = self.waits(state)
        wait, a = self.waiting.pop(key), self.saved[key]
        found = wait["found"]
        if a["url"] != wait["url"]:
            raise Fault("The address changed meanwhile. Start again.")
        if issuer and found["issuer"] and issuer.rstrip("/") != found["issuer"].rstrip("/"):
            error = "mismatch"  # another service's answer, sent to the wrong place
        if error or not code:
            a["problem"] = "You did not allow it. Sign in again when you want to." if error == "access_denied" else "The sign-in did not work. Try again."
            self.save()
            raise Fault(a["problem"])
        now = dict(app=wait["app"], token=found["token"], revoke=found["revoke"], scope=found["scope"], methods=found["methods"])
        try:
            async with self.client() as c:
                r = await self.post(c, now, now["token"], dict(grant_type="authorization_code", code=code, redirect_uri=wait["back"], code_verifier=wait["proof"], resource=oauth2.resource_url_from_server_url(a["url"])))
                got = r.json() if r.is_success else {}
        except (httpx.HTTPError, ValueError):
            got = {}
        if not self.keep(now, got):
            a["problem"] = "The sign-in service did not accept this. Try again."
            self.save()
            raise Fault(a["problem"])
        self.saved[key] = {**dict(url=a["url"], own=a["own"]), **now}
        self.save()

    @staticmethod
    async def post(c, a, where, form):
        ident, secret, method = a["app"]
        basic = secret and (method == "client_secret_basic" or not method and a["methods"] and "client_secret_post" not in a["methods"])
        if basic:
            return await c.post(where, data=form, auth=(quote(ident, safe=""), quote(secret, safe="")))
        return await c.post(where, data={**form, "client_id": ident, **({"client_secret": secret} if secret else {})})

    @staticmethod
    def keep(a, got):
        access = got.get("access_token") if isinstance(got, dict) else None
        if not isinstance(access, str) or not re.fullmatch("[!-~]{1,8000}", access) or str(got.get("token_type", "bearer")).lower() != "bearer":
            return False
        ends = got.get("expires_in")
        a.update(access=access, expires=time.time() + int(ends) - 60 if isinstance(ends, (int, float)) else None)
        if isinstance(got.get("refresh_token"), str):
            a["refresh"] = got["refresh_token"]
        return True

    async def token(self, item, refused=""):
        """A working access token. `refused` is one the server just turned down."""
        async with self.locks.setdefault(item["id"], asyncio.Lock()):
            a = self.saved.get(item["id"], {})
            if not a.get("access") or a["url"] != item["url"]:
                raise Fault("The owner has not signed in to this server yet. They can do that under Settings, Connections.")
            if a["access"] != refused and (a["expires"] is None or a["expires"] > time.time()):
                return dict(access=a["access"], expires=a["expires"])
            if a.get("refresh"):
                async with self.client() as c:
                    r = await self.post(c, a, a["token"], dict(grant_type="refresh_token", refresh_token=a["refresh"], resource=oauth2.resource_url_from_server_url(a["url"])))
                if r.status_code >= 500 or r.status_code == 429:
                    raise Fault("The sign-in service is busy. Try later.")
                try:
                    if r.is_success and self.keep(a, r.json()):
                        self.save()
                        return dict(access=a["access"], expires=a["expires"])
                except ValueError:
                    pass
            for part in ("access", "refresh", "expires"):
                a.pop(part, None)
            a["problem"] = "The sign-in ended. Sign in again."
            self.save()
            raise Fault(ASK_AGAIN)


async def borrow(c, refused=""):
    """In a worker: what opens this server right now. The console decides whether this agent may still use it."""
    have = borrowed.get(c["ref"])
    if have and not refused and have["until"] > time.time():
        return have["access"]
    async with httpx.AsyncClient(timeout=45, trust_env=False, verify=TLS) as client:
        r = await client.post(f"http://console:8000/cloud/{os.environ['SLOT']}/{quote(c['ref'], safe='')}", json=dict(login=True, refused=refused), headers={"x-key": os.environ["KEY"], "x-genesis": "1"})
    if r.status_code != 200:
        borrowed.pop(c["ref"], None)
        said = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else None
        raise Fault(said if isinstance(said, str) else "The sign-in to this server did not answer.")
    got = r.json()
    # Asked for again after a few minutes, so access the owner takes away ends soon here too.
    borrowed[c["ref"]] = dict(access=got["access"], until=min(got["expires"] or 1e12, time.time() + 300))
    return got["access"]
