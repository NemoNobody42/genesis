"""An engine's panel opens only for the signed-in owner, on its own address."""

import asyncio
import contextlib
import json
import socket
import unittest

import httpx
import uvicorn
import websockets
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import JSONResponse

from test_boundary import CSRF, RealClient, ServerCase

import panels

PANEL = {"host": "agent-1.localhost"}
NAV = {"sec-fetch-mode": "navigate", "sec-fetch-dest": "document"}


@contextlib.asynccontextmanager
async def serve(app):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", lifespan="off", ws="websockets"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    try:
        yield port
    finally:
        server.should_exit = True
        await task


def engine():
    app = FastAPI()
    app.seen = []

    @app.websocket("/ws")
    async def ws(w: WebSocket):
        app.hosts = w.headers.getlist("host")
        app.seen.append(dict(w.headers))
        await w.accept()
        with contextlib.suppress(Exception):
            while True:
                await w.send_text("echo " + await w.receive_text())

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def any(path: str, req: Request):
        app.seen.append(dict(req.headers))
        r = JSONResponse({"path": path, "body": (await req.body()).decode()})
        r.set_cookie("theme", "x")
        r.set_cookie("genesis", "stolen")
        return r

    return app


class Panel(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.engine = engine()
        self.stack = contextlib.AsyncExitStack()
        port = await self.stack.enter_async_context(serve(self.engine))
        self.addAsyncCleanup(self.stack.aclose)
        self.ready = True
        self.engine_id = "hermes"

        async def forward(slot, action, body):
            assert action == "panel"
            if not self.ready:
                return JSONResponse({}, 409)
            return JSONResponse(dict(engine=self.engine_id, url=f"http://127.0.0.1:{port}", token="engine-secret"))

        layer = next(m for m in self.server.app.user_middleware if m.cls is panels.Panels)
        self.state = layer.kwargs["state"]
        self.state.forward = forward
        self.state.client = RealClient(trust_env=False)
        self.addAsyncCleanup(self.state.client.aclose)

    async def link(self, **headers):
        return await self.http.post(
            "/api/panel", json={"slot": "0"}, headers={**CSRF, "host": "127.0.0.1:8787", **headers})

    async def enter(self):
        await self.login()
        url = (await self.link()).json()["url"]
        self.assertTrue(url.startswith("http://agent-1.localhost:8787/genesis-open?ticket="), url)
        path = url.split("8787", 1)[1]
        r = await self.http.get(path, headers=PANEL)
        self.assertEqual(r.status_code, 200)
        return path, r.headers["set-cookie"].split(";")[0]

    async def test_owner_gets_in_and_the_key_stays_inside(self):
        _, cookie = await self.enter()
        self.http.cookies.clear()
        r = await self.http.get("/api/config?x=1", headers={
            **PANEL, "cookie": cookie + "; genesis=owner; theme=dark",
            "authorization": "Bearer forged", "x-forwarded-for": "1.1.1.1", "x-occ-identity": "forged"})
        self.assertEqual(r.json()["path"], "api/config")
        self.assertNotIn("engine-secret", str(r.headers) + r.text)
        self.assertEqual([v.split("=")[0] for v in r.headers.get_list("set-cookie")], ["theme"])
        (got,) = self.engine.seen
        self.assertEqual(got["authorization"], "Bearer engine-secret")
        self.assertEqual(got["cookie"], "theme=dark")
        self.assertNotIn("x-forwarded-for", got)
        self.assertNotIn("x-occ-identity", got)

    async def test_strangers_are_refused(self):
        self.assertEqual((await self.link()).status_code, 401)
        self.assertEqual((await self.http.get("/", headers=PANEL)).status_code, 401)
        path, cookie = await self.enter()
        self.http.cookies.clear()
        # The ticket works once, and a panel cookie opens only its own agent.
        self.assertEqual((await self.http.get(path, headers=PANEL)).status_code, 403)
        other = {"host": "agent-2.localhost", "cookie": cookie.replace("panel0", "panel1")}
        self.assertEqual((await self.http.get("/", headers=other)).status_code, 401)
        good = {**PANEL, "cookie": cookie}
        for origin in ({}, {"origin": "http://127.0.0.1:8787"}, {"origin": "http://evil.test"}):
            r = await self.http.post("/save", headers={**good, **origin})
            self.assertEqual(r.status_code, 403)
        r = await self.http.post("/save", content="hi", headers={**good, "origin": "http://agent-1.localhost"})
        self.assertEqual(r.json()["body"], "hi")
        # The panel's address never reaches Resonance's own API.
        self.assertEqual((await self.http.get("/api/bots", headers=good)).json()["path"], "api/bots")
        self.server.sessions.clear()
        self.assertEqual((await self.http.get("/", headers=good)).status_code, 401)

    async def test_unknown_addresses_and_missing_engine(self):
        await self.login()
        self.assertEqual((await self.link(host="evil.test")).status_code, 409)
        self.assertEqual((await self.link(host="genesis.local")).status_code, 409)
        r = await self.link(host="genesis.local", **{"x-forwarded-proto": "https"})
        self.assertTrue(r.json()["url"].startswith("https://genesis.local:8440/"))
        self.ready = False
        self.assertEqual((await self.link()).status_code, 409)
        for host in ("agent-0.localhost", "agent-1.localhost.evil.test", "xagent-1.localhost", "genesis.local"):
            self.assertIsNone(panels.slot_of(host), host)
        self.assertEqual(panels.slot_of("genesis.local:8441"), "1")

    async def test_reconnect_requires_top_level_navigation_and_fixed_console_address(self):
        for headers, destination in (
            ({"host": "agent-1.localhost:8787"}, "http://127.0.0.1:8787"),
            ({"host": "agent-1.localhost:8787", "cookie": "panel-source=local"}, "http://localhost:8787"),
            ({"host": "genesis.local:8440", "x-forwarded-proto": "https"}, "https://genesis.local"),
        ):
            r = await self.http.get("/?next=https://evil.test", headers={**headers, **NAV})
            self.assertEqual(r.status_code, 303)
            self.assertEqual(r.headers["location"], destination + "/?resume-panel=0")
            self.assertEqual(r.headers["referrer-policy"], "no-referrer")
            self.assertNotIn("set-cookie", r.headers)
            for extra in ({}, {"sec-fetch-mode": "cors"}, {"sec-fetch-dest": "iframe"}):
                denied = await self.http.get("/avatar", headers={**headers, **extra})
                self.assertEqual(denied.status_code, 401)
                self.assertNotIn("location", denied.headers)
        denied = await self.http.get("/", headers={"host": "genesis.local:8440", **NAV})
        self.assertEqual(denied.status_code, 401)
        for host in ("attacker@localhost", "localhost:99999", "127.0.0.1/other", "genesis.local:8440"):
            self.assertIsNone(panels.address("0", host, True))

    async def test_existing_panel_keeps_serving_during_owner_session_rotation(self):
        _, cookie = await self.enter()
        changed = await self.http.post("/api/session", json={"duration": "30"}, headers=CSRF)
        self.assertEqual(changed.status_code, 200)
        headers = {**PANEL, "cookie": cookie}
        self.assertEqual((await self.http.get("/avatar", headers=headers)).status_code, 200)
        await self.http.post("/api/logout", headers=CSRF)
        self.assertEqual((await self.http.get("/avatar", headers=headers)).status_code, 401)
        r = await self.http.get("/", headers={**headers, **NAV})
        self.assertEqual(r.status_code, 303)

    async def test_openclaw_delegated_http_and_socket_use_matching_host(self):
        self.engine_id = "openclaw"
        _, cookie = await self.enter()
        headers = {**PANEL, "cookie": cookie + "; panel-source=local"}
        r = await self.http.get("/avatar/main?meta=1", headers=headers)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.engine.seen[-1]["host"], "genesis.internal")
        self.assertNotIn("cookie", self.engine.seen[-1])
        async with serve(self.server.app) as port:
            async with websockets.connect(
                f"ws://agent-1.localhost:{port}/ws", additional_headers={"cookie": cookie},
                origin=f"http://agent-1.localhost:{port}", host="127.0.0.1", port=port, proxy=None,
            ) as ws:
                await ws.send("hi")
                self.assertEqual(await ws.recv(), "echo hi")
        self.assertEqual(self.engine.hosts, ["genesis.internal"])
        self.assertEqual(self.engine.seen[-1]["origin"], "http://genesis.internal")
        for headers in self.engine.seen:
            self.assertEqual(headers["x-occ-browser-key"], "engine-secret")

    async def test_live_connection_needs_the_same_sign_in(self):
        _, cookie = await self.enter()
        async with serve(self.server.app) as port:
            origin = f"http://agent-1.localhost:{port}"

            def connect(cookie, origin):
                return websockets.connect(
                    f"ws://agent-1.localhost:{port}/ws", additional_headers={"cookie": cookie},
                    origin=origin, host="127.0.0.1", port=port, proxy=None)

            for bad in ((cookie, "http://evil.test"), ("panel0=guess", origin)):
                with self.assertRaises(websockets.InvalidStatus):
                    await connect(*bad)
            async with connect(cookie, origin) as ws:
                await ws.send("hi")
                self.assertEqual(await ws.recv(), "echo hi")
            self.assertEqual(self.engine.seen[-1]["authorization"], "Bearer engine-secret")


if __name__ == "__main__":
    unittest.main()
