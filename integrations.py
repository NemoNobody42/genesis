"""Only the signed-in owner configures destinations and capabilities."""

import asyncio, json, re
from urllib.parse import urlsplit
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

import channels


def validate(c):
    if not isinstance(c.get("allow"), list) or any(
        not isinstance(x, str) or not x for x in c["allow"]
    ):
        raise ValueError("Invalid allowlist")
    if c.get("kind") in channels.CHANNELS:
        return channels.validate(c)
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


def hints(a):
    return dict(reads=getattr(a, "readOnlyHint", None), destroys=getattr(a, "destructiveHint", None))


async def offered(c):
    """Every tool an MCP server has, as (name, description, what it says about itself)."""
    headers = {"Authorization": "Bearer " + c["token"]} if c.get("token") else {}
    async with (
        asyncio.timeout(25),
        httpx.AsyncClient(headers=headers, follow_redirects=False, trust_env=False, timeout=18) as client,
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
        return await _call(c, name, args)
    except PermissionError:
        raise
    except Exception:
        raise RuntimeError("Connector request failed") from None


async def _call(c, name, args):
    kind, allow = c["kind"], c["allow"]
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
        return [
            tool(
                "home",
                "Read a state or control an approved light or switch",
                {
                    "entity": dict(type="string", enum=allow),
                    "action": dict(
                        type="string",
                        enum=["state", "turn_on", "turn_off"]
                        if c.get("write")
                        else ["state"],
                    ),
                },
            )
        ]
    if kind in channels.CHANNELS:
        if name != "send_message":
            raise PermissionError
        async with asyncio.timeout(25), httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=18) as client:
            return await channels.send(client, c, args)
    headers = {"Authorization": "Bearer " + c["token"]} if c.get("token") else {}
    async with (
        asyncio.timeout(25),
        httpx.AsyncClient(
            headers=headers, follow_redirects=False, trust_env=False, timeout=18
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
                        return [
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
                    if name not in allow:
                        raise PermissionError
                    result = (await session.call_tool(name, args)).model_dump_json()
                    return (
                        result
                        if len(result) <= 8000
                        else json.dumps({"truncated": True, "preview": result[:3500]})
                    )
        if kind == "ha" and name == "home" and args["entity"] in allow:
            e, action = args["entity"], args["action"]
            domain = e.split(".")[0]
            url = url.rstrip("/") + "/api/"
            if action == "state":
                resp = await client.get(url + "states/" + e)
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
        return resp.text[:8000]
