"""A web browser for agents: open pages, read them, click and type.

Modeled on Noesis. The browser runs in a container of its own that can reach only the console. Its way to the internet is
the small proxy below, which connects to public HTTPS sites and nothing else, so no page can reach the owner's home
network or other parts of Genesis. Each agent has its own cookies. The console drives it, and decides what an agent may
do there. It does not pretend to be a person: when a site asks for proof of one, the owner can do it in the live view.
"""

import asyncio
import base64
import contextlib
import json
import os
import re
import secrets
import socket
import time
from urllib.parse import quote, urlsplit

import httpx

from cloud import Fault

KIND = "browser"
ADDRESS = "browser:"  # what stands in a connection's address
WIDTH, HEIGHT = 1280, 800
PART, SHOWN = 6000, 60  # letters and elements in one answer
IDLE, GRANT, MINE = 900, 3600, 25  # seconds: until a page is closed, that an approval covers a site, that the owner keeps the wheel

_number = dict(type="integer", description="The element's number from the last answer")
# name: (label for the owner, whether it only looks, description for the agent, arguments, required)
TOOLS = {
    "open": ("Open pages", True, "Open a web page in your browser, by its https address. Answers with the page's text and its numbered links, buttons and fields.", dict(url=dict(type="string")), ["url"]),
    "read": ("Read pages", True, "Read the page that is open now. Use part 2 and up for the rest of a long one.", dict(part=dict(type="integer")), []),
    "scroll": ("Scroll", True, "Scroll the open page, for pages that load more as you go down.", dict(direction=dict(type="string", enum=["down", "up"])), ["direction"]),
    "back": ("Go back", True, "Go back to the page before.", {}, []),
    "picture": ("Take pictures of pages", True, "Take a picture of what the browser shows now, to look at it or to show the owner.", {}, []),
    "click": ("Click", False, "Click a link or button by its number. The owner may have to approve it first.", dict(number=_number), ["number"]),
    "type": ("Fill in fields", False, "Type into a field, or choose from a list, by its number. Replaces what is there. submit presses Enter afterwards. Never for passwords or payment details: only the owner enters those.",
             dict(number=_number, text=dict(type="string"), submit=dict(type="boolean")), ["number", "text"]),
}
FINAL = re.compile(r"\b(buy|purchase|order|pay|payment|checkout|check out|subscribe|donate|bid|transfer|send|publish|post|delete|remove|cancel|confirm|book|reserve|sign up|create account|"
                   r"accept|agree|authori[sz]e|allow|install|download|kaufen|bestellen|bezahlen|löschen|senden|acheter|payer|commander|supprimer|envoyer|comprar|pagar|eliminar|enviar)\b", re.I)
HUMAN = re.compile(r"verify (?:that )?you(?:'re| are) (?:a )?human|are you a robot|unusual traffic from your|press (?:&|and) hold|i'?m not a robot|checking your browser|just a moment\.\.\.", re.I)


def validate(c):
    if c.get("url") != ADDRESS or any(x not in TOOLS for x in c["allow"]):
        raise ValueError("Invalid browser connection")


def reads(name):
    return name in TOOLS and TOOLS[name][1]


def menu():
    return [dict(id=k, name=v[0], group="Looking" if v[1] else "Acting", now="", suggest=v[1]) for k, v in TOOLS.items()]


def specs(c):
    return [dict(type="function", function=dict(name=k, description=v[2], parameters=dict(type="object", properties=v[3], required=v[4]))) for k, v in TOOLS.items() if k in c["allow"]]


# Worker side


class Hold(Exception):
    """The console wants the owner's word first. `args` say exactly what would happen."""

    def __init__(self, args, why):
        super().__init__(why)
        self.args_, self.why = args, why


async def ask(c, name, args):
    """Hand one step to the console. `first` in it asks for approval whatever the settings say."""
    args = dict(args)
    first = args.pop("first", False) is True
    if name not in c["allow"]:
        raise PermissionError
    async with httpx.AsyncClient(timeout=75, trust_env=False) as client:
        r = await client.post(f"http://console:8000/cloud/{os.environ['SLOT']}/{quote(c['ref'], safe='')}", json=dict(browse=name, args=args, first=first), headers={"x-key": os.environ["KEY"], "x-genesis": "1"})
    got = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200:
        raise Fault(got["detail"] if isinstance(got.get("detail"), str) else "The browser did not answer.")
    if "hold" in got:
        raise Hold(got["hold"], got["why"])
    if "data" in got:
        import integrations

        files = integrations.brought.get()
        if files is not None:
            files.append(("page.jpg", base64.b64decode(got["data"])))
    return got["text"]


# The way out


class Door:
    """A proxy for the browser's container alone. It opens encrypted connections to public addresses, and nothing else."""

    def __init__(self, port=8899):
        self.port, self.server, self.open = port, None, 0

    async def start(self):
        self.server = await asyncio.start_server(self.serve, None, self.port, limit=16384)

    async def friend(self, peer):
        try:
            found = await asyncio.get_running_loop().getaddrinfo("browser", None, type=socket.SOCK_STREAM)
        except OSError:
            return False
        return peer in {f[4][0] for f in found}

    async def serve(self, reader, writer):
        import internet

        self.open += 1
        other = None
        try:
            async with asyncio.timeout(20):
                head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")[0].split(" ")
                if head[0] != "CONNECT":
                    # Plain http is never passed on. The same address may answer with encryption.
                    at = urlsplit(head[1] if len(head) > 1 else "")
                    if at.scheme == "http" and at.hostname and at.port in (None, 80):
                        to = "https://" + at.hostname + (at.path or "/") + ("?" + at.query if at.query else "")
                        writer.write(f"HTTP/1.1 307 Temporary Redirect\r\nLocation: {to}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode("latin-1"))
                        await writer.drain()
                    return
                try:
                    if self.open > 256 or head[0] != "CONNECT" or not head[1].endswith(":443") or not await self.friend(writer.get_extra_info("peername")[0]):
                        raise ValueError
                    name, _, _ = internet._target("https://" + head[1])
                    addr = await internet._pin(name)
                    other = await asyncio.open_connection(str(addr), 443)
                except (OSError, ValueError, IndexError):
                    writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                    return await writer.drain()
                writer.write(b"HTTP/1.1 200 OK\r\n\r\n")
                await writer.drain()
            await asyncio.gather(self.pipe(reader, other[1]), self.pipe(other[0], writer))
        except (OSError, ValueError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            self.open -= 1
            for w in (writer, other and other[1]):
                if w:
                    w.close()

    @staticmethod
    async def pipe(reader, writer):
        try:
            while block := await asyncio.wait_for(reader.read(65536), 300):
                writer.write(block)
                await writer.drain()
        finally:
            writer.close()


# Driving it. What follows runs apart from the page's own scripts, which can neither see nor change it.

LOOK = r"""(part) => {
  const seen = [], g = globalThis, sel = 'a[href],button,input:not([type=hidden]),textarea,select,summary,[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],[role=menuitem],[role=option],[role=combobox],[contenteditable=""],[contenteditable=true]';
  const walk = (root) => { for (const e of root.querySelectorAll('*')) { if (e.matches(sel)) seen.push(e); if (e.shadowRoot) walk(e.shadowRoot); } };
  walk(document);
  g.els = seen.filter((e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.opacity !== '0' && !e.disabled; }).slice(0, 1200);
  g.say = (e) => {
    const t = e.tagName.toLowerCase(), near = e.labels?.[0]?.innerText || e.getAttribute('aria-label') || (e.getAttribute('aria-labelledby') || '').split(' ').map((i) => document.getElementById(i)?.innerText || '').join(' ');
    const own = /^(input|textarea|select)$/.test(t) && !/^(submit|button|reset)$/.test(e.type) ? near || e.placeholder || e.name : e.innerText || near || e.value || e.title || e.querySelector('img')?.alt || '';
    return String(own || '').trim().replace(/\s+/g, ' ').slice(0, 90);
  };
  g.private = (e) => /^(password|file)$/.test(e.type) || /(^| )(cc-|one-time-code|current-password|new-password)/.test(e.autocomplete || '') || /card.?(no|num)|cvv|cvc|csc|iban|\bssn\b|passport|passw/i.test([e.name, e.id, g.say(e)].join(' '));
  g.sort = (e) => { const t = e.tagName.toLowerCase(), r = e.getAttribute('role'); return t === 'a' ? 'link' : t === 'select' ? 'list' : t === 'textarea' || e.isContentEditable ? 'field' : t === 'input' ? (/^(submit|button|image|reset)$/.test(e.type) ? 'button' : /^(checkbox|radio)$/.test(e.type) ? e.type : 'field') : r || 'button'; };
  const from = (part - 1) * %d, text = (document.body?.innerText || '').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n');
  return { title: document.title.slice(0, 200), url: location.href, count: g.els.length, size: text.length, text: text.slice((part - 1) * %d, part * %d),
    els: g.els.slice(from, from + %d).map((e, i) => [from + i, g.sort(e), g.say(e), g.private(e) ? 'only the owner fills this in' : /^(checkbox|radio)$/.test(e.type) ? (e.checked ? 'ticked' : 'not ticked') : e.tagName === 'SELECT' ? [...e.options].slice(0, 20).map((o) => (o.selected ? '*' : '') + o.text.trim().slice(0, 40)).join(', ') : g.sort(e) === 'field' ? String(e.value || '').slice(0, 60) : '']) };
}""" % (SHOWN, PART, PART, SHOWN)
FIND = r"""(n) => { const g = globalThis, e = g.els?.[n]; if (!e || !e.isConnected) return null;
  e.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  const r = e.getBoundingClientRect(), f = e.form, go = f && [...f.querySelectorAll('button:not([type=button]):not([type=reset]),input[type=submit]')][0];
  const plain = e.tagName === 'A' && /^https?:$/.test(e.protocol) && !e.onclick;
  return { kind: g.sort(e), label: g.say(e), secret: g.private(e), plain, go: go ? g.say(go) : '', locked: !!(f && [...f.elements].some((x) => x.type === 'password')), x: r.x + Math.min(r.width / 2, r.width - 1), y: r.y + Math.min(r.height / 2, 400) }; }"""
FILL = r"""([n, text]) => { const e = globalThis.els[n]; e.focus();
  if (e.tagName === 'SELECT') { const want = text.trim().toLowerCase(), o = [...e.options].find((o) => o.text.trim().toLowerCase() === want) || [...e.options].find((o) => o.text.toLowerCase().includes(want)); if (!o) return 'no such choice'; e.value = o.value; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); return 'chosen'; }
  if (e.isContentEditable) { getSelection().selectAllChildren(e); return 'ready'; }
  if (!('select' in e)) return 'not a field';
  e.select(); return 'ready'; }"""


class Gone(ConnectionError):
    pass


class Chrome:
    """One connection to the browser's control port, shared by every agent's pages."""

    def __init__(self, host="browser", port=9223):
        self.host, self.port, self.ws, self.task, self.lock = host, port, None, None, asyncio.Lock()
        self.waiting, self.n, self.heard = {}, 0, lambda method, params, session: None

    async def up(self):
        async with self.lock:
            if self.ws is not None:
                return False
            import websockets

            try:
                # It answers only to a numeric address, which also keeps web pages from using this port.
                found = await asyncio.get_running_loop().getaddrinfo(self.host, self.port, family=socket.AF_INET, type=socket.SOCK_STREAM)
                at = f"{found[0][4][0]}:{self.port}"
                async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
                    path = urlsplit((await client.get(f"http://{at}/json/version")).json()["webSocketDebuggerUrl"]).path
                self.ws = await websockets.connect(f"ws://{at}{path}", max_size=40_000_000, proxy=None, open_timeout=5)
            except (OSError, httpx.HTTPError, KeyError, ValueError, websockets.WebSocketException, TimeoutError):
                raise Fault("The browser is not running. The owner can install it under Settings, Connections.") from None
            self.task = asyncio.create_task(self.listen(self.ws))
        await self("Target.setDiscoverTargets", discover=True)
        return True

    async def listen(self, ws):
        with contextlib.suppress(Exception):
            async for raw in ws:
                said = json.loads(raw)
                if "id" in said:
                    if (w := self.waiting.pop(said["id"], None)) and not w.done():
                        w.set_result(said)
                else:
                    self.heard(said.get("method"), said.get("params") or {}, said.get("sessionId"))
        self.ws = None
        for w in self.waiting.values():
            if not w.done():
                w.set_exception(Gone())
        self.waiting.clear()

    async def __call__(self, method, session=None, patience=20, **params):
        if self.ws is None:
            raise Gone
        self.n += 1
        ident = self.n
        done = self.waiting[ident] = asyncio.get_running_loop().create_future()
        try:
            await self.ws.send(json.dumps(dict(id=ident, method=method, params=params, **({"sessionId": session} if session else {}))))
            async with asyncio.timeout(patience):
                said = await done
        except TimeoutError:
            raise Fault("The page does not respond. Open another one.") from None
        except Exception as exc:
            raise exc if isinstance(exc, Gone) else Gone() from None
        finally:
            self.waiting.pop(ident, None)
        if "error" in said:
            raise Gone if "ession" in str(said["error"]) else Fault("The browser could not do that. Read the page again.")
        return said["result"]


class Window:
    """One agent's own browser: its cookies, and the pages it has open."""

    def __init__(self, chrome, context):
        self.chrome, self.context, self.tabs, self.used, self.owner, self.saved = chrome, context, [], time.monotonic(), 0, 0
        self.news = []

    async def adopt(self, target):
        session = (await self.chrome("Target.attachToTarget", targetId=target, flatten=True))["sessionId"]
        self.tabs.append((target, session))
        await self.chrome("Page.enable", session)
        await self.chrome("Emulation.setDeviceMetricsOverride", session, width=WIDTH, height=HEIGHT, deviceScaleFactor=1, mobile=False)
        return session

    @property
    def page(self):
        return self.tabs[-1][1]

    async def run(self, script, arg, fresh=False):
        """Run one of the scripts above. `fresh` is for the one that prepares the rest."""
        frame = (await self.chrome("Page.getFrameTree", self.page))["frameTree"]["frame"]["id"]
        world = (await self.chrome("Page.createIsolatedWorld", self.page, frameId=frame, worldName="genesis"))["executionContextId"]
        said = await self.chrome("Runtime.evaluate", self.page, contextId=world, returnByValue=True, expression=f"({script})({json.dumps(arg)})")
        if "exceptionDetails" in said:
            raise Fault("This page cannot be read." if fresh else "The page changed. Read it again first.")
        return said["result"].get("value")

    async def settle(self, most=12.0):
        """Wait until a page that was opened or changed has come to rest."""
        end, calm, last = time.monotonic() + most, 0, None
        await asyncio.sleep(0.25)
        while time.monotonic() < end and calm < 2:
            try:
                now = await self.chrome("Runtime.evaluate", self.page, patience=5, returnByValue=True, expression="[document.readyState, location.href, document.body?.innerText.length || 0].join()")
                now = now["result"].get("value", "")
            except Fault:
                now = ""
            calm = calm + 1 if now == last and now.startswith("complete") else 0
            last = now
            await asyncio.sleep(0.35)

    async def key(self, key, code=0, text=""):
        await self.chrome("Input.dispatchKeyEvent", self.page, type="keyDown" if text else "rawKeyDown", key=key, code=key, windowsVirtualKeyCode=code, **({"text": text} if text else {}))
        await self.chrome("Input.dispatchKeyEvent", self.page, type="keyUp", key=key, code=key, windowsVirtualKeyCode=code)

    async def press(self, x, y):
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            await self.chrome("Input.dispatchMouseEvent", self.page, type=kind, x=x, y=y, **({} if kind == "mouseMoved" else dict(button="left", clickCount=1)))

    async def go(self, url):
        said = await self.chrome("Page.navigate", self.page, patience=35, url=url)
        if said.get("errorText") and said["errorText"] != "net::ERR_ABORTED":
            raise Fault("This page could not be opened. It must be a public https site that is up." if "TUNNEL" in said["errorText"] or "NAME" in said["errorText"] else f"This page could not be opened ({said['errorText'][5:60]}).")
        await self.settle()

    async def back(self):
        past = await self.chrome("Page.getNavigationHistory", self.page)
        if past["currentIndex"] > 1 or past["currentIndex"] == 1 and past["entries"][0]["url"] != "about:blank":
            await self.chrome("Page.navigateToHistoryEntry", self.page, entryId=past["entries"][past["currentIndex"] - 1]["id"])
            return await self.settle()
        if len(self.tabs) < 2:
            raise Fault("There is no page before this one.")
        target, _ = self.tabs.pop()
        await self.chrome("Target.closeTarget", targetId=target)

    async def shot(self, quality=60):
        return (await self.chrome("Page.captureScreenshot", self.page, format="jpeg", quality=quality))["data"]

    async def view(self, part=1):
        part = part if type(part) is int and 1 <= part <= 200 else 1
        p = await self.run(LOOK, part, fresh=True)
        if not isinstance(p, dict):
            raise Fault("This page cannot be read.")
        if p["url"].startswith("chrome-error:"):
            raise Fault("That page could not be opened. It must be a public https site that is up. Go back, or open another one.")
        lines = [f"PAGE: {p['title']}", f"ADDRESS: {p['url'][:500]}"]
        if self.news:
            lines, self.news = lines + ["NEWS: " + "; ".join(self.news[-3:])], []
        if p["size"] < 2500 and HUMAN.search(p["title"] + "\n" + p["text"]):
            lines.append("HUMAN CHECK: this site wants proof that a person is there. Do not try to solve or avoid it. Ask the owner to open your browser on your Tools page and do it there, or use another source.")
        lines += ["", "ELEMENTS:"] + [f"[{i}] {kind} {label or '(no name)'}" + (f" ({more})" if more else "") for i, kind, label, more in p["els"]]
        last = max(1, -(-p["size"] // PART), -(-p["count"] // SHOWN))
        return "\n".join(lines + ["", "TEXT:", p["text"]] + ([f"(Part {part} of {last}. Use read with part for the others.)"] if last > 1 else []))


class Browser:
    def __init__(self, folder, keys, library, engines, chrome=None, door=None):
        self.folder, self.keys, self.library, self.engines = folder / "browser", keys, library, engines
        self.chrome, self.door, self.windows, self.locks, self.grants, self.task = chrome or Chrome(), door or Door(), {}, {}, {}, None
        self.chrome.heard = self.heard

    # Set up

    def about(self):
        host, job = self.engines.report(), self.engines.state()
        return dict(installed=host.get("browser") is True, online=job["online"], pending=job["pending"] and job.get("browser") is not None, message=job["message"] if job.get("browser") is not None else "",
                    failed=job["failed"] and job.get("browser") is not None)

    def wake(self):
        async def loop():
            with contextlib.suppress(OSError):
                await self.door.start()
            while True:
                await asyncio.sleep(30)
                for slot, w in list(self.windows.items()):
                    if time.monotonic() - w.used > IDLE and not self.lock(slot).locked():
                        with contextlib.suppress(Exception):
                            await self.close(slot)

        self.task = asyncio.create_task(loop())

    def lock(self, slot):
        return self.locks.setdefault(slot, asyncio.Lock())

    def heard(self, method, params, session):
        """What the browser reports by itself."""
        if method == "Target.targetCreated":
            t = params["targetInfo"]
            w = next((w for w in self.windows.values() if w.context == t.get("browserContextId")), None)
            if w and t["type"] == "page" and t.get("openerId") in {x for x, _ in w.tabs}:
                asyncio.ensure_future(self.popup(w, t["targetId"]))
        elif method in ("Target.targetDestroyed", "Target.targetCrashed"):
            for w in self.windows.values():
                if len(w.tabs) > 1 or method == "Target.targetCrashed":
                    w.tabs = [t for t in w.tabs if t[0] != params["targetId"]]
        elif method == "Page.javascriptDialogOpening":
            w = next((w for w in self.windows.values() if session in {s for _, s in w.tabs}), None)
            if w:
                w.news.append(f"the page asked: {params.get('message', '')[:200]!r}, and it was answered with " + ("OK" if params.get("type") in ("alert", "beforeunload") else "Cancel"))
            asyncio.ensure_future(self.quietly(self.chrome("Page.handleJavaScriptDialog", session, accept=params.get("type") in ("alert", "beforeunload"))))

    async def popup(self, w, target):
        with contextlib.suppress(Exception):
            await w.adopt(target)
            w.news.append("a new window opened, and this is it. Use back to close it")

    @staticmethod
    async def quietly(work):
        with contextlib.suppress(Exception):
            await work

    # Each agent's own window

    def jar(self, slot):
        return self.folder / f"{slot}.json"

    async def window(self, slot):
        if await self.chrome.up():
            self.windows.clear()  # the browser was restarted
        w = self.windows.get(slot)
        if not w or not w.tabs:
            context = (await self.chrome("Target.createBrowserContext", disposeOnDetach=True))["browserContextId"]
            w = self.windows[slot] = Window(self.chrome, context)
            await self.chrome("Browser.setDownloadBehavior", behavior="deny", browserContextId=context)
            if self.jar(slot).exists():
                with contextlib.suppress(ValueError, Fault):
                    await self.chrome("Storage.setCookies", browserContextId=context, cookies=json.loads(self.jar(slot).read_text(encoding="utf8")))
            await w.adopt((await self.chrome("Target.createTarget", url="about:blank", browserContextId=context))["targetId"])
        w.used = time.monotonic()
        return w

    async def keep(self, slot):
        """Sign-ins last between days, like in any browser."""
        w = self.windows[slot]
        found = (await self.chrome("Storage.getCookies", browserContextId=w.context))["cookies"]
        fields = ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite", "priority", "sourceScheme", "sourcePort", "partitionKey")
        lasting = [{k: c[k] for k in fields if k in c} for c in found if not c.get("session")]
        self.folder.mkdir(mode=0o700, exist_ok=True)
        temp = self.jar(slot).with_suffix(".tmp")
        temp.write_text(json.dumps(lasting), encoding="utf8")
        temp.chmod(0o600)
        temp.replace(self.jar(slot))
        w.saved = time.monotonic()

    async def close(self, slot, keep=True):
        w = self.windows.get(slot)
        if w:
            if keep:
                await self.quietly(self.keep(slot))
            self.windows.pop(slot, None)
            await self.quietly(self.chrome("Target.disposeBrowserContext", browserContextId=w.context))

    def clear(self, slot):
        """The agent is deleted. Its sign-ins go too."""
        self.jar(slot).unlink(missing_ok=True)
        self.grants.pop(slot, None)
        if slot in self.windows:
            self.task_ = asyncio.ensure_future(self.close(slot, keep=False))

    async def steady(self, slot, work):
        """One step at a time for each agent. A browser that was restarted gets one more try, for steps that only look."""
        async with self.lock(slot):
            for attempt in (1, 2):
                try:
                    async with asyncio.timeout(65):
                        w = await self.window(slot)
                        result = await work(w)
                        if time.monotonic() - w.saved > 20:
                            await self.quietly(self.keep(slot))
                        return result
                except TimeoutError:
                    raise Fault("The page took too long. Try another one.") from None
                except (Gone, KeyError):
                    self.windows.pop(slot, None)
                    if attempt == 2:
                        raise Fault("The browser was restarted. Open the page again.") from None
                    work = self.lost

    @staticmethod
    async def lost(w):
        raise Fault("The browser was restarted. Open the page again.")

    # What agents do

    async def use(self, slot, item, tool, args, first=False):
        """One step. Returns the answer, or {hold, why} when the owner has to approve it."""
        allowed = item.get("scopes", {}).get(slot, item["allow"])
        if item["kind"] != KIND or slot not in item["agents"] or tool not in allowed or tool not in item["allow"] or tool not in TOOLS:
            raise Fault("The owner has not allowed this.")
        approved = args.get("approved") is True
        args = {k: v for k, v in args.items() if k in TOOLS[tool][3] or k in ("page", "what")}
        w = self.windows.get(slot)
        if w and w.owner > time.monotonic():
            raise Fault("The owner is using your browser right now. Wait for them to finish.")
        if tool == "open":
            import internet

            url = str(args.get("url") or "").strip()
            url = "https://" + re.sub(r"^http://", "", url) if not url.startswith("https://") else url
            try:
                internet._target(url)
            except ValueError as exc:
                raise Fault(str(exc)) from None
            return dict(text=await self.steady(slot, lambda w: self.then(w, w.go(url))))
        if not w or not w.tabs:
            raise Fault("No page is open. Use open first.")
        if tool in ("click", "type"):
            return await self.steady(slot, lambda w: self.act(w, slot, item, tool, args, first, approved))
        if tool == "picture":
            return dict(text="A picture of the page.", data=await self.steady(slot, lambda w: w.shot(75)))
        if tool == "scroll":
            async def scroll(w):
                await self.chrome("Input.dispatchMouseEvent", w.page, type="mouseWheel", x=WIDTH / 2, y=HEIGHT / 2, deltaX=0, deltaY=-700 if args.get("direction") == "up" else 1400)
                await w.settle(4)

            return dict(text=await self.steady(slot, lambda w: self.then(w, scroll(w))))
        if tool == "back":
            return dict(text=await self.steady(slot, lambda w: self.then(w, w.back())))
        return dict(text=await self.steady(slot, lambda w: w.view(args.get("part") or 1)))

    @staticmethod
    async def then(w, work):
        await work
        return await w.view()

    async def act(self, w, slot, item, tool, args, first, approved):
        number = args.get("number")
        if type(number) is not int or number < 0 or tool == "type" and not isinstance(args.get("text"), str):
            raise Fault("Give the number of an element from the last answer.")
        e = await w.run(FIND, number)
        if not e:
            raise Fault("There is no such element now. Read the page again.")
        if e["secret"]:
            raise Fault("Only the owner enters passwords and payment details, and chooses files. Ask them to open your browser on your Tools page and do it there.")
        url = (await self.chrome("Runtime.evaluate", w.page, expression="location.href", returnByValue=True))["result"]["value"]
        site = urlsplit(url).hostname or "this page"
        ends = e["label"] if tool == "click" else e["go"] if args.get("submit") else ""
        what = (f"Click the {e['kind']} “{e['label'] or 'without a name'}”" if tool == "click" else f"Write into “{e['label'] or 'a field'}”" + (" and send the form" if args.get("submit") else ""))
        if approved:
            if args.get("page") != url or args.get("what") != what:
                raise Fault("The page changed since the owner was asked. Read it again, and ask again if it is still needed.")
            if item["agents"][slot] == "ask" and not FINAL.search(ends):
                self.grants.setdefault(slot, {})[site] = time.time() + GRANT
        else:
            final = not (tool == "click" and e["plain"]) and bool(FINAL.search(ends)) or tool == "click" and e["locked"] and e["kind"] == "button"
            asks = item["agents"][slot] == "ask" and not (tool == "click" and e["plain"]) and self.grants.get(slot, {}).get(site, 0) < time.time()
            if first or final or asks:
                why = f"this may be a final step on {site}, such as sending, buying or deleting. Approving allows this one step" if final else f"approving also lets it click and type on {site} for the next hour" if asks and not first else ""
                return dict(hold=dict({k: args[k] for k in TOOLS[tool][3] if k in args}, page=url, what=what), why=why)
        if tool == "click":
            await w.press(e["x"], e["y"])
        else:
            said = await w.run(FILL, [number, args["text"][:20000]])
            if said == "no such choice" or said == "not a field":
                raise Fault("This list has no such choice." if said == "no such choice" else "This is not a field. Use click.")
            if said == "ready":
                if args["text"]:
                    await self.chrome("Input.insertText", w.page, text=args["text"][:20000])
                else:
                    await w.key("Backspace", 8)
            if args.get("submit"):
                await w.key("Enter", 13, "\r")
        await w.settle()
        return dict(text=await w.view())

    # What the owner does in the live view

    async def owner(self, slot, body):
        command = body.get("command")

        async def work(w):
            if command != "look":
                w.owner = time.monotonic() + MINE
            if command == "click":
                x, y = body.get("x"), body.get("y")
                if not all(type(v) in (int, float) and 0 <= v <= 1 for v in (x, y)):
                    raise Fault("Click inside the picture.")
                await w.press(x * WIDTH, y * HEIGHT)
            elif command == "text":
                await self.chrome("Input.insertText", w.page, text=str(body.get("text") or "")[:5000])
            elif command == "key":
                known = dict(Enter=(13, "\r"), Tab=(9, ""), Backspace=(8, ""), Escape=(27, ""), ArrowUp=(38, ""), ArrowDown=(40, ""), ArrowLeft=(37, ""), ArrowRight=(39, ""), Delete=(46, ""))
                if body.get("key") not in known:
                    raise Fault("This key is not passed on.")
                await w.key(body["key"], *known[body["key"]])
            elif command == "scroll":
                await self.chrome("Input.dispatchMouseEvent", w.page, type="mouseWheel", x=WIDTH / 2, y=HEIGHT / 2, deltaX=0, deltaY=-500 if body.get("up") else 500)
            elif command == "open":
                import internet

                url = str(body.get("url") or "").strip()
                url = url if "://" in url else "https://" + url
                try:
                    internet._target(url)
                except ValueError as exc:
                    raise Fault(str(exc)) from None
                await w.go(url)
            elif command == "back":
                await w.back()
            elif command == "release":
                w.owner = 0
                await self.keep(slot)
            elif command != "look":
                raise Fault("Unknown action")
            if command in ("click", "text", "key", "scroll"):
                await asyncio.sleep(0.25)
            title = (await self.chrome("Runtime.evaluate", w.page, expression="[location.href, document.title]", returnByValue=True))["result"]["value"]
            return dict(url=title[0][:2000], title=title[1][:200], picture=await w.shot(), mine=w.owner > time.monotonic())

        return await self.steady(slot, work)


def install(app, folder, keys, library, engines):
    from fastapi import HTTPException

    browser = Browser(folder, keys, library, engines)

    @app.get("/api/browser")
    async def read():
        return browser.about()

    @app.post("/api/browser")
    async def change(body: dict):
        command, slot = body.get("command"), body.get("slot")
        if command in ("install", "remove"):
            engines.ask(browser=command == "install")
            return browser.about()
        if slot not in keys or not any(i["kind"] == KIND and slot in i["agents"] for i in library.items):
            raise HTTPException(404, "This agent has no browser")
        if command == "forget":
            await browser.close(slot, keep=False)
            browser.clear(slot)
            return True
        try:
            return await browser.owner(slot, body)
        except Fault as fault:
            raise HTTPException(400, str(fault)) from None

    return browser
