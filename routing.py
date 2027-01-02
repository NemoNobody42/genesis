"""Owner-configured inference routing. Only the console knows provider keys."""

import asyncio
import ipaddress
import socket
import json
import os
import secrets
import time
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import Response, StreamingResponse

import context
import hangup
from usage import Meter, Stream, reported

ENGINE_WINDOW = 65536  # Hermes will not start on less. Requests are fitted below.

PAUSES = (0, 5, 15, 30)  # seconds before each try, when the servers are only busy
BUSY = object()


def base_url(value):
    value = value.strip().rstrip("/")
    try:
        u = urlsplit(value)
        port = u.port
    except ValueError:
        raise HTTPException(400, "Invalid server address")
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or u.query
        or u.fragment
        or "\\" in value
        or any(c.isspace() for c in value)
        or u.hostname
        in ("console", "graph", "gateway", "169.254.169.254", "0.0.0.0", "::")
    ):
        raise HTTPException(
            400, "Use an HTTP or HTTPS base URL without credentials or a query string"
        )
    host = u.hostname.rstrip(".")
    if not value.isprintable() or host in ("console", "graph", "gateway") or not host:
        raise HTTPException(400, "Invalid inference host")
    try:
        httpx.URL(value)
    except (httpx.InvalidURL, ValueError):
        raise HTTPException(400, "Invalid inference URL")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            address = ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            address = None
    if address and address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    if host in ("localhost", "127.0.0.1", "::1"):
        value = u._replace(
            netloc="host.docker.internal" + (f":{port}" if port else "")
        ).geturl()
    elif address and (
        address.is_link_local
        or address.is_loopback
        or address.is_unspecified
        or address.is_multicast
    ):
        raise HTTPException(400, "Invalid inference address")
    if not u.path or u.path == "/":
        value += "/v1"
    if value.endswith(("/models", "/chat/completions")):
        raise HTTPException(400, "Use the base URL ending in /v1")
    return value


OWN = ("localhost", "host.docker.internal", "127.0.0.1", "::1")
SHARED = ipaddress.ip_network("100.64.0.0/10")  # Tailscale hands these out
NEARBY = {11434: "Ollama", 1234: "LM Studio", 8080: "llama.cpp", 8000: "Model server", 3900: "Model server", 11435: "Ollama"}


def where(url):
    """Who sees what is sent to this model server, in the owner's words."""
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    if host in OWN:
        return "this computer"
    try:
        address = ipaddress.ip_address(host)
        near = address.is_private or address.version == 4 and address in SHARED
    except ValueError:
        near = "." not in host or host.endswith((".local", ".lan", ".internal", ".home.arpa", ".ts.net"))
    return "the owner's own network" if near else "an outside service"


def price(value):
    """What a million tokens cost, in the owner's currency. Nothing for a local model."""
    return value if type(value) in (int, float) and 0 < value <= 10000 else None


def auth(e):
    return {"Authorization": "Bearer " + e["token"]} if e["token"] else {}


async def check(e):
    start = time.monotonic()
    status = "Offline"
    models = []
    try:
        async with (
            asyncio.timeout(12),
            httpx.AsyncClient(timeout=10, trust_env=False) as client,
        ):
            async with client.stream("GET", e["url"] + "/models", headers=auth(e)) as r:
                if r.status_code == 200:
                    data = bytearray()
                    async for chunk in r.aiter_bytes():
                        if len(data) + len(chunk) > 2000000:
                            raise ValueError
                        data.extend(chunk)
                    items = json.loads(data)["data"]
                    if not isinstance(items, list):
                        raise ValueError
                    models = sorted(
                        {
                            x["id"]
                            for x in items
                            if isinstance(x, dict)
                            and isinstance(x.get("id"), str)
                            and 0 < len(x["id"]) <= 256
                        }
                    )[:500]
                    status = (
                        "Connected"
                        if not e.get("model") or e["model"] in models
                        else "Model missing"
                    )
                else:
                    status = (
                        "Key rejected"
                        if r.status_code in (401, 403)
                        else f"HTTP {r.status_code}"
                    )
    except (TimeoutError, httpx.TimeoutException):
        status = "Timed out"
    except (httpx.HTTPError, httpx.InvalidURL):
        pass
    except (ValueError, KeyError, TypeError, RecursionError):
        status = "Invalid response"
    return dict(
        status=status,
        models=models,
        ms=round((time.monotonic() - start) * 1000),
        checked=int(time.time()),
    )


class Router:
    def __init__(self, path, slots):
        self.path = path
        self.slots = slots
        self.health = {}
        self.cooldown = {}
        self.near, self.seen, self.looking = [], 0, None  # see survey()
        self.last = {}
        self.windows = context.Windows()
        self.meter = Meter(path.with_name("usage.json"))
        self.call = lambda *_: None  # the insights ledger, see oversight.py
        self.initial = dict(
            id="default",
            name="Installation default",
            url=os.getenv("MODEL_URL", "http://host.docker.internal:8080/v1").rstrip(
                "/"
            ),
            model=os.getenv("MODEL", "qwen4"),
            token=os.getenv("MODEL_KEY", ""),
            files=True,
            enabled=True,
        )
        self.data = (
            json.loads(path.read_text())
            if path.exists()
            else dict(endpoints=[self.initial], bindings={})
        )
        for item in self.data["endpoints"]:
            if item["id"] == "default" and not item.get("edited"):
                item.update({**self.initial, "enabled": item["enabled"]})

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data))
        tmp.chmod(0o600)
        tmp.replace(self.path)

    def public(self):
        return dict(
            endpoints=[
                {
                    **{k: v for k, v in e.items() if k != "token"},
                    "has_key": bool(e["token"]),
                    "where": where(e["url"]),
                    **self.health.get(e["id"], {}),
                }
                for e in self.data["endpoints"]
            ],
            bindings=self.data["bindings"],
            last=self.last,
        )

    def find(self, key):
        for e in self.data["endpoints"]:
            if e["id"] == key:
                return e
        raise HTTPException(404, "Endpoint no longer exists")

    def parse(self, b):
        old = self.find(b["id"]) if b.get("id") else {}
        url = base_url(b.get("url", ""))
        token = b.get("token", "")
        if not token and not b.get("clear_key") and old.get("token"):
            if url != old["url"]:
                raise HTTPException(
                    400, "Enter a new key or clear the saved key when changing the URL"
                )
            token = old["token"]
        if token and (not token.isascii() or not token.isprintable() or " " in token):
            raise HTTPException(400, "Invalid API key")
        return dict(
            id=old.get("id") or secrets.token_hex(8),
            url=url,
            token=token,
            name=b.get("name", "").strip(),
            model=b.get("model", "").strip(),
            files=b.get("files") is True,
            context=context.number(b.get("context")),
            price_in=price(b.get("price_in")),
            price_out=price(b.get("price_out")),
            enabled=b.get("enabled", True) is True,
        )

    async def discover(self):
        options = [dict(url=f"http://host.docker.internal:{p}/v1", token="") for p in NEARBY]
        probes = await asyncio.gather(*(check(e) for e in options))
        return [
            dict(url=e["url"], **r)
            for e, r in zip(options, probes)
            if r["status"] in ("Connected", "Key rejected")
        ]

    async def survey(self, wait=0):
        """Keep what is known about the model servers fresh. A slow one is not waited for."""
        if not self.looking and time.monotonic() - self.seen > 120:

            async def look():
                try:
                    self.near = (await asyncio.gather(self.discover(), self.update({"action": "check"})))[0]
                    self.seen = time.monotonic()
                except Exception as exc:
                    print("Model survey:", type(exc).__name__, flush=True)
                finally:
                    self.looking = None

            self.looking = asyncio.create_task(look())
        if self.looking and wait:
            await asyncio.wait([self.looking], timeout=wait)

    def known(self, names):
        """The model servers for an agent that helps the owner. No addresses or keys."""
        users = {}
        for slot, name in names.items():
            first = next(iter(self.candidates(slot)), None)
            if first:
                users.setdefault(first["id"], []).append(name)
        ours = {e["url"] for e in self.data["endpoints"]}
        return dict(
            set_up=[
                dict(
                    name=e["name"], model=e["model"], runs_on=where(e["url"]),
                    state="switched off by the owner" if not e["enabled"]
                    else self.health.get(e["id"], {}).get("status", "not checked yet"),
                    answers_for=users.get(e["id"], []),
                )
                for e in self.data["endpoints"]
            ],
            found_but_not_set_up=[
                dict(
                    name=NEARBY.get(urlsplit(n["url"]).port, "Model server"), runs_on="this computer",
                    models=[m[:80] for m in n["models"] if m.isprintable()][:12],
                )
                for n in self.near
                if n["url"] not in ours
            ],
        )

    def bind(self, i, key):
        if i not in self.slots:
            raise HTTPException(404)
        if key:
            self.find(key)
            self.data["bindings"][i] = key
        else:
            self.data["bindings"].pop(i, None)
        self.last.pop(i, None)
        self.save()

    async def update(self, body):
        action = body.get("action")
        items = self.data["endpoints"]
        if action == "check":
            targets = [e for e in items if e["enabled"]]
            results = await asyncio.gather(*(check(e) for e in targets))
            for e, status in zip(targets, results):
                if e in items:
                    self.health[e["id"]] = status
                    if status["status"] == "Connected":
                        self.cooldown.pop(e["id"], None)
        elif action == "discover":
            return await self.discover()
        elif action in ("save", "test"):
            e = self.parse(body)
            if action == "test":
                return await check(e)
            if (
                not e["name"].isprintable()
                or not 0 < len(e["name"]) <= 64
                or not 0 < len(e["model"]) <= 256
            ):
                raise HTTPException(400, "Enter a name and model ID")
            if any(
                x["name"].casefold() == e["name"].casefold() and x["id"] != e["id"]
                for x in items
            ):
                raise HTTPException(400, "Give this endpoint a unique name")
            if body.get("id"):
                e["edited"] = True
                items[items.index(self.find(e["id"]))] = e
            elif len(items) < 16:
                items.append(e)
            else:
                raise HTTPException(400, "Limit of 16 endpoints")
            self.health.pop(e["id"], None)
            self.cooldown.pop(e["id"], None)
            self.save()
        elif action == "bind":
            self.bind(body["slot"], body.get("endpoint", ""))
        elif action in ("up", "down", "delete", "toggle"):
            e = self.find(body["id"])
            index = items.index(e)
            if action == "delete":
                if e["id"] in self.data["bindings"].values():
                    raise HTTPException(
                        409, "Reassign pinned agents before deleting this endpoint"
                    )
                items.remove(e)
            elif action == "toggle":
                e["enabled"] = not e["enabled"]
                self.health.pop(e["id"], None)
            else:
                items.insert(
                    max(0, index + (-1 if action == "up" else 1)), items.pop(index)
                )
            self.save()
        else:
            raise HTTPException(400, "Unknown operation")
        return self.public()

    def candidates(self, i, files=False):
        pin = self.data["bindings"].get(i)
        items = [
            e
            for e in self.data["endpoints"]
            if e["enabled"]
            and (not pin or e["id"] == pin)
            and (not files or e["files"])
        ]
        ready = [e for e in items if self.cooldown.get(e["id"], 0) <= time.monotonic()]
        return ready or items

    def count(self, i, e, tokens, began):
        self.meter.add(i, tokens)
        self.call(i, e, tokens, (time.monotonic() - began) * 1000)

    async def relay(self, i, request, operation):
        """Pass a request to a model server. Stop working on it as soon as nobody waits for the answer."""
        await request.body()
        gone = hangup.watch(request)
        task = asyncio.create_task(self._relay(i, request, operation))
        try:
            while not (await asyncio.wait([task], timeout=1))[0]:
                if await gone():
                    raise HTTPException(499, "Nobody waits for this answer any more")
            return task.result()
        finally:
            gone.stop()
            task.cancel()

    async def _relay(self, i, request, operation):
        try:
            body = await request.json() if request.method == "POST" else {}
        except (ValueError, RecursionError):
            raise HTTPException(400, "Invalid JSON")
        if not isinstance(body, dict) or not isinstance(body.get("messages", []), list):
            raise HTTPException(400, "Invalid inference request")
        files = request.headers.get("x-genesis-files") == "1" or any(
            isinstance(m.get("content"), list)
            and any(
                p.get("type") == "image_url"
                for p in m["content"]
                if isinstance(p, dict)
            )
            for m in body.get("messages", [])
            if isinstance(m, dict)
        )
        wanted = body.get("max_tokens") or body.get("max_completion_tokens") or 0
        wanted = min(wanted, 2048) if type(wanted) is int else 0
        choices = self.candidates(i, files)
        if not choices:
            raise HTTPException(503, "No eligible endpoint")
        chat = operation == "chat/completions"
        end = time.monotonic() + (context.ANSWER if chat else 60)
        for pause in PAUSES if chat else PAUSES[:1]:
            await asyncio.sleep(pause)
            if (answer := await self._ask(i, request, operation, body, wanted, choices, end)) is not BUSY:
                return answer
        raise HTTPException(503, "No inference server responded")

    async def _ask(self, i, request, operation, body, wanted, choices, end):
        """Try each server once. BUSY if one of them may well answer in a moment."""
        busy = False
        share = (end - time.monotonic()) / len(choices)
        for e in choices:
            began = time.monotonic()
            budget = min(share, end - began)
            if budget <= 1:
                break
            client = httpx.AsyncClient(
                timeout=httpx.Timeout(budget, connect=min(10, budget)), trust_env=False
            )
            stream = False
            try:
                if operation == "props":
                    url = e["url"].removesuffix("/v1") + "/props"
                else:
                    url = e["url"] + "/" + operation
                sent, window, changes = None, None, []
                if request.method == "POST":
                    sent = {**body, "model": e["model"]}
                    # Small requests fit anywhere, so do not ask the server its size.
                    if context.estimate(sent) + wanted > 3000:
                        window = await self.windows.get(e, auth(e))
                        sent, changes = context.fit(sent, window)
                kwargs = {"json": sent} if sent else {}
                req = client.build_request(
                    request.method, url, headers=auth(e), **kwargs
                )
                res = await asyncio.wait_for(
                    client.send(req, stream=True), timeout=budget
                )
                # Too long for this model: send a smaller copy, never give up.
                for attempt in range(6):
                    if res.status_code not in (400, 413, 422, 500) or not sent:
                        break
                    text = (await res.aread())[:20000].decode("utf-8", "replace")
                    if not context.refused(res.status_code, text):
                        break
                    size = context.estimate(sent)
                    stated = context.stated_window(text)
                    if attempt == 0 and stated:
                        self.windows.learn(e, stated)
                        window = min(window or stated, stated)
                    sent, changes = context.fit(
                        {**body, "model": e["model"]},
                        window or context.DEFAULT_WINDOW,
                        limit=size * 0.7,
                    )
                    if context.estimate(sent) >= size:
                        break
                    if not stated:
                        self.windows.learn(e, max(1024, size))
                    req = client.build_request("POST", url, headers=auth(e), json=sent)
                    res = await asyncio.wait_for(
                        client.send(req, stream=True), timeout=budget
                    )
                if res.status_code in (500, 502, 503, 504, 429, 408):
                    self.cooldown[e["id"]] = time.monotonic() + 15
                    busy = busy or res.status_code != 500
                    continue
                if res.status_code in (401, 403, 404) and e is not choices[-1]:
                    continue
                if not res.is_success:
                    raise HTTPException(
                        res.status_code if res.status_code >= 400 else 502,
                        "Provider rejected request",
                    )
                if operation == "models":
                    try:
                        data = json.loads(await res.aread())
                        match = next(
                            (m for m in data["data"] if m["id"] == e["model"]), {}
                        )
                    except (ValueError, KeyError, TypeError):
                        raise HTTPException(502, "Invalid model list")
                    size = context.number(match.get("context_length")) or 0
                    return {
                        "object": "list",
                        "data": [
                            {
                                **match,
                                "id": "genesis",
                                "object": "model",
                                "context_length": max(size, ENGINE_WINDOW),
                            }
                        ],
                    }
                if operation == "chat/completions":
                    self.last[i] = dict(
                        id=e["id"], name=e["name"], time=int(time.time())
                    )
                if body.get("stream"):

                    seen = Stream()

                    async def chunks():
                        try:
                            async for chunk in res.aiter_bytes():
                                seen.feed(chunk)
                                yield chunk
                        finally:
                            self.count(i, e, seen.finish(), began)
                            await res.aclose()
                            await client.aclose()

                    stream = True
                    return StreamingResponse(chunks(), media_type="text/event-stream")
                content = await res.aread()
                if operation == "chat/completions":
                    try:
                        tokens = reported(json.loads(content))
                    except (ValueError, RecursionError):
                        tokens = None
                    self.count(i, e, tokens, began)
                return Response(
                    content,
                    media_type="application/json",
                    headers={
                        "X-Genesis-Endpoint": e["name"]
                        .encode("ascii", "replace")
                        .decode(),
                        **({"X-Genesis-Window": str(window)} if window else {}),
                        **(
                            {"X-Genesis-Compacted": ", ".join(changes)[:200]}
                            if changes
                            else {}
                        ),
                    },
                )
            except (httpx.TransportError, httpx.InvalidURL, TimeoutError) as exc:
                self.cooldown[e["id"]] = time.monotonic() + 15
                busy = busy or isinstance(exc, httpx.ConnectTimeout)
            finally:
                if not stream:
                    await client.aclose()
        if busy:
            return BUSY
        raise HTTPException(503, "No inference server responded")
