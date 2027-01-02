"""Opens an engine's own settings panel for an agent.

Each panel has its own web address, so its code never runs on the page that
controls Resonance. Resonance asks for no second password: it hands the signed-in
owner a single-use ticket, and adds the engine's key to each request itself, so
the key never reaches the browser. Access ends when the owner signs out.
"""

import asyncio
import json
import re
import secrets
import time
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import HTTPException, Request
from starlette.requests import Request as Incoming
from starlette.responses import HTMLResponse, RedirectResponse, StreamingResponse
from starlette.websockets import WebSocket, WebSocketDisconnect

from engines import CATALOG, access

LAN_PORT = 8440  # genesis.local:8440 is the first agent, 8441 the second
HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
    "trailer", "transfer-encoding", "upgrade",
}
# Never passed on from a browser: they are how an engine recognises Resonance.
PRIVATE = re.compile(r"x-occ-|x-openclaw-|x-forwarded-|x-real-ip|forwarded$|authorization$|cookie$|host$|origin$|referer$|x-genesis|x-hermes-")
MAX_BODY = 60_000_000


def slot_of(host):
    """Which agent's panel an address belongs to, or None for Resonance itself."""
    found = re.fullmatch(r"agent-([1-9]\d?)\.localhost(?::\d+)?", host)
    if found:
        return str(int(found[1]) - 1)
    found = re.fullmatch(r"genesis\.local:(84[4-7]\d)", host)
    if found:
        return str(int(found[1]) - LAN_PORT)
    return None


def address(slot, host, secure):
    """The panel's address, reached the same way the owner reached Resonance."""
    local = re.fullmatch(r"(?:localhost|127\.0\.0\.1)(:\d{1,5})?", host)
    if local:
        port = local[1] or ""
        if port and not 0 < int(port[1:]) <= 65535:
            return None
        return f"http://agent-{int(slot) + 1}.localhost{port}"
    if host in ("genesis.local", "genesis.local:443") and secure:
        return f"https://genesis.local:{LAN_PORT + int(slot)}"
    return None


def reconnect(slot, request, secure):
    """Only redirect the tab opened by Sign in. Fetches still receive 401."""
    if (
        request.method != "GET"
        or request.headers.get("sec-fetch-mode") != "navigate"
        or request.headers.get("sec-fetch-dest") != "document"
    ):
        return None
    host = request.headers.get("host", "").lower()
    local = re.fullmatch(r"agent-[1-9]\d?\.localhost(:\d{1,5})?", host)
    if local:
        # Both loopback names use the same panel address. Return to the
        # hostname that owns the signed-in cookie even after a restart.
        port = local[1] or ""
        if port and not 0 < int(port[1:]) <= 65535:
            return None
        name = "localhost" if request.cookies.get("panel-source") == "local" else "127.0.0.1"
        base = "http://" + name + port
    elif secure and host == f"genesis.local:{LAN_PORT + int(slot)}":
        base = "https://genesis.local"
    else:
        return None
    return RedirectResponse(
        f"{base}/?resume-panel={slot}", status_code=303,
        headers={"cache-control": "no-store", "referrer-policy": "no-referrer"},
    )


def page(text, status):
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
        "<title>Resonance</title><body style='font:17px/1.6 system-ui;max-width:34em;margin:18vh auto;padding:0 20px'>"
        f"<p>{text}</p>",
        status,
        headers={"cache-control": "no-store", "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'"},
    )


class Panels:
    """Sits in front of the console. Every other address passes straight through."""

    def __init__(self, app, state):
        self.app, self.state = app, state

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            hosts = [v.decode("latin1").lower() for k, v in scope["headers"] if k == b"host"]
            slot = slot_of(hosts[0]) if len(hosts) == 1 else None
            if slot is not None:
                if scope["type"] == "websocket":
                    return await self.state.socket(slot, WebSocket(scope, receive, send))
                request = Incoming(scope, receive)
                response = await self.state.serve(slot, request)
                return await response(scope, receive, send)
        await self.app(scope, receive, send)


class State:
    def __init__(self, keys, sessions, forward):
        self.keys, self.sessions, self.forward = keys, sessions, forward
        self.tickets, self.open = {}, {}
        self.client = httpx.AsyncClient(
            trust_env=False, timeout=httpx.Timeout(600, connect=10), follow_redirects=False
        )

    def alive(self, owner):
        return self.sessions.get(owner, 0) > time.time()

    async def target(self, slot):
        reply = await self.forward(slot, "panel", {})
        if reply.status_code != 200:
            raise HTTPException(409, "This agent is not running on an engine with a panel")
        return json.loads(reply.body)

    async def ticket(self, slot, owner, base, localhost=False):
        engine = (await self.target(slot))["engine"]
        now = time.time()
        self.tickets = {k: v for k, v in self.tickets.items() if v[2] > now}
        self.open = {k: v for k, v in self.open.items() if self.alive(v["owner"])}
        key = secrets.token_urlsafe(32)
        self.tickets[key] = (slot, owner, now + 30, CATALOG[engine]["start"], localhost)
        return f"{base}/genesis-open?ticket={key}"

    def session(self, slot, cookies):
        found = self.open.get(cookies.get("panel" + slot, ""))
        return found if found and found["slot"] == slot and self.alive(found["owner"]) else None

    @staticmethod
    def origin(headers, secure):
        return ("https://" if secure else "http://") + headers.get("host", "").lower()

    def passed(self, headers, target, base):
        """The browser's headers without anything that claims an identity."""
        kept = [
            (k, v) for k, v in headers.items()
            if k.lower() not in HOP and not PRIVATE.match(k.lower())
        ]
        jar = SimpleCookie()
        try:
            jar.load(headers.get("cookie", ""))
        except Exception:
            jar = SimpleCookie()
        cookies = "; ".join(
            f"{k}={m.coded_value}" for k, m in jar.items() if not re.fullmatch(r"genesis|panel\d+|panel-source", k)
        )
        if cookies:
            kept.append(("cookie", cookies))
        kept += list(access(target["engine"], target["token"]).items())
        inner = CATALOG[target["engine"]].get("origin") or base
        return kept + [("host", urlsplit(inner).netloc), *([("origin", inner)] if headers.get("origin") else [])]

    async def serve(self, slot, request):
        secure = request.headers.get("x-forwarded-proto") == "https"
        here = self.origin(request.headers, secure)
        if slot not in self.keys:
            return page("There is no agent here.", 404)
        if request.url.path == "/genesis-open":
            found = self.tickets.pop((parse_qs(request.url.query).get("ticket") or [""])[0], None)
            if not found or found[0] != slot or found[2] < time.time() or not self.alive(found[1]):
                return reconnect(slot, request, secure) or page("This link has expired. Open the panel again from the agent in Resonance.", 403)
            key = secrets.token_urlsafe(32)
            self.open[key] = {"slot": slot, "owner": found[1]}
            # A page, not a redirect: the strict cookie is only sent from this site.
            response = HTMLResponse(
                f"<!doctype html><meta charset=utf-8><meta http-equiv=refresh content='0;url={found[3]}'><title>Opening</title>",
                headers={"cache-control": "no-store", "referrer-policy": "no-referrer"},
            )
            response.set_cookie("panel" + slot, key, httponly=True, samesite="strict", secure=secure)
            if not secure:
                response.set_cookie("panel-source", "local" if found[4] else "ip", httponly=True, samesite="strict")
            return response
        if not self.session(slot, request.cookies):
            return reconnect(slot, request, secure) or page("Sign in to Resonance, open the agent and choose its settings button.", 401)
        if request.method not in ("GET", "HEAD") and request.headers.get("origin", "").lower() != here:
            return page("Request refused.", 403)
        try:
            target = await self.target(slot)
        except HTTPException as error:
            return page(error.detail + ".", 409)
        base = target["url"]
        size = request.headers.get("content-length", "0")
        if not size.isdecimal() or int(size) > MAX_BODY:
            return page("That file is too large.", 413)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY:
                return page("That file is too large.", 413)
        path = request.scope.get("raw_path", request.url.path.encode()).decode("latin1").split("?")[0]
        query = request.scope["query_string"].decode("latin1")
        headers = [(k, v) for k, v in self.passed(request.headers, target, base) if k.lower() != "content-length"]
        try:
            upstream = await self.client.send(
                self.client.build_request(
                    request.method, base + path + ("?" + query if query else ""),
                    headers=headers, content=bytes(body) if body else None,
                ),
                stream=True,
            )
        except (httpx.HTTPError, httpx.InvalidURL):
            return page("The panel is not answering yet. Wait a moment and reload.", 503)
        response = StreamingResponse(upstream.aiter_raw(), upstream.status_code)
        response.raw_headers = []
        inner = CATALOG[target["engine"]].get("origin") or base
        for k, v in upstream.headers.multi_items():
            low = k.lower()
            if low in HOP or (low == "set-cookie" and re.match(r"\s*(genesis|panel\d+|panel-source)\s*=", v)):
                continue
            if low == "location" and v.startswith((inner + "/", base + "/")):
                v = "/" + v.split("/", 3)[3]
            response.raw_headers.append((low.encode("latin1"), v.encode("latin1")))
        response.background = Close(upstream)
        return response

    async def socket(self, slot, ws):
        secure = ws.headers.get("x-forwarded-proto") == "https"
        found = slot in self.keys and self.session(slot, ws.cookies)
        if not found or ws.headers.get("origin", "").lower() != self.origin(ws.headers, secure):
            return await ws.close(4403)
        import websockets

        try:
            target = await self.target(slot)
            base = target["url"]
            path = ws.scope.get("raw_path", ws.url.path.encode()).decode("latin1").split("?")[0]
            query = ws.scope["query_string"].decode("latin1")
            headers = [
                (k, v) for k, v in self.passed(ws.headers, target, base)
                if not k.lower().startswith("sec-websocket-") and k.lower() not in ("host", "origin", "user-agent")
            ]
            # websockets already writes Host. Connect to the internal service
            # while presenting one consistent origin and host to the gateway.
            inner = CATALOG[target["engine"]].get("origin") or base
            address = urlsplit(base)
            upstream = await websockets.connect(
                inner.replace("http", "ws", 1) + path + ("?" + query if query else ""),
                host=address.hostname, port=address.port or (443 if address.scheme == "https" else 80),
                additional_headers=headers,
                origin=inner,
                subprotocols=ws.scope.get("subprotocols") or None,
                user_agent_header=ws.headers.get("user-agent"),
                max_size=32_000_000, open_timeout=15, proxy=None,
            )
        except (OSError, HTTPException, TimeoutError, websockets.WebSocketException):
            return await ws.close(1013)
        await ws.accept(upstream.subprotocol)

        async def out():
            while (m := await ws.receive())["type"] != "websocket.disconnect":
                await upstream.send(m["text"] if m.get("text") is not None else m["bytes"])

        async def back():
            async for m in upstream:
                await (ws.send_text(m) if isinstance(m, str) else ws.send_bytes(m))

        async def watch():
            while self.alive(found["owner"]):
                await asyncio.sleep(5)

        tasks = [asyncio.create_task(t()) for t in (out, back, watch)]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await upstream.close()
            code = upstream.close_code or 1000
            try:
                await ws.close(code if code in (1000, 1001, 1008, 1011, 1012, 1013) or 3000 <= code < 5000 else 1011,
                               (upstream.close_reason or "")[:120])
            except (RuntimeError, WebSocketDisconnect):
                pass


class Close:
    def __init__(self, response):
        self.response = response

    async def __call__(self):
        await self.response.aclose()


def install(app, keys, sessions, forward):
    state = State(keys, sessions, forward)
    app.add_middleware(Panels, state=state)

    @app.post("/api/panel")
    async def open_panel(req: Request):
        slot = (await req.json()).get("slot")
        if not isinstance(slot, str) or slot not in keys:
            raise HTTPException(400, "Choose an agent")
        base = address(slot, req.headers.get("host", "").lower(), req.headers.get("x-forwarded-proto") == "https")
        if not base:
            raise HTTPException(409, "Open Resonance at 127.0.0.1 or https://genesis.local to use engine settings")
        localhost = req.headers["host"].lower().split(":")[0] == "localhost"
        return {"url": await state.ticket(slot, req.cookies.get("genesis"), base, localhost)}

    return state
