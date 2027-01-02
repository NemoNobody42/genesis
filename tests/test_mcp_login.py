import base64
import contextlib
import hashlib
import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import connections
import integrations
import mcp_login
from cloud import Fault
from test_boundary import CSRF, KEYS, ServerCase


class Provider:
    """A tool server that wants a sign-in, as the MCP standard describes it. It speaks real HTTP."""

    def __init__(self):
        self.tokens, self.refreshes, self.codes, self.clients, self.log = set(), set(), {}, {}, []
        self.seconds, self.picky, self.closed, self.resource = 3600, False, False, None
        tools = FastMCP("t", stateless_http=True, json_response=True, transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

        @tools.tool()
        def add(a: int, b: int) -> int:
            """Add two numbers"""
            return a + b

        inner = tools.streamable_http_app()

        @contextlib.asynccontextmanager
        async def life(_):
            async with tools.session_manager.run():
                yield

        app = FastAPI(lifespan=life)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.root = f"http://127.0.0.1:{self.port}"

        @app.middleware("http")
        async def guard(req: Request, nxt):
            if req.url.path == "/mcp" and req.headers.get("authorization", "")[7:] not in self.tokens:
                self.log.append("401")
                return JSONResponse({}, 401, {"WWW-Authenticate": f'Bearer resource_metadata="{self.root}/meta", scope="tools"'})
            return await nxt(req)

        @app.get("/meta")
        async def meta():
            return dict(resource=self.resource or self.root + "/mcp", authorization_servers=[self.root])

        @app.get("/.well-known/oauth-authorization-server")
        async def server():
            return dict(issuer=self.root, authorization_endpoint=self.root + "/authorize", token_endpoint=self.root + "/token", revocation_endpoint=self.root + "/revoke",
                        response_types_supported=["code"], code_challenge_methods_supported=["S256"], scopes_supported=["tools", "offline_access"], **({} if self.closed else {"registration_endpoint": self.root + "/register"}))

        @app.post("/register")
        async def register(body: dict):
            if self.picky and body["redirect_uris"][0].startswith("https"):
                return JSONResponse(dict(error="invalid_redirect_uri"), 400)
            self.clients["app1"] = body
            return JSONResponse(dict(client_id="app1", redirect_uris=body["redirect_uris"]), 201)

        @app.post("/revoke")
        async def revoke(req: Request):
            self.log.append("revoked " + parse_qs((await req.body()).decode())["token"][0])
            return {}

        @app.post("/token")
        async def token(req: Request):
            form = {k: v[0] for k, v in parse_qs((await req.body()).decode()).items()}
            self.log.append(form["grant_type"])
            if form["grant_type"] == "authorization_code":
                want = self.codes.pop(form["code"], None)
                proof = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                if not want or want["code_challenge"] != proof or want["redirect_uri"] != form["redirect_uri"] or form["resource"] != self.root + "/mcp":
                    return JSONResponse(dict(error="invalid_grant"), 400)
            elif form["refresh_token"] not in self.refreshes:
                return JSONResponse(dict(error="invalid_grant"), 400)
            n = len(self.log)
            self.refreshes = {f"refresh{n}"}
            self.tokens = {f"access{n}"}
            return dict(access_token=f"access{n}", refresh_token=f"refresh{n}", token_type="bearer", expires_in=self.seconds)

        app.mount("/", inner)
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error"))
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.02)

    def allow(self, link):
        """The owner clicks Allow. Returns what comes back to Resonance."""
        ask = {k: v[0] for k, v in parse_qs(urlsplit(link).query).items()}
        self.codes["code1"] = ask
        return ask


class SigningIn(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.login()
        self.far = Provider()
        self.addCleanup(lambda: setattr(self.far.server, "should_exit", True))
        self.enterContext(mock.patch.object(connections, "reachable", lambda url, kind="": url))
        self.library, self.logins = self.server.library_state, self.server.library_state.logins
        self.library.push = mock.AsyncMock()
        self.library.adopt = mock.AsyncMock()
        integrations._listed.clear()
        mcp_login.borrowed.clear()

    async def post(self, path, **body):
        r = await self.http.post("/api/" + path, json=body, headers=CSRF)
        return r.status_code, r.json()

    async def add(self, **more):
        code, got = await self.post("connections", action="save", kind="mcp", name="Far", url=self.far.root + "/mcp", allow=[], login=True, **more)
        self.assertEqual(200, code, got)
        return got[-1]

    async def sign_in(self, **more):
        item = await self.add(**more)
        code, got = await self.post("cloud", action="start", id=item["id"])
        self.assertEqual(200, code, got)
        ask = self.far.allow(got["accounts"][item["id"]]["waiting"]["link"])
        r = await self.http.get("/oauth/callback", params=dict(state=ask["state"], code="code1", iss=self.far.root), headers={"sec-fetch-site": "cross-site"})
        self.assertIn("You are signed in", r.text)
        return item["id"], ask

    async def test_the_whole_way(self):
        code, got = await self.post("connections", action="discover", kind="mcp", url=self.far.root + "/mcp")
        self.assertEqual(400, code)
        self.assertIn("Sign in with my account", got["detail"])
        ident, ask = await self.sign_in()
        self.assertEqual("tools offline_access", ask["scope"])
        code, tools = await self.post("connections", action="discover", id=ident, kind="mcp", url=self.far.root + "/mcp", login=True)
        self.assertEqual((200, ["add"]), (code, [t["id"] for t in tools]), tools)
        shown = json.dumps((await self.http.get("/api/connections")).json()) + json.dumps((await self.http.get("/api/cloud")).json())
        self.assertNotIn("access3", shown)
        self.assertNotIn("refresh3", shown)
        # The way back works once.
        r = await self.http.get("/oauth/callback", params=dict(state=ask["state"], code="code1"))
        self.assertIn("Not signed in", r.text)

    async def test_an_agent_borrows_what_it_was_given(self):
        ident, _ = await self.sign_in()
        item = self.library.find(ident)
        item["allow"] = ["add"]

        async def lend(client, url, **kw):
            return await self.http.post(urlsplit(url).path, json=kw["json"], headers=kw["headers"])

        url = f"/cloud/0/{ident}"
        self.assertEqual(403, (await self.http.post(url, json=dict(login=True), headers={**CSRF, "x-key": KEYS["0"]})).status_code)
        self.assertEqual(403, (await self.http.post(url, json=dict(login=True), headers={**CSRF, "x-key": "no"})).status_code)
        item["agents"]["0"] = "allow"
        c = next(g for g in self.library.given("0") if g["ref"] == ident)
        self.assertEqual(("", True), (c["token"], c["login"]))

        async def borrow(c, refused=""):
            r = await self.http.post(url, json=dict(login=True, refused=refused), headers={**CSRF, "x-key": KEYS["0"]})
            if r.status_code != 200:
                raise Fault(r.json()["detail"])
            return r.json()["access"]

        with mock.patch.object(mcp_login, "borrow", borrow):
            self.assertEqual("5", await integrations.call(c, "add", dict(a=2, b=3)))
            self.far.tokens = set()  # the server ended it early: refreshed once, without the owner
            self.assertEqual("9", await integrations.call(c, "add", dict(a=4, b=5)))
            self.assertEqual(1, self.far.log.count("refresh_token"))
            self.far.tokens, self.far.refreshes = set(), set()
            with self.assertRaises(integrations.Problem) as caught:
                await integrations.call(c, "add", dict(a=4, b=5))
            self.assertIn("sign in again", str(caught.exception))
        self.assertFalse(self.logins.about(item)["signed"])

    async def test_expired_is_renewed_before_use_and_forgetting_revokes(self):
        self.far.seconds = 1
        ident, _ = await self.sign_in()
        self.far.seconds = 3600
        first = self.logins.saved[ident]["access"]
        now = (await self.logins.token(self.library.find(ident)))["access"]
        self.assertNotEqual(first, now)
        self.assertEqual(now, (await self.logins.token(self.library.find(ident)))["access"])
        await self.post("cloud", action="forget", id=ident)
        self.assertIn("revoked " + "refresh" + now[6:], self.far.log)
        self.assertNotIn("access", self.logins.saved[ident])

    async def test_a_sign_in_never_follows_a_changed_address(self):
        ident, _ = await self.sign_in()
        await self.post("connections", action="save", id=ident, kind="mcp", url="https://elsewhere.example/mcp", allow=[], login=True)
        with self.assertRaises(Fault):
            await self.logins.token(self.library.find(ident))
        await self.post("connections", action="save", id=ident, kind="mcp", url=self.far.root + "/mcp", allow=["add"], token="abc")
        self.assertNotIn(ident, self.logins.saved)

    async def test_https_address_first_then_this_computer(self):
        self.far.picky = True
        item = await self.add()
        for picky, back in ((False, "https://genesis.example/oauth/callback"), (True, "http://127.0.0.1:8765/oauth/callback")):
            self.far.picky = picky
            await self.logins.start(self.library.find(item["id"]), "genesis.example", True)
            self.assertEqual(back, self.logins.waiting[item["id"]]["back"])

    async def test_own_client(self):
        self.far.closed = True
        item = await self.add()
        code, got = await self.post("cloud", action="start", id=item["id"])
        self.assertEqual(400, code)
        self.assertIn("client ID", got["detail"])
        ident, ask = await self.sign_in(client="mine", secret="s3cret")
        self.assertEqual("mine", ask["client_id"])
        shown = self.logins.about(self.library.find(ident))
        self.assertEqual(("mine", "********"), (shown["client"], shown["secret"]))

    async def test_servers_that_lie(self):
        item = self.library.find((await self.add())["id"])
        self.far.resource = "https://bank.example/mcp"
        with self.assertRaises(Fault):
            await self.logins.start(item, "localhost:8787", False)
        self.far.resource = None
        await self.logins.start(item, "localhost:8787", False)
        ask = self.far.allow(self.logins.waiting[item["id"]]["link"])
        self.assertEqual("http://localhost:8787/oauth/callback", ask["redirect_uri"])
        r = await self.http.get("/oauth/callback", params=dict(state=ask["state"], code="code1", iss="https://evil.example"))
        self.assertIn("Not signed in", r.text)
        self.assertNotIn("authorization_code", self.far.log)
        for bad in ("http://other.example/x", "javascript:alert(1)", "https://u@x.example/", "https://x.example/#a", ""):
            with self.assertRaises(Fault, msg=bad):
                mcp_login.trusted(bad, self.far.root)
        with self.assertRaises(Fault):
            mcp_login.trusted("http://far.example/x", "https://far.example/mcp")


if __name__ == "__main__":
    unittest.main()
