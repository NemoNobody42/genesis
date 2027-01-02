"""Guided setup: a draft of one new agent, confirmed page by page by the owner.

The overseer may write a draft, and nothing else. It cannot confirm a page,
choose "allowed without asking" or create anything. Creating runs in small steps
that are recorded, because installing an engine or adding a slot can restart
the console halfway.
"""

import asyncio
import json
import re
import secrets
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

import native_tools
from channels import SINGLE
from engines import CATALOG, MAX_SLOTS
from protocols import CLOCK

PAGES = ("role", "personality", "engine", "internet", "tools", "connections", "contacts", "schedule")
STEPS = {
    "slot": "Finding room for the agent",
    "save": "Creating the agent",
    "approve": "Saving its instructions",
    "internet": "Setting internet access",
    "connections": "Giving it connections",
    "contacts": "Setting who it can message",
    "engine": "Installing and starting its engine",
    "notes": "Copying its memory and skills",
    "tools": "Switching on its tools",
    "start": "Starting the agent",
}
MODELS = ("genesis", "openclaw", "hermes")  # engines that use the owner's model servers
# What the overseer is there for on the setup page, whatever the chat was about before.
STEER = (
    " On this page your one job is to get them to a finished agent. Take what they say as being about that agent, even when it is short or vague,"
    " unless it is clearly about something else. Then help briefly and come back to the setup. Keep leading: every reply ends with the next step,"
    " which is one question or the page to check next."
)
MODES = (None, "ask", "allow")
DRAFTS = 12


def blank():
    return dict(
        name="", title="", instructions="", persona="", voice="", engine="genesis", endpoint="", fetch=False, search=False,
        tools=native_tools.usual("genesis"), connections=[], contacts=[], interval=0, at="", task="",
        timezone="UTC",
    )


def words(value, limit, required=False):
    if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
        raise ValueError
    return value.strip()


def renamed(text, old, new):
    """The agent's new name, wherever a text that introduces it by the old one uses that."""
    if not old or not new or old == new:
        return text
    word = r"(?<!\w)" + re.escape(old) + r"(?!\w)"
    if not re.search(r"(?i:\b(?:you are|you're|called|named|name is|name:)\s+[\"'*“]*)" + word
                     + "|" + word + r"[\"'*”]*(?:['’]s\b| (?:is (?:a|an|the|your|my)|never|must|will|should)\b)", text):
        return text  # the name may be an ordinary word here
    return re.sub(word, lambda _: new, text)


class Guided:
    def __init__(self, path, keys, call, engines, access, connections, comms, team, router):
        self.path, self.keys, self.call = path, keys, call
        self.engines, self.access, self.connections = engines, access, connections
        self.comms, self.team, self.router = comms, team, router
        self.items = json.loads(path.read_text(encoding="utf8")) if path.exists() else []
        for item in self.items:  # drafts from before an update
            item["plan"] = {**blank(), **item["plan"]}
        self.voices = None
        self.jobs = {}
        self.focus = None  # the draft the owner last talked about
        self.looking = (None, None, 0)  # that draft, the page they were on, and until when that counts
        self.pause = 2

    # Storage

    def save(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.items), encoding="utf8")
        temp.chmod(0o600)
        temp.replace(self.path)

    def can_delete(self, slot):
        if any(i["slot"] == slot and i["state"] == "creating" for i in self.items):
            raise HTTPException(409, "This agent is still being created. Wait for it to finish.")

    def clear(self, slot):
        """The agent was deleted, so its setup is too, and no draft may still point at it."""
        self.items = [i for i in self.items if i["slot"] != slot]
        for item in self.items:
            item["plan"]["contacts"] = [c for c in item["plan"]["contacts"] if c["slot"] != slot]
        self.save()

    def find(self, key):
        item = next((i for i in self.items if i["id"] == key), None)
        if not item:
            raise HTTPException(404, "This setup no longer exists")
        return item

    def add(self, plan, source=None, notes=None):
        if len(self.items) >= DRAFTS:
            done = next((i for i in self.items if i["state"] == "done"), None)
            if not done:
                raise HTTPException(409, "Finish or discard another setup first")
            self.items.remove(done)
        item = dict(
            id=secrets.token_hex(8), state="draft", source=source, plan=plan, notes=notes or {},
            confirmed=[], done=[], slot=None, error="", key="", t=int(time.time()),
        )
        self.items.append(item)
        self.save()
        return item

    def public(self, item):
        return {
            **{k: v for k, v in item.items() if k != "key"},
            "has_key": bool(item["key"]),
            "shared_key": bool(self.access.shared()),
            "steps": [dict(id=s, title=STEPS[s], done=s in item["done"]) for s in self.steps(item)],
        }

    async def view(self):
        lead = self.team.overseer
        await self.router.survey()  # so the overseer already knows the models when it is asked
        status = await self.call(lead, "status", {}, quiet=True) if lead is not None else None
        return dict(
            drafts=[self.public(i) for i in self.items],
            pages=PAGES,
            found=self.engines.found(),
            tools={e: native_tools.catalog(e, native_tools.switchable(e)) for e in ("genesis", *CATALOG)},
            lead=status and status.get("name") and dict(
                slot=lead, name=status["name"], ready=bool(status.get("active")) and not status.get("onboarding"),
            ) or None,
        )

    # The owner's pages

    def offered(self, engine):
        return isinstance(engine, str) and (engine in ("genesis", *CATALOG) or bool(self.machines.offer(engine)))

    def check(self, page, values, plan):
        """The page's own fields, validated. Nothing else in the request is used."""
        get = values.get
        if page == "role":
            name = words(get("name"), 48, True)
            if not name.isprintable():
                raise ValueError
            title = words(get("title") or "", 40)
            if not title.isprintable():
                raise ValueError
            return dict(name=name, title=title, instructions=words(get("instructions"), 12000, True))
        if page == "personality":
            return dict(persona=words(get("persona"), 1200), voice=words(get("voice"), 120))
        if page == "engine":
            engine, endpoint = get("engine"), get("endpoint") or ""
            if not self.offered(engine) or not isinstance(endpoint, str):
                raise ValueError
            if endpoint:
                self.router.find(endpoint)
            if plan.get("adopt") and engine != plan["adopt"]["engine"]:
                raise HTTPException(400, f"Its memory and skills only fit {CATALOG[plan['adopt']['engine']]['title']}. Start an empty setup to use another engine.")
            out = dict(engine=engine, endpoint=endpoint)
            if engine != plan["engine"]:
                out["tools"] = native_tools.usual(engine)
            return out
        if page == "internet":
            if type(get("fetch")) is not bool or type(get("search")) is not bool:
                raise ValueError
            return dict(fetch=values["fetch"], search=values["search"])
        if page == "tools":
            chosen = get("tools")
            can = native_tools.switchable(plan["engine"])
            if not isinstance(chosen, list) or any(not isinstance(t, str) or t not in can for t in chosen):
                raise ValueError
            return dict(tools=[t for t in can if t in chosen])
        if page == "connections":
            rows, seen = [], set()
            for row in get("connections") or []:
                item = self.connections.find(row["id"])
                if row["policy"] not in ("ask", "allow") or row["id"] in seen:
                    raise ValueError
                seen.add(row["id"])
                scope = []
                if item["kind"] not in SINGLE:
                    scope = [x for x in item["allow"] if x in row["scope"]]
                    if not scope or len(scope) != len(set(row["scope"])):
                        raise HTTPException(400, f"Choose what it may use on {item['name']}")
                rows.append(dict(id=row["id"], policy=row["policy"], scope=scope))
            if len(rows) > 12:
                raise ValueError
            return dict(connections=rows)
        if page == "contacts":
            rows = []
            for row in get("contacts") or []:
                if row["slot"] not in self.keys or row["to"] not in MODES or row["from"] not in MODES:
                    raise ValueError
                if row["to"] or row["from"]:
                    rows.append({k: row[k] for k in ("slot", "to", "from")})
            return dict(contacts=rows)
        interval, task = get("interval"), words(get("task"), 4000)
        if type(interval) is not int or not 0 <= interval <= 525600:
            raise ValueError
        if interval and not task:
            raise HTTPException(400, "Describe the task to repeat, or turn the schedule off")
        at = get("at") or ""
        if not re.fullmatch(CLOCK, at) or at and interval != 1440:
            raise ValueError
        zone = words(get("timezone"), 64, True)
        ZoneInfo(zone)
        return dict(interval=interval, at=at, task=task, timezone=zone)

    def confirm(self, item, page, values):
        if item["state"] != "draft":
            raise HTTPException(409, "This agent is already being created")
        if page not in PAGES or not isinstance(values, dict):
            raise HTTPException(400, "Unknown page")
        # Pages are confirmed in order. Earlier ones can always be opened again.
        if any(p not in item["confirmed"] for p in PAGES[: PAGES.index(page)]):
            raise HTTPException(409, "Confirm the earlier pages first")
        plan = item["plan"]
        try:
            new = self.check(page, values, plan)
        except (KeyError, TypeError, ValueError, AttributeError, ZoneInfoNotFoundError):
            raise HTTPException(400, "Check this page")
        if page == "internet":
            key = values.get("key", item["key"])
            if not isinstance(key, str) or len(key) > 512 or any(not 33 <= ord(c) <= 126 for c in key):
                raise HTTPException(400, "Check the Brave Search key")
            if new["search"] and not key and not self.access.shared():
                raise HTTPException(400, "Add a Brave Search key, or turn web search off")
            item["key"] = key if new["search"] else ""
        if page == "role" and new["instructions"] == plan["instructions"]:
            new["instructions"] = renamed(new["instructions"], plan["name"], new["name"])[:12000]
        if "tools" in new and page == "engine" and "tools" in item["confirmed"]:
            item["confirmed"].remove("tools")
        plan.update(new)
        if page not in item["confirmed"]:
            item["confirmed"].append(page)
        self.save()

    async def act(self, body):
        action = body.get("action")
        if action == "start":
            engine = body.get("engine", "genesis")
            if not self.offered(engine):
                raise HTTPException(400, "Choose an engine from the list")
            plan = {**blank(), **self.prefill(body.get("template")), "engine": engine, "tools": native_tools.usual(engine)}
            if engine.startswith("at:") and not body.get("template"):  # it is somebody already
                plan["name"] = self.machines.offer(engine)["title"][:48]
                plan["instructions"] = f"You are {plan['name']}. Keep your own character, tools and memory."
            return self.public(self.add(plan))
        if action == "look":
            self.engines.ask(find=True)
            return {}
        if action == "adopt":
            return self.public(self.adopt(body.get("found")))
        if action == "ask":
            return await self.ask(body)
        item = self.find(body.get("id"))
        if action == "confirm":
            self.confirm(item, body.get("page"), body.get("values"))
        elif action == "create":
            if item["state"] not in ("draft", "failed"):
                raise HTTPException(409, "This agent is already being created")
            if set(item["confirmed"]) != set(PAGES):
                raise HTTPException(409, "Confirm every page first")
            item.update(state="creating", error="")
            self.save()
            self.wake()
        elif action == "discard":
            if item["state"] == "creating":
                raise HTTPException(409, "Wait for this step to finish")
            self.items.remove(item)
            self.save()
            return {}
        else:
            raise HTTPException(400, "Unknown action")
        return self.public(item)

    def adopt(self, key):
        """A draft from an agent the helper found. The page order and checks stay the same."""
        seen = next((f for f in self.engines.found() or [] if isinstance(f, dict) and f.get("id") == key), None)
        if not seen or seen.get("engine") not in CATALOG:
            raise HTTPException(404, "Look for agents again. This one is no longer listed.")
        title = CATALOG[seen["engine"]]["title"]
        plan = blank()
        plan.update(
            name=str(seen["name"])[:48], engine=seen["engine"], tools=native_tools.usual(seen["engine"]),
            instructions=str(seen["instructions"])[:12000] or "You are a helpful assistant. Use your notes and memory.",
            adopt={k: seen[k] for k in ("id", "engine", "where", "memory", "skills")},
        )
        return self.add(plan, None, dict(
            role="These are its own instructions, from its SOUL.md. Change anything you like. The original stays as it is.",
            engine=f"It runs on {title} now. The copy gets its own {title}, and your model settings from Resonance.",
            tools=f"Tool switches are not copied from the original, so turn on what it needs. {seen['memory']} notes and {seen['skills']} skills will be copied.",
            connections="Its passwords, keys and chat accounts are not copied. Give it connections here instead.",
        ))

    @staticmethod
    def prefill(template):
        if template is None:
            return {}
        try:
            return dict(name=words(template["name"], 48), instructions=words(template["prompt"], 12000))
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "Check the template")

    # The chat beside the pages

    def keep(self, item, page, values):
        """Hold on to what the owner typed, so the overseer sees it. Confirms nothing."""
        if page not in PAGES or not isinstance(values, dict):
            return
        plan = item["plan"]
        try:
            new = self.check(page, values, plan)
        except (HTTPException, KeyError, TypeError, ValueError, AttributeError, ZoneInfoNotFoundError):
            if page != "role":
                return
            sizes = dict(name=48, instructions=12000)  # half a page is worth keeping too
            new = {k: values[k] for k, n in sizes.items() if isinstance(values.get(k), str) and len(values[k]) <= n}
        if any(plan.get(k) != v for k, v in new.items()):
            plan.update(new)
            gone = {page} | ({"tools"} if "tools" in new else set())
            item["confirmed"] = [p for p in item["confirmed"] if p not in gone]

    async def facts(self):
        """What Resonance knows by itself, so nobody has to ask the owner."""
        await self.router.survey(5)
        found = [s for s in await asyncio.gather(*(self.team.status(s) for s in self.keys)) if s]
        ours = {s["slot"]: s["name"] for s in found if (s.get("engine") or "genesis") in MODELS}
        if len(found) < len(self.keys) or len(self.keys) < MAX_SLOTS and self.engines.state()["online"]:
            room = "Yes. Resonance makes the room by itself when the owner presses Create agent. Nothing has to be freed or added first."
        elif len(self.keys) < MAX_SLOTS:
            room = "Not now. The Resonance helper on this computer is not running, and it is needed to make room. The draft can be made anyway."
        else:
            room = f"No. All {MAX_SLOTS} places are in use, so the owner has to remove an agent first. The draft can be made anyway."
        return dict(
            models=self.router.known(ours),
            models_note="Resonance, OpenClaw and Hermes agents use these models. One that already answers for other agents works and can use tools."
            " Antigravity always uses Google's cloud, on the owner's own plan there. A server that is not set up yet is added by the owner under Settings, Endpoints, Find local servers.",
            room_for_another_agent=room,
        )

    def about(self, item, page):
        if not item or item["state"] != "draft":
            if item:
                return "\nThe owner is in the guided setup now, with this chat beside it. Their new agent is already being created, so its setup cannot be changed any more."
            return ("\nThe owner is in the guided setup now, with this chat beside it." + STEER + (
                " They have no draft open yet. If you do not know what the agent is for, also when they only say hello, call ask_owner at once to ask what it should do, and offer ideas that fit their connections and the agents they have. When you draft one it opens in front of them by itself, so do not tell them to press anything to open it."))
        plan = item["plan"]
        links = {i["id"]: i["name"] for i in self.connections.items}
        data = {k: plan.get(k) for k in ("name", "instructions", "engine", "tools", "interval", "at", "task", "timezone")}
        model = next((e["name"] for e in self.router.data["endpoints"] if e["id"] == plan["endpoint"]), None)
        data["engine"] = "genesis (call it the Resonance engine)" if plan["engine"] == "genesis" else plan["engine"]
        data["model"] = model or "automatic, the first one that works"
        data["internet"] = "search" if plan["search"] else "read" if plan["fetch"] else "none"
        data["connections"] = [dict(name=links[c["id"]], items=c["scope"]) for c in plan["connections"] if c["id"] in links]
        if plan.get("adopt"):
            data["note"] = "Copied from an existing agent, so its engine cannot change."
        return (
            "\nThe owner is in the guided setup now, with this chat beside it. They are on the page "
            + json.dumps(page if page in PAGES else "review") + " of the draft with draft_id " + json.dumps(item["id"]) + "."
            " When they ask for a change to it, make it at once: call draft_agent_setup with that draft_id and only what changes."
            " The page in front of them updates by itself, so do not tell them to press anything to see it. They still confirm each page."
            " If they only ask something, answer it and change nothing. Keep answers short."
            + STEER +
            " When nothing important is open any more, say that the setup is complete, and that they can go through the pages with Looks good, next and then press Create agent."
            " The draft so far, as data: " + json.dumps(data, ensure_ascii=False)
        )

    def seen(self, source):
        """For an overseer elsewhere, which gets no note with the owner's message: what the owner has in front of them."""
        item, page, until = self.looking
        return dict(now=self.about(next((i for i in self.items if i["id"] == item), None), page).strip()) if self.team.addressed(source) and time.time() < until else {}

    async def ask(self, body):
        try:
            text = words(body.get("text"), 8000, True)
        except ValueError:
            raise HTTPException(400, "Write a message first")
        lead = self.team.overseer
        status = await self.call(lead, "status", {}, quiet=True) if lead is not None else None
        if not status or not status.get("active") or status.get("onboarding"):
            raise HTTPException(409, "Your overseer is not ready to chat")
        if status.get("busy"):
            raise HTTPException(409, f"{status['name']} is still working on something. Try again when it is done.")
        item = self.find(body["id"]) if body.get("id") else None
        try:
            zone = ZoneInfo(body.get("timezone") or "UTC").key
        except (TypeError, ValueError, ZoneInfoNotFoundError):
            zone = "UTC"
        if item and item["state"] == "draft":
            if item["plan"]["timezone"] == "UTC" and "schedule" not in item["confirmed"]:
                item["plan"]["timezone"] = zone
            self.keep(item, body.get("page"), body.get("values"))
            # Asking about a setup lets the overseer of the moment change it.
            item["source"] = lead
            self.save()
        self.focus = item and item["id"]
        self.looking = (self.focus, body.get("page"), time.time() + 7200)
        await self.call(lead, "chat", dict(text=text, mode="chat", about=self.about(item, body.get("page")) + " The owner's time zone is " + zone + "."
            + "\nWhat Resonance already knows, as data. Never ask the owner about it: " + json.dumps(await self.facts(), ensure_ascii=False)))
        return self.public(item) if item else {}

    # The overseer's side

    async def options(self, body, source=None):
        """What a new agent could use. No addresses, tokens or keys."""
        engine = body.get("engine") if isinstance(body, dict) else None
        found = await asyncio.gather(*(self.team.status(s) for s in self.keys))
        away = [f"{o['title']} ({o['where']})" for o in self.machines.offers()]
        out = dict(
            elsewhere=dict(agents=away, note="These run on other machines. Only the owner can choose one, on the Engine page of the setup.") if away else "No other machines. The owner can add one in Settings, Machines.",
            engines={"genesis": "Built in. Call it the Resonance engine, its old name was Genesis. Graph memory, protocols and file reviews. Best for most agents.",
                     **{k: v["about"] for k, v in CATALOG.items()}},
            internet={"none": "No internet", "read": "Reads public web pages", "search": "Also searches. " + ("Uses the Brave Search key all agents share, so no key is needed." if self.access.shared() else "Needs a Brave Search key, which the owner enters on the Internet page of the setup, before the agent is created, or once for all agents under Settings, Web search.")},
            connections=[
                dict(name=i["name"], kind=i["kind"], items=[] if i["kind"] in SINGLE else i["allow"][:60])
                for i in self.connections.items
            ],
            voices=await self.voices.voices() or "Not listed here. The owner can choose one on the Personality page.",
            agents=[s["name"] for s in found if s],
            open_drafts=[
                dict(draft_id=i["id"], **{k: i["plan"].get(k) for k in ("name", "title", "instructions", "persona", "voice", "engine", "interval", "at", "task", "timezone")})
                for i in self.items if i["source"] == source and i["state"] == "draft"
            ],
            **await self.facts(),
            **self.seen(source),
        )
        if engine in ("genesis", *CATALOG):
            can = native_tools.switchable(engine)
            out["tools"] = {r["id"]: f"{r['name']}. {r['description']}" for r in native_tools.catalog(engine, can) if r["id"] in can}
        else:
            out["tools"] = "Ask again with an engine to see its built-in tools."
        return out

    async def draft(self, source, body):
        """Anything the overseer got wrong is left out and reported, for the owner to fill in.

        A revision changes only what it mentions, and changed pages need confirming again.
        """
        if not isinstance(body, dict):
            raise HTTPException(400, "Describe the agent")
        mine = [i for i in self.items if i["state"] == "draft" and i["source"] == source]
        name = str(body.get("name") or "").strip().casefold()
        item = next((i for i in mine if i["id"] == body.get("draft_id")), None) or next(
            (i for i in mine if i["plan"]["name"].casefold() == name), None) or next(
            # The owner is asking about an empty one, and the overseer left out its id.
            (i for i in mine if i["id"] == self.focus and not i["plan"]["name"]), None)
        if body.get("draft_id") and not item:
            raise HTTPException(400, "That draft no longer exists. Leave out draft_id to start a new one")
        old = item["plan"] if item else blank()
        plan, skipped = json.loads(json.dumps(old)), []
        try:
            for ours, theirs, size in (("name", "name", 48), ("instructions", "instructions", 12000)):
                if not item or body.get(theirs) is not None:
                    plan[ours] = words(body.get(theirs), size, True)
        except ValueError:
            raise HTTPException(400, "A setup needs a name up to 48 characters and instructions")
        if isinstance(body.get("title"), str) and body["title"].strip().isprintable():
            plan["title"] = body["title"].strip()[:40]
        # Also when it sent new instructions, but forgot the name in them.
        plan["instructions"] = renamed(plan["instructions"], old["name"], plan["name"])[:12000]
        moved = plan["name"] != old["name"] and plan["instructions"] == renamed(old["instructions"], old["name"], plan["name"])[:12000]
        if isinstance(body.get("personality"), str):
            plan["persona"] = body["personality"].strip()[:1200]
        plan["persona"] = renamed(plan["persona"], old["name"], plan["name"])[:1200]
        if isinstance(body.get("voice"), str):
            said = body["voice"].strip()
            named = next((v for v in await self.voices.voices() if v.casefold() == said.casefold()), None)
            if said and not named:
                skipped.append("voice: not one of the voices that setup_options lists. The owner can choose one on the Personality page")
            else:
                plan["voice"] = named or ""
        engine = body.get("engine")
        if plan.get("adopt") and engine and engine != plan["engine"]:
            skipped.append("engine: its copied memory only fits " + plan["engine"])
        elif engine in ("genesis", *CATALOG):
            if engine != plan["engine"] or not item:
                plan.update(engine=engine, tools=native_tools.usual(engine))
        elif engine:
            skipped.append(f"engine: {engine} is not available")
        if body.get("model") is not None:
            wanted = str(body["model"]).strip().casefold()
            link = next((e for e in self.router.data["endpoints"] if wanted in (e["name"].casefold(), e["model"].casefold()) and e["enabled"]), None)
            if link or wanted in ("", "automatic"):
                plan["endpoint"] = link["id"] if link else ""
            else:
                skipped.append(f"model: {body['model']} is not set up or is switched off")
        if body.get("internet") in ("none", "read", "search"):
            plan.update(fetch=body["internet"] != "none", search=body["internet"] == "search")
        if "tools" in body:
            can = native_tools.switchable(plan["engine"])
            plan["tools"] = native_tools.usual(plan["engine"])
            for tool in self.listed(body["tools"]):
                if tool not in can:
                    skipped.append(f"tools: {plan['engine']} has no {tool}")
                elif tool not in plan["tools"]:
                    plan["tools"].append(tool)
        if "connections" in body:
            plan["connections"] = []
            for row in self.listed(body["connections"]):
                name = row.get("name") if isinstance(row, dict) else row
                link = next((i for i in self.connections.items if i["name"].casefold() == str(name).casefold()), None)
                if not link or any(c["id"] == link["id"] for c in plan["connections"]):
                    skipped.append(f"connections: {name} was not found")
                    continue
                wanted = self.listed(row.get("items")) if isinstance(row, dict) else []
                plan["connections"].append(dict(
                    id=link["id"], policy="ask",
                    scope=[] if link["kind"] in SINGLE else [x for x in link["allow"] if x in wanted]))
        if "can_message" in body:
            found = await asyncio.gather(*(self.team.status(s) for s in self.keys))
            plan["contacts"] = [c | {"to": None} for c in plan["contacts"] if c["from"]]
            for name in self.listed(body["can_message"]):
                peer = next((s for s in found if s and s["name"].casefold() == str(name).casefold()), None)
                if not peer:
                    skipped.append(f"can_message: {name} was not found")
                    continue
                row = next((c for c in plan["contacts"] if c["slot"] == peer["slot"]), None)
                if row:
                    row["to"] = "ask"
                else:
                    plan["contacts"].append({"slot": peer["slot"], "to": "ask", "from": None})
        if body.get("timezone"):
            try:
                plan["timezone"] = ZoneInfo(body["timezone"]).key
            except (TypeError, ValueError, ZoneInfoNotFoundError):
                skipped.append("timezone: use an IANA name such as Europe/Paris")
        self.repeat(plan, body, skipped)
        plan["task"] = renamed(plan["task"], old["name"], plan["name"])[:4000]
        notes = body.get("reasons")
        notes = {p: str(notes[p])[:400] for p in PAGES if notes.get(p)} if isinstance(notes, dict) else {}
        if item:
            fields = dict(role=("name", "title", "instructions"), personality=("persona", "voice"), engine=("engine", "endpoint"), internet=("fetch", "search"), tools=("engine", "tools"),
                          connections=("connections",), contacts=("contacts",), schedule=("interval", "at", "task", "timezone"))
            same = {p for p in PAGES if all(old.get(f) == plan.get(f) for f in fields[p])}
            item["confirmed"] = [p for p in item["confirmed"] if p in same]
            # An old reason must not describe a new value.
            notes = {**{p: renamed(n, old["name"], plan["name"]) for p, n in item["notes"].items() if p in same or p == "role" and moved}, **notes}
            item.update(plan=plan, notes=notes, t=int(time.time()))
            self.save()
        else:
            item = self.add(plan, source, notes)
        return dict(
            id=item["id"],
            schedule=self.rhythm(plan) + " If that is not what the owner asked for, correct it now. Tell them exactly this rhythm.",
            result="The setup is ready for the owner to walk through, page by page. Nothing has been created yet."
            " If the owner is in the guided setup, the pages are already open in front of them. Otherwise tell them to press Walk through it."
            + (" Its web search needs a Brave Search key, which the owner enters on the Internet page before the agent can be created." if plan["search"] and not item["key"] and not self.access.shared() else " Its web search uses the key all agents share. No key is needed, even if you said so before." if plan["search"] and not item["key"] else "")
            + (f" The instructions still say {old['name']}. If that is this agent's old name, send them again with the new one." if old["name"] and old["name"] != plan["name"] and re.search(r"(?<!\w)" + re.escape(old["name"]) + r"(?!\w)", plan["instructions"]) else "")
            + (" Some values were left out. If you can correct them, call this again with this draft_id." if skipped else ""),
            **({"left_out": [str(s)[:120] for s in skipped[:20]]} if skipped else {}),
        )

    @staticmethod
    def rhythm(plan):
        """The schedule in words, so the overseer describes what it really drafted."""
        minutes = plan["interval"]
        if not minutes:
            return "It works only when asked."
        if plan.get("at"):
            return f"It works every single day at {plan['at']}."
        for size, word in ((1440, "days"), (60, "hours"), (1, "minutes")):
            if minutes % size == 0:
                return f"It works every {minutes // size} {word}, with no fixed time of day."

    @staticmethod
    def repeat(plan, body, skipped):
        minutes, at, task = (body.get(k) for k in ("repeat_minutes", "repeat_at", "repeat_task"))
        if minutes is None and at is None and task is None:
            return
        if minutes == 0 and not at:
            plan.update(interval=0, at="", task="")
            return
        now = dict(interval=plan["interval"], at=plan.get("at", ""), task=plan["task"])
        if at:
            if not isinstance(at, str) or not re.fullmatch(CLOCK, at):
                return skipped.append("schedule: repeat_at must be a 24-hour time such as 07:00")
            now.update(interval=1440, at=at)
        elif minutes:
            if type(minutes) is not int or not 0 < minutes <= 525600:
                return skipped.append("schedule: repeat_minutes must be a whole number")
            now.update(interval=minutes, at="")
        if isinstance(task, str) and task.strip():
            now["task"] = task.strip()[:4000]
        if not now["interval"] or not now["task"]:
            return skipped.append("schedule: give repeat_task together with repeat_at or repeat_minutes")
        plan.update(now)

    @staticmethod
    def listed(value):
        return value[:80] if isinstance(value, list) else []

    # Creating

    def steps(self, item):
        plan = item["plan"]
        skip = {
            "internet": not (plan["fetch"] or plan["search"]),
            "connections": not plan["connections"],
            "contacts": not plan["contacts"],
            "engine": plan["engine"] == "genesis",
            "tools": ":" in plan["engine"] or not native_tools.ids(plan["engine"]),  # an outside agent's own tools are set where it runs
            "notes": not plan.get("adopt") or not (plan["adopt"]["memory"] or plan["adopt"]["skills"]),
        }
        return [s for s in STEPS if not skip.get(s)]

    def wake(self):
        for item in self.items:
            if item["state"] == "creating" and item["id"] not in self.jobs:
                self.jobs[item["id"]] = asyncio.create_task(self.create(item))

    async def create(self, item):
        try:
            for step in self.steps(item):
                if step not in item["done"]:
                    await getattr(self, "do_" + step)(item, item["plan"])
                    item["done"].append(step)
                    self.save()
            item.update(state="done", key="")
        except HTTPException as exc:
            item.update(state="failed", error=str(exc.detail))
        except Exception as exc:
            print("Guided setup:", type(exc).__name__, flush=True)
            item.update(state="failed", error="Something unexpected went wrong. Try again.")
        finally:
            self.jobs.pop(item["id"], None)
            self.save()

    async def until(self, ready, limit, problem):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            value = await ready()
            if value:
                return value
            await asyncio.sleep(self.pause)
        raise HTTPException(504, problem)

    async def settled(self, limit=7500, mine=True):
        """Wait for the host helper. Its failures count only if the last request was ours."""

        async def ready():
            now = self.engines.state()
            if now["pending"]:
                return None
            if now["failed"] and mine:
                raise HTTPException(409, now["message"] or "The Resonance helper could not finish")
            return now

        return await self.until(ready, limit, "The Resonance helper took too long")

    async def do_slot(self, item, plan):
        async def look():
            found = await asyncio.gather(*(self.call(s, "status", {}, quiet=True) for s in self.keys))
            taken = {i["slot"] for i in self.items if i is not item and i["state"] in ("creating", "failed")}
            free = [(s, b) for s, b in zip(self.keys, found) if b and "name" in b and b["name"] is None and s not in taken]
            free.sort(key=lambda x: (x[1].get("gateway") or "") not in (plan["engine"], ""))
            free.sort(key=lambda x: (x[1].get("gateway") or "") != plan["engine"])
            return free or all(found) and [None]

        free = await self.until(look, 90, "Some agent slots are not responding")
        if free != [None]:
            item["slot"] = free[0][0]
            return
        if len(self.keys) >= MAX_SLOTS:
            raise HTTPException(409, f"All {MAX_SLOTS} agent slots are in use. Remove an agent first.")
        await self.engines.choose({"slots": len(self.keys) + 1})
        # Adding a slot restarts the console, which then carries on from here.
        await self.settled(600)
        raise HTTPException(409, "Room was added. Try again to continue.")

    async def do_save(self, item, plan):
        slot = item["slot"]
        now = await self.call(slot, "status", {})
        if now.get("name") is None:
            if plan["endpoint"]:
                self.router.find(plan["endpoint"])
            await self.call(slot, "save", dict(
                name=plan["name"], title=plan.get("title", ""), prompt=plan["instructions"], persona=plan["persona"], engine="genesis", timezone=plan["timezone"],
                interval=plan["interval"], at=plan.get("at", ""), task=plan["task"], room=True, seed=True))
            self.router.bind(slot, plan["endpoint"])
            if plan["voice"]:
                self.voices.give(slot, plan["voice"])
        elif now["name"] != plan["name"]:
            item["slot"] = None
            item["done"].remove("slot")
            raise HTTPException(409, "Another agent took this slot. Try again.")

    async def do_approve(self, item, plan):
        waiting = await self.call(item["slot"], "pending", {})
        if waiting.get("draft"):
            await self.call(item["slot"], "decision", dict(id=waiting["draft"]["id"], approve=True))
        # Nothing scheduled should start before the rest is in place.
        await self.call(item["slot"], "pause", {})

    async def do_internet(self, item, plan):
        await self.call(item["slot"], "web-settings", dict(fetch=plan["fetch"], search=plan["search"], key=item["key"], **({"shared": True} if self.access.shared() else {})))

    async def do_connections(self, item, plan):
        async with self.connections.lock:
            for row in plan["connections"]:
                body = dict(action="assign", id=row["id"], slot=item["slot"], policy=row["policy"])
                await self.connections.act({**body, **({"scope": row["scope"]} if row["scope"] else {})})

    async def do_contacts(self, item, plan):
        for row in plan["contacts"]:
            for a, b, mode in ((item["slot"], row["slot"], row["to"]), (row["slot"], item["slot"], row["from"])):
                if mode:
                    await self.comms.set_link({"from": a, "to": b, "mode": mode})

    async def do_engine(self, item, plan):
        slot, engine = item["slot"], plan["engine"]
        if ":" in engine:
            async def there():
                offer = self.machines.offer(engine)
                return offer and offer["online"]

            await self.until(there, 60, "The machine this agent should run on is offline")
            await self.machines.use(slot, engine)
            return

        async def running():
            now = await self.call(slot, "status", {}, quiet=True)
            return now and now.get("engine") == engine and now.get("gateway") == engine

        await self.settled(mine=False)
        if not await running():
            await self.engines.choose(dict(slot=slot, engine=engine))
            await self.settled()
            await self.until(running, 120, f"{CATALOG[engine]['title']} did not start")

    async def do_tools(self, item, plan):
        slot, engine = item["slot"], plan["engine"]
        want = set(plan["tools"])
        if engine == "genesis":
            await self.call(slot, "own-tools", {"tools": {t: t in want for t in native_tools.ids("genesis")}})
            return
        now = await self.controls(slot, dict(action="read"))
        have = {r["id"]: r["enabled"] for r in now["catalog"]}
        have.update({k: now[k] for k in native_tools.QUICK if k in now})
        changes, tools = {}, {}
        for tool in native_tools.switchable(engine):
            on = tool in want
            if have.get(tool) is on or (have.get(tool) is None and not on):
                continue
            if type(have.get(tool)) is not bool and tool not in now:
                raise HTTPException(409, "This engine has its own tool rules. Set its tools in its panel, then discard this setup.")
            (changes if tool in native_tools.QUICK else tools)[tool] = on
        if tools:
            changes["tools"] = tools
        if changes:
            await self.controls(slot, dict(action="apply", changes=changes))

    async def do_notes(self, item, plan):
        await self.settled(mine=False)
        self.engines.ask(slot=item["slot"], engine=plan["engine"], adopt=plan["adopt"]["id"])
        await self.settled()

    async def controls(self, slot, body):
        await self.settled(mine=False)
        await self.access.change({"slot": slot, **body})

        async def answer():
            now = await self.access.show(slot)
            if now["error"]:
                raise HTTPException(409, now["error"])
            return None if now["pending"] else now["native"]

        return await self.until(answer, 330, "The engine did not answer")

    async def do_start(self, item, plan):
        await self.call(item["slot"], "resume", {})


def install(app, path, keys, forward, **parts):
    async def call(slot, action, body, quiet=False):
        """One worker request. A worker that is restarting gets another chance."""
        for attempt in range(1 if quiet else 20):
            reply = await forward(slot, action, body)
            if reply.status_code != 503:
                break
            if not quiet:
                await asyncio.sleep(3)
        result = json.loads(reply.body)
        if reply.status_code == 200:
            return result
        if quiet:
            return None
        detail = result.get("detail") if isinstance(result, dict) else None
        raise HTTPException(reply.status_code, detail or "The agent did not respond")

    guided = Guided(path, keys, call, **parts)

    @app.get("/api/guided")
    async def read():
        return await guided.view()

    @app.post("/api/guided")
    async def change(body: dict):
        return await guided.act(body)

    return guided
