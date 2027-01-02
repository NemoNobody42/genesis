"""The owner's connections, set up once and given to agents one by one.

The library is the source of truth. Each agent's worker gets a copy of only the
connections it was given. Resonance agents use them directly. OpenClaw and Hermes
reach them through the worker's /mcp address, so permissions, approvals and
stored credentials stay in Resonance whatever an agent runs on.
"""

import asyncio
import json
import re
import secrets
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import HTTPException

import browser
import channels
import cloud
import integrations
import sorting

HIDDEN = "********"
FIELDS = ("name", "kind", "url", "token", "allow", "method", "description", "write", "login")
LIMIT = 12  # connections for one agent
MOST = 400  # items on one connection
TITLES = {"ha": "Home Assistant", "mcp": "MCP server", "api": "Web API", **{k: v[0] for k, v in channels.CHANNELS.items()}, **{k: v[0] for k, v in cloud.KINDS.items()}, browser.KIND: "Web browser"}


def reachable(url, kind=""):
    """Inside a container "localhost" is the container, not the owner's computer."""
    u = urlsplit(url.strip())
    if u.hostname in ("localhost", "127.0.0.1", "::1"):
        u = u._replace(netloc=(u.netloc.rpartition("@")[0] + "@" if "@" in u.netloc else "") + "host.docker.internal" + (f":{u.port}" if u.port else ""))
    if kind == "ha":
        # Home Assistant lives at the root. A pasted page or API address, such as
        # /api/mcp or /lovelace/0, would break every request made from it.
        u = u._replace(path="", query="", fragment="")
    return urlunsplit(u)


class Library:
    def __init__(self, path, keys, forward):
        self.path, self.keys, self.forward = path, keys, forward
        self.items = json.loads(path.read_text(encoding="utf8")) if path.exists() else []
        for i in self.items:
            i.setdefault("login", False)
            if i["kind"] == "ha":
                i["url"] = reachable(i["url"], "ha")
        self.lock = asyncio.Lock()
        self.cloud = None  # sign-ins, see cloud.py
        self.logins = None  # and mcp_login.py
        self.browser = None  # see browser.py
        self.replies = None  # and replies.py

    def save(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.items), encoding="utf8")
        temp.chmod(0o600)
        temp.replace(self.path)

    def public(self):
        return [{**i, "token": HIDDEN if i["token"] else "", **({"account": self.desk(i).about(i)} if self.desk(i) else {}), **({"browser": self.browser.about()} if i["kind"] == browser.KIND and self.browser else {}), **({"trouble": self.replies.about(i)} if self.replies and self.replies.listening(i) else {})} for i in self.items]

    def desk(self, item):
        """Who keeps the sign-in of this connection, if it has one."""
        return self.cloud if item["kind"] in cloud.KINDS else self.logins if item["login"] else None

    def find(self, key):
        found = next((i for i in self.items if i["id"] == key), None)
        if not found:
            raise HTTPException(404, "This connection no longer exists")
        return found

    def given(self, slot):
        return [
            {**{f: i[f] for f in FIELDS}, "ref": i["id"], "policy": i["agents"][slot],
             "allow": i.get("scopes", {}).get(slot, i["allow"])}
            for i in self.items
            if slot in i["agents"]
        ]

    async def push(self, slot):
        reply = await self.forward(slot, "connections", {"items": self.given(slot)})
        if reply.status_code != 200:
            detail = json.loads(reply.body)
            raise HTTPException(409, (isinstance(detail, dict) and detail.get("detail")) or "The agent did not accept this")

    def clear(self, slot):
        for i in self.items:
            i["agents"].pop(slot, None)
            i.get("scopes", {}).pop(slot, None)
        self.save()

    def build(self, body):
        old = self.find(body["id"]) if body.get("id") else None
        try:
            item = {
                "name": str(body.get("name") or "").strip()[:48] or TITLES[body["kind"]],
                "kind": body["kind"],
                "url": reachable(str(body.get("url") or ""), body["kind"]),
                "token": str(body.get("token") or ""),
                "allow": list(dict.fromkeys(x.strip() for x in body.get("allow") or [] if x.strip())),
                "method": body.get("method") or "GET",
                "description": str(body.get("description") or "")[:500],
                "write": body.get("write") is True,
                "login": body.get("login") is True and body["kind"] == "mcp",
                "listen": str(body.get("listen") or "") if body["kind"] == "telegram" and body.get("action") == "save" else "",
            }
            if item["kind"] in channels.CHANNELS:
                channels.tidy(item)  # settles the address before it is compared below
            if item["kind"] in cloud.KINDS:
                item.update(url=cloud.KINDS[item["kind"]][1], token="")
                if body.get("action") == "save":
                    self.cloud.check(item["kind"], body)
            if item["login"]:
                item["token"] = ""
            if item["kind"] == browser.KIND:
                item.update(url=browser.ADDRESS, token="")
            if item["token"] == HIDDEN:
                # A stored credential never follows a changed address.
                if not old or (old["url"], old["kind"]) != (item["url"], item["kind"]):
                    raise HTTPException(400, "The address changed. Enter the access token again.")
                item["token"] = old["token"]
            if len(item["allow"]) > MOST:
                raise HTTPException(400, f"Choose at most {MOST} items. An agent reads the whole list with every message.")
            integrations.validate(item)
            if item["listen"] and (item["listen"] not in item["allow"] or not channels.address(item["listen"]).isdigit()):
                raise ValueError  # one person, and never a group
            if "?" in item["url"]:
                raise ValueError
        except (KeyError, TypeError, ValueError, AttributeError):
            raise HTTPException(400, "Check the address, the token and the chosen items")
        return item, old

    async def discover(self, body):
        """What a service offers, so the owner can tick items instead of typing them."""
        if body.get("kind") in cloud.KINDS:
            return cloud.menu(body["kind"])
        if body.get("kind") == browser.KIND:
            return browser.menu()
        item, old = self.build({**body, "allow": []})
        if item["login"]:
            if not old or not old["login"] or old["url"] != item["url"]:
                raise HTTPException(400, "Save this connection and sign in first. Its tools show after that.")

            async def lend(refused=""):
                return (await self.logins.token(old, refused))["access"]

            item["lend"] = lend
        headers = {"Authorization": "Bearer " + item["token"]} if item["token"] else {}
        try:
            if item["kind"] == "ha":
                async with httpx.AsyncClient(timeout=15, trust_env=False, headers=headers) as client:
                    r = await client.get(item["url"].rstrip("/") + "/api/states")
                    r.raise_for_status()
                    states = [e for e in r.json() if re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", e["entity_id"])][:2000]
                    return sorting.home(states, await self.apps(client, item["url"]))
            if item["kind"] == "telegram":
                if old and self.replies and self.replies.listening(old) and old["token"] == item["token"]:
                    met = self.replies.people(old)
                    return met + [dict(id=p, name=p.split(" <")[0], short=p.split(" <")[0], now="", group="People" if channels.address(p).isdigit() else "Groups and channels", detail=False, suggest=False)
                                  for p in old["allow"] if p not in {m["id"] for m in met}]
                async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
                    return await channels.people(client, item)
            if item["kind"] == "mcp":
                return sorting.tools(await integrations.offered(item))
        except httpx.HTTPStatusError as error:
            if error.response.status_code in (401, 403) or (item["kind"] == "telegram" and error.response.status_code == 404):
                raise HTTPException(400, "The service refused this token")
            if error.response.status_code == 404:
                raise HTTPException(400, "The service is there, but not at this address. Check the part after the port number.")
            if item["kind"] == "telegram" and error.response.status_code == 409:
                raise HTTPException(400, "Another program already reads this bot's messages. Make a separate bot for Resonance.")
            raise HTTPException(400, f"The service answered with error {error.response.status_code}")
        except cloud.Fault as fault:
            raise HTTPException(400, str(fault))
        except Exception as error:
            if item["kind"] == "mcp" and integrations.refused(error):
                raise HTTPException(400, "The sign-in was refused. Sign in again." if item["login"] else "The server refused this token." if item["token"]
                    else "This server wants to know who you are. Tick Sign in with my account below, then save.")
            raise HTTPException(400, "Could not reach this service. Check the address and token.")
        raise HTTPException(400, "This kind has nothing to list")

    @staticmethod
    async def apps(client, url):
        """Which app each Home Assistant item comes from. Older servers and limited accounts cannot say."""
        ask = (
            "{% for s in states %}{% set e = config_entry_id(s.entity_id) %}{% if e %}"
            "{{ s.entity_id }}|{{ config_entry_attr(e, 'domain') }}\n{% endif %}{% endfor %}"
        )
        try:
            r = await client.post(url + "/api/template", json={"template": ask})
            r.raise_for_status()
            return dict(line.strip().split("|", 1) for line in r.text.splitlines() if "|" in line)
        except (httpx.HTTPError, ValueError):
            return {}

    async def adopt(self):
        """Bring in connections that were typed into an agent before the library existed."""

        async def look(slot):
            reply = await self.forward(slot, "connections", {})
            return slot, reply.status_code, json.loads(reply.body)

        for slot, status, found in await asyncio.gather(*(look(s) for s in self.keys)):
            if status != 200:
                continue
            loose = [c for c in found if not c.get("ref")]
            for c in loose:
                same = next(
                    (i for i in self.items if all(i[f] == (c.get(f) or False if f == "login" else c.get(f)) for f in FIELDS if f != "name")), None
                )
                if not same:
                    same = {f: c.get(f) for f in FIELDS}
                    same["login"] = bool(same["login"])
                    same.update(id=secrets.token_hex(8), agents={})
                    same["name"] = c.get("name") or f"{TITLES[c['kind']]} {urlsplit(c['url']).hostname}"[:48]
                    self.items.append(same)
                same["agents"][slot] = c.get("policy", "ask")
            if loose:
                for i in self.items:
                    if i["agents"].get(slot) == "deny":
                        del i["agents"][slot]
                self.save()
            if loose or {c.get("ref"): (c.get("policy"), c.get("allow"), c.get("url")) for c in found} != {c["ref"]: (c["policy"], c["allow"], c["url"]) for c in self.given(slot)}:
                try:
                    await self.push(slot)
                except HTTPException:
                    pass  # shown as it should be, and tried again on the next visit

    async def act(self, body):
        action = body.get("action")
        if action == "discover":
            return await self.discover(body)
        if action == "save":
            item, old = self.build(body)
            if item["kind"] not in channels.SINGLE and not item["allow"] and not item["login"]:
                raise HTTPException(400, "Choose at least one item agents may use")
            if old:
                before = dict(old)
                if old["agents"] and old["kind"] != item["kind"]:
                    raise HTTPException(409, "Remove agent access before changing the connection type")
                old.update(item)
                # Editing the shared inventory must never broaden a restricted grant.
                old["agents"] = dict(before["agents"])
                old["scopes"] = {}
                for slot, scope in before.get("scopes", {}).items():
                    keep = [x for x in scope if x in item["allow"]]
                    if keep:
                        old["scopes"][slot] = keep
                    else:
                        old["agents"].pop(slot, None)
                for slot in before["agents"]:
                    try:
                        await self.push(slot)
                    except HTTPException:
                        old.clear()
                        old.update(before)
                        for s in before["agents"]:
                            try:
                                await self.push(s)
                            except HTTPException:
                                pass
                        raise
            else:
                self.items.append(dict(item, id=secrets.token_hex(8), agents={}))
            if desk := self.desk(item):
                desk.settle(old or self.items[-1], body)
            elif old and old["id"] in self.logins.saved:
                await self.logins.forget(old["id"])
        elif action == "test":
            item = self.find(body.get("id"))
            if item["kind"] not in channels.CHANNELS:
                raise HTTPException(400, "Only messaging can be tested this way")
            args = dict(text="Test from Resonance. This channel works.", subject="Test from Resonance")
            if item["kind"] in channels.PEOPLE:
                args["to"] = body.get("to")
            try:
                result = await integrations.call(item, "send_message", args)
            except RuntimeError:
                raise HTTPException(400, "The test did not go through. Check the key, the address and that the recipient allows it.")
            if result != "Sent":
                raise HTTPException(400, result)
            return self.public()
        elif action == "delete":
            item = self.find(body.get("id"))
            slots, item["agents"] = item["agents"], {}
            for slot in slots:
                try:
                    await self.push(slot)
                except HTTPException:
                    item["agents"] = slots
                    raise HTTPException(409, "An agent did not respond, so nothing was removed")
            self.items.remove(item)
            if desk := self.desk(item):
                await desk.forget(item["id"])
        elif action == "assign":
            item, slot, policy = self.find(body.get("id")), body.get("slot"), body.get("policy")
            if slot not in self.keys or policy not in (None, "ask", "allow"):
                raise HTTPException(400, "Choose an agent and a permission")
            if policy and slot not in item["agents"] and len(self.given(slot)) >= LIMIT:
                raise HTTPException(409, f"An agent can have {LIMIT} connections")
            if policy and item["kind"] not in channels.SINGLE and slot not in item["agents"] and "scope" not in body:
                raise HTTPException(400, "Select which tools or devices this agent may use")
            scopes = item.setdefault("scopes", {})
            prior = scopes.get(slot)
            scope = body.get("scope", prior) if policy else None
            if policy and ("scope" in body or prior is not None):
                if (item["kind"] in channels.SINGLE or not isinstance(scope, list) or not scope
                        or any(not isinstance(x, str) or x not in item["allow"] for x in scope)):
                    raise HTTPException(400, "Choose tools or devices from this connection")
                scopes[slot] = list(dict.fromkeys(scope))
            else:
                scopes.pop(slot, None)
            before = item["agents"].get(slot)
            item["agents"].pop(slot, None)
            if policy:
                item["agents"][slot] = policy
            try:
                await self.push(slot)
            except HTTPException:
                item["agents"].pop(slot, None)
                scopes.pop(slot, None)
                if prior:
                    scopes[slot] = prior
                if before:
                    item["agents"][slot] = before
                raise
        else:
            raise HTTPException(400, "Unknown action")
        self.save()
        return self.public()


def install(app, path, keys, forward):
    library = Library(path, keys, forward)

    @app.get("/api/connections")
    async def read():
        async with library.lock:
            await library.adopt()
            return library.public()

    @app.post("/api/connections")
    async def change(body: dict):
        if body.get("action") in ("discover", "test"):
            return await library.act(body)
        async with library.lock:
            return await library.act(body)

    return library
