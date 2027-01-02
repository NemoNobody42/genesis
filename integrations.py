"""Only the signed-in owner configures destinations and capabilities."""

import asyncio, base64, contextvars, copy, json, re, time
from urllib.parse import urlsplit
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

import channels
import browser
import cloud
import mcp_login
import sorting

TLS = httpx.create_ssl_context()  # loading certificates for every call would cost more than the call
LISTED = 300  # seconds an MCP server's tool list is remembered. Asking takes three requests, before every reply.
MOST = 12000  # characters of one answer
_listed = {}
brought = contextvars.ContextVar("brought", default=None)  # a list that takes the files an answer came with, as (name, bytes)


class Problem(RuntimeError):
    """A failure in words that hold no address, key or server text."""


def problem(error):
    if isinstance(error, cloud.Fault):
        return Problem(str(error))
    while isinstance(error, BaseExceptionGroup):  # the MCP client wraps what went wrong
        error = error.exceptions[0]
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        return Problem("The service refused the saved key." if code in (401, 403) else "The service has nothing at that address."
                       if code == 404 else "The service is busy. Try later." if code == 429 else f"The service answered with error {code}.")
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return Problem("The service did not answer in time.")
    if isinstance(error, httpx.TransportError):
        return Problem("The service could not be reached.")
    if isinstance(error, (KeyError, TypeError, ValueError)):
        return Problem("The service did not understand the arguments, or its answer was not readable.")
    return Problem("The service did not complete the request.")


def fingerprint(c):
    return json.dumps([c["kind"], c["url"], c.get("token"), sorted(c["allow"])])


def reads(c, name, args):
    """True only for something that cannot change anything. Unsure counts as a change."""
    if c["kind"] == "ha":
        return isinstance(args, dict) and args.get("action") in ("state", "picture")
    if c["kind"] in cloud.KINDS:
        return cloud.reads(name)
    if c["kind"] == browser.KIND:
        return browser.reads(name)
    if c["kind"] == "api":
        return c.get("method", "GET") == "GET"
    if c["kind"] == "mcp":
        _, _, hinted = _listed.get(fingerprint(c), (0, [], {}))
        return sorting.tools([(name, name, hinted.get(name, {}))])[0]["group"] == sorting.READ
    return False


ENDINGS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif", "audio/mpeg": "mp3", "audio/wav": "wav", "audio/ogg": "ogg", "application/pdf": "pdf"}


def carried(part):
    """Set a file aside that came with an answer. False when nobody takes it."""
    files, inner = brought.get(), getattr(part, "resource", None) or part
    data, kind = getattr(inner, "data", None) or getattr(inner, "blob", None), getattr(inner, "mimeType", None) or ""
    name = str(getattr(inner, "uri", "") or "").split("?")[0].rsplit("/", 1)[-1]
    if files is None or not isinstance(data, str) or len(files) >= 6 or len(data) > 70_000_000:
        return False
    if "." not in name:
        if kind not in ENDINGS:
            return False
        name = f"{name or kind.split('/')[0]}.{ENDINGS[kind]}"
    try:
        files.append((name, base64.b64decode(data, validate=True)))
    except ValueError:
        return False
    return True


def readable(result):
    """What an MCP tool said, without the wrapping that only programs need."""
    parts = [p.text if getattr(p, "text", None) is not None else f"[{p.type}, {'saved' if carried(p) else 'not shown'}]" for p in result.content]
    text = "\n".join(parts).strip()
    if not text and result.structuredContent:
        text = json.dumps(result.structuredContent, ensure_ascii=False)
    return ("The tool reported an error: " if result.isError else "") + shorten(text or "Done. It returned nothing.")


def shorten(text):
    if len(text) <= MOST:
        return text
    head = MOST * 3 // 4
    return f"{text[:head]}\n[… {len(text) - MOST} characters left out. Ask for less, or for one part …]\n{text[head - MOST:]}"


def validate(c):
    if not isinstance(c.get("allow"), list) or any(
        not isinstance(x, str) or not x for x in c["allow"]
    ):
        raise ValueError("Invalid allowlist")
    if c.get("kind") in channels.CHANNELS:
        return channels.validate(c)
    if c.get("kind") in cloud.KINDS:
        return cloud.validate(c)
    if c.get("kind") == browser.KIND:
        return browser.validate(c)
    if c.get("token") and not re.fullmatch("[!-~]+", c["token"]):
        raise ValueError("Invalid credential")
    u = urlsplit(c["url"])
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or u.fragment
    ):
        raise ValueError("Invalid service URL")
    if c["kind"] not in ("ha", "api", "mcp") or c.get("method", "GET") not in (
        "GET",
        "POST",
    ):
        raise ValueError("Invalid connector")
    if c["kind"] == "ha" and (
        u.query or any(not re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", x) for x in c["allow"])
    ):
        raise ValueError("Invalid Home Assistant entity")


def tool(name, desc, props, required=None):
    return dict(
        type="function",
        function=dict(
            name=name,
            description=desc,
            parameters=dict(
                type="object",
                properties=props,
                required=list(props) if required is None else required,
            ),
        ),
    )


async def opener(c, refused=""):
    """What proves that Resonance may use this service. A sign-in is fetched fresh, a saved token goes along as it is."""
    token = await (c["lend"](refused) if c.get("lend") else mcp_login.borrow(c, refused)) if c.get("login") else c.get("token")
    return {"Authorization": "Bearer " + token} if token else {}


def refused(error):
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 401


def hints(a):
    return dict(reads=getattr(a, "readOnlyHint", None), destroys=getattr(a, "destructiveHint", None))


async def offered(c):
    """Every tool an MCP server has, as (name, description, what it says about itself)."""
    headers = await opener(c)
    async with (
        asyncio.timeout(25),
        httpx.AsyncClient(headers=headers, follow_redirects=False, trust_env=False, timeout=18, verify=TLS) as client,
        streamable_http_client(c["url"], http_client=client) as (r, w, _),
        ClientSession(r, w) as session,
    ):
        await session.initialize()
        found, cursor = [], None
        for _ in range(12):
            page = await session.list_tools(cursor=cursor)
            found.extend((t.name, t.description or t.name, hints(t.annotations)) for t in page.tools)
            cursor = page.nextCursor
            if not cursor:
                break
        return [t for t in found if re.fullmatch("[a-zA-Z0-9_-]{1,55}", t[0])]


async def call(c, name=None, args=None):
    validate(c)
    if c["kind"] == "mcp" and name is not None and name not in c["allow"]:
        raise PermissionError
    try:
        try:
            return await _call(c, name, args)
        except Exception as error:
            # A sign-in can end before its time. A refused request did nothing, so it is safe to send again.
            if not c.get("login") or not refused(error):
                raise
            old = await opener(c)
            return await _call(c, name, args, await opener(c, old["Authorization"][7:]))
    except (PermissionError, browser.Hold):
        raise
    except Exception as error:
        raise problem(error) from None


async def _call(c, name, args, headers=None):
    kind, allow = c["kind"], c["allow"]
    if kind == browser.KIND:
        return browser.specs(c) if name is None else await browser.ask(c, name, args)
    if kind in cloud.KINDS:
        return cloud.specs(c) if name is None else await cloud.ask(c, name, args)
    if name is None and kind in channels.CHANNELS:
        return [channels.spec(c)]
    if name is None and kind == "api":
        return [
            tool(
                "request",
                c["description"],
                {"body": {"type": "object"}} if c["method"] == "POST" else {},
            )
        ]
    if name is None and kind == "ha":
        seen = any(x.startswith(("camera.", "image.")) for x in allow)
        return [
            tool(
                "home",
                "Read a state or control an approved light or switch" + (". Use picture to see what a camera shows now" if seen else ""),
                {
                    "entity": dict(type="string", enum=allow),
                    "action": dict(
                        type="string",
                        enum=["state", *(["turn_on", "turn_off"] if c.get("write") else []), *(["picture"] if seen else [])],
                    ),
                },
            )
        ]
    if kind in channels.CHANNELS:
        if name != "send_message":
            raise PermissionError
        async with asyncio.timeout(25), httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=18, verify=TLS) as client:
            return await channels.send(client, c, args)
    if name is None and kind == "mcp" and _listed.get(fingerprint(c), (0,))[0] > time.monotonic():
        return copy.deepcopy(_listed[fingerprint(c)][1])
    headers = headers or await opener(c)
    async with (
        asyncio.timeout(25),
        httpx.AsyncClient(
            headers=headers, follow_redirects=False, trust_env=False, timeout=18, verify=TLS
        ) as client,
    ):
        url = c["url"]
        if kind == "mcp":
            async with streamable_http_client(url, http_client=client) as (r, w, _):
                async with ClientSession(r, w) as session:
                    await session.initialize()
                    if name is None:
                        found = []
                        cursor = None
                        for _ in range(12):
                            page = await session.list_tools(cursor=cursor)
                            found.extend(page.tools)
                            cursor = page.nextCursor
                            if not cursor:
                                break
                        specs = [
                            dict(
                                type="function",
                                function=dict(
                                    name=t.name,
                                    description=t.description or "",
                                    parameters=t.inputSchema,
                                ),
                            )
                            for t in found
                            if t.name in allow
                            and re.fullmatch("[a-zA-Z0-9_-]{1,55}", t.name)
                        ]
                        if len(_listed) > 40:
                            _listed.clear()
                        _listed[fingerprint(c)] = time.monotonic() + LISTED, specs, {t.name: hints(t.annotations) for t in found}
                        return copy.deepcopy(specs)
                    if name not in allow:
                        raise PermissionError
                    return readable(await session.call_tool(name, args))
        if kind == "ha" and name == "home" and args["entity"] in allow:
            e, action = args["entity"], args["action"]
            domain = e.split(".")[0]
            url = url.rstrip("/") + "/api/"
            if action == "state":
                resp = await client.get(url + "states/" + e)
            elif action == "picture" and domain in ("camera", "image"):
                resp = await client.get(f"{url}{domain}_proxy/{e}")
                resp.raise_for_status()
                if resp.headers.get("content-type", "").split(";")[0] not in ENDINGS or not resp.headers["content-type"].startswith("image/") or brought.get() is None:
                    return "This camera gave no picture."
                brought.get().append((e + "." + ENDINGS[resp.headers["content-type"].split(";")[0]], resp.content))
                return "This is what it shows now."
            elif (
                c.get("write")
                and domain in ("light", "switch")
                and action in ("turn_on", "turn_off")
            ):
                resp = await client.post(
                    url + "services/" + domain + "/" + action, json={"entity_id": e}
                )
            else:
                raise PermissionError
        elif kind == "api" and name == "request":
            resp = await (
                client.get(url)
                if c["method"] == "GET"
                else client.post(url, json=args["body"])
            )
        else:
            raise PermissionError
        resp.raise_for_status()
        if kind == "ha":

            def clean(item):
                attrs = item.get("attributes", {})
                return dict(
                    state=item.get("state"),
                    attributes={
                        k: attrs[k]
                        for k in (
                            "friendly_name",
                            "unit_of_measurement",
                            "brightness",
                            "device_class",
                        )
                        if k in attrs
                    },
                )

            value = resp.json()
            return json.dumps(
                [clean(x) for x in value] if isinstance(value, list) else clean(value)
            )[:8000]
        return shorten(resp.text)
