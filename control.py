"""What the overseer may change in other agents' engines. The owner decides.

Each agent is off limits until the owner opens it, fully or for chosen areas. Every
change is a request. It waits for the owner unless they chose to let some areas, or
everything, apply alone. A request made after the overseer read suspicious text
always waits. Keys, security and the link to Resonance are locked for everyone here.
"""

import asyncio
import json
import secrets
import time

from fastapi import HTTPException

import engine_config as rules
from engines import CATALOG, adjustable

MODES = ("ask", "list", "all")
LEVELS = ("none", "partial", "full")
WAIT = 86400
KEEP = 60
OPEN = ("asked", "approved", "applying")


class Control:
    def __init__(self, path, keys, forward, engines, team, docs, note):
        self.path, self.keys, self.forward = path, keys, forward
        self.engines, self.team, self.docs, self.note = engines, team, docs, note
        saved = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
        self.mode = saved.get("mode") if saved.get("mode") in MODES else "ask"
        self.allow = [a for a in saved.get("allow", []) if a in rules.IDS]
        self.agents = {s: a for s, a in saved.get("agents", {}).items() if s in keys and a.get("access") in LEVELS}
        self.requests = saved.get("requests", [])
        for r in self.requests:
            if r["state"] == "applying":
                r.update(state="failed", error="Resonance restarted while this was being applied. Check the agent’s settings.")
        self.lock, self.runner = asyncio.Lock(), None

    def save(self):
        done = [r for r in self.requests if r["state"] not in OPEN][-KEEP:]
        self.requests = [r for r in self.requests if r["state"] in OPEN or r in done]
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(dict(mode=self.mode, allow=self.allow, agents=self.agents, requests=self.requests)), encoding="utf8")
        temp.chmod(0o600)
        temp.replace(self.path)

    # Who may be changed

    def clear(self, slot):
        """The agent is gone, or someone else leads now. Nothing it asked for, or was allowed, carries over."""
        self.agents.pop(slot, None)
        self.requests = [r for r in self.requests if r["slot"] != slot]
        self.save()

    def areas(self, slot):
        mine = self.agents.get(slot, {})
        level = mine.get("access", "none")
        return rules.IDS if level == "full" else [a for a in rules.IDS if a in mine.get("areas", [])] if level == "partial" else []

    async def agent(self, slot):
        try:
            reply = await self.forward(slot, "status", {})
            bot = json.loads(reply.body)
        except (ValueError, TypeError):
            return None
        return bot if reply.status_code == 200 and isinstance(bot, dict) and bot.get("name") else None

    @staticmethod
    def why_not(bot):
        """Why this agent has no settings to change here."""
        if bot["engine"] == "genesis":
            return "It runs on Resonance, which has no settings file of its own. The owner changes it in the agent's Settings."
        if bot["engine"] in CATALOG and not adjustable(bot["engine"]):
            return "It has no settings that can be changed from here. The owner chooses its model in the agent's own window. Read its documentation for the rest."
        if bot["engine"] not in CATALOG or bot.get("gateway") != bot["engine"]:
            return "It runs on another machine, so its settings stay there. Read its documentation and tell the owner what to change."
        return ""

    def current(self, r, bot):
        """Whether a request is still about the same agent and still allowed."""
        return (bot and bot["name"] == r["name"] and bot["engine"] == r["engine"] and not self.why_not(bot)
                and r["source"] in ("owner", self.team.overseer) and r["slot"] != self.team.overseer
                and (r["source"] == "owner" or {c["area"] for c in r["changes"]} <= set(self.areas(r["slot"]))))

    # The helper

    async def job(self, slot, engine, action, changes, wait):
        """One request to the host helper, in turn with everything else it does."""
        async with self.lock:
            until = time.time() + 45
            while True:
                now = self.engines.state()
                if not now["online"] or not now.get("can_configure"):
                    raise HTTPException(409, "The Resonance helper is not running on this computer. The owner can start Resonance again to start it.")
                if not now["pending"]:
                    break
                if time.time() > until:
                    raise HTTPException(409, "Another change is still being made. Try again in a minute.")
                await asyncio.sleep(1)
            ident = self.engines.ask(slot=slot, engine=engine, settings=action, changes=changes)
            until = time.time() + wait
            while time.time() < until:
                await asyncio.sleep(1)
                host = self.engines.report()
                if host.get("done") == ident:
                    result = host.get("settings")
                    if host.get("failed") or not isinstance(result, dict):
                        raise HTTPException(409, "The engine's settings could not be read or changed. Check that it is running.")
                    return result
            raise HTTPException(409, "The Resonance helper did not answer in time")

    # The overseer's side. Plain words come back, so it can tell the owner.

    async def target(self, source, body):
        slot = body.get("slot") if isinstance(body, dict) else None
        if not isinstance(slot, str) or slot not in self.keys or slot == source:
            return None, None, "Select a different deployed agent. Use list_agents for its slot."
        bot = await self.agent(slot)
        if not bot:
            return None, None, "That agent is not available."
        if fault := self.why_not(bot):
            return None, None, fault
        if not self.areas(slot):
            return None, None, f"The owner has not let you see or change {bot['name']}'s engine settings. They can, in Settings, under Overseer, with Manage access."
        return slot, bot, ""

    async def look(self, source, body):
        slot, bot, fault = await self.target(source, body)
        if fault:
            return dict(status=fault)
        wanted = body.get("area")
        mine = self.areas(slot)
        rows = (await self.job(slot, bot["engine"], "read", [], 60)).get("rows", [])
        shown, size = {}, 0
        for r in rows:
            if r["area"] not in mine or (wanted in rules.IDS and r["area"] != wanted):
                continue
            value = "(hidden: only the owner can see or change it)" if r.get("hidden") else r.get("value")
            size += len(json.dumps(value)) + 40
            if size > 14000:
                shown["..."] = "More settings are left out. Ask for one area."
                break
            shown[rules.join(r["path"])] = value
        return dict(
            agent=bot["name"], engine=bot["engine"], settings=shown, areas_you_may_change={a: rules.TITLES[a] for a in mine},
            note="Only settings that were set are listed. Look up others with engine_docs. Keys, security and the link to Resonance are left out.",
            recent=[dict(settings=[c["name"] for c in r["changes"]], status=r["state"], **({"problem": r["error"]} if r.get("error") else {}))
                    for r in self.requests if r["slot"] == slot][-5:])

    async def propose(self, source, body):
        slot, bot, fault = await self.target(source, body)
        if fault:
            return dict(status="Not changed. " + fault)
        reason, rows = body.get("reason"), body.get("changes")
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500 or not isinstance(rows, list) or not 1 <= len(rows) <= rules.MOST:
            return dict(status=f"Not changed. Give 1 to {rules.MOST} changes and a short reason.")
        changes = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("setting"), str) or ("value" in row) == (row.get("remove") is True):
                return dict(status="Not changed. Each change needs a setting name and a value, or remove set to true.")
            path = rules.split(row["setting"][:600])
            if row.get("remove") is True:
                changes.append(dict(path=path, remove=True))
            else:
                changes += [dict(path=p, value=v) for p, v in rules.expand(path, row["value"])]
        if len(changes) > rules.MOST or len({rules.join(c["path"]) for c in changes}) < len(changes):
            return dict(status=f"Not changed. Name each setting once, and at most {rules.MOST}.")
        for c in changes:
            if fault := rules.fault(bot["engine"], c):
                return dict(status="Not changed. " + fault + ".")
        where = [rules.area(bot["engine"], c["path"], c.get("value")) for c in changes]
        if missing := set(where) - set(self.areas(slot)):
            return dict(status="Not changed. The owner has not opened this area for you: " + ", ".join(rules.TITLES[a] for a in sorted(missing))
                        + ". They can, in Settings, under Overseer, with Manage access.")
        if any(r["slot"] == slot and r["state"] in OPEN[1:] for r in self.requests):
            return dict(status="Not changed. An earlier change to this agent is still being applied. Try again in a minute.")
        result = await self.job(slot, bot["engine"], "check", changes, 90)
        if "problem" in result:
            return dict(status="Not changed. " + result["problem"])
        if source != self.team.overseer or not set(where) <= set(self.areas(slot)):
            raise HTTPException(403)
        rows = [dict(c, name=rules.join(c["path"]), area=a, before=b) for c, a, b in zip(changes, where, result["before"])]
        rows = [r for r in rows if r["before"] != ({} if r.get("remove") else dict(value=r["value"]))]
        if not rows:
            return dict(status="Nothing to change. It is already set like that.")
        # A new request replaces one the owner has not decided on, so a mistake can be put right. Its old button then does nothing.
        self.requests = [r for r in self.requests if r["slot"] != slot or r["state"] != "asked"]
        careful = str(body.get("careful") or "")[:300]
        if not careful and self.team.addressed(source):
            careful = "the overseer runs outside Resonance, so its changes always wait for you"
        alone = not careful and (self.mode == "all" or (self.mode == "list" and set(where) <= set(self.allow)))
        item = dict(id=secrets.token_hex(12), source=source, slot=slot, name=bot["name"], engine=bot["engine"], changes=rows, reason=reason.strip(),
                    careful=careful, t=int(time.time()), state="approved" if alone else "asked", alone=alone)
        self.requests.append(item)
        self.save()
        if not alone:
            return dict(status="Nothing has changed yet. The owner decides on the Approvals page, not in chat. Tell them to open Approvals.")
        self.note(slot, "The overseer changed engine settings without asking, as you allowed")
        self.kick()
        for _ in range(150):
            if item["state"] not in OPEN:
                break
            await asyncio.sleep(1)
        return dict(status={"done": "Changed, and the agent restarted.", "failed": "Not changed. " + item.get("error", "")}.get(
            item["state"], "Allowed. It applies as soon as that agent is free. Check later with read_engine_settings."))

    # Applying, one at a time, when the agent is free

    def kick(self):
        if any(r["state"] == "approved" for r in self.requests) and (self.runner is None or self.runner.done()):
            self.runner = asyncio.create_task(self.run())

    async def run(self):
        while item := next((r for r in self.requests if r["state"] == "approved"), None):
            waiting = [r for r in self.requests if r["state"] == "approved"]
            for item in waiting:
                bot = await self.agent(item["slot"])
                if item not in self.requests or item["state"] != "approved":
                    continue
                if bot is None and time.time() < item.get("ok", item["t"]) + WAIT:
                    continue
                if not self.current(item, bot):
                    item.update(state="failed", error="The agent or the overseer’s access changed, so this was not applied.")
                elif not bot.get("busy"):
                    await self.apply(item)
                self.save()
            await asyncio.sleep(3)

    async def apply(self, item):
        item["state"] = "applying"
        self.save()
        try:
            sent = [{k: c[k] for k in ("path", "value", "remove", "before") if k in c} for c in item["changes"]]
            result = await self.job(item["slot"], item["engine"], "apply", sent, 600)
            item.update(state="failed", error=result["problem"]) if "problem" in result else item.update(state="done", at=int(time.time()))
        except HTTPException as exc:
            item.update(state="failed", error=str(exc.detail))
        if item["state"] == "done" and item.get("undoes"):
            for r in self.requests:
                if r["id"] == item["undoes"]:
                    r["state"] = "undone"

    # The owner's side

    def waiting(self):
        """Open requests, for the Approvals page. Old ones lapse."""
        late = [r for r in self.requests if r["state"] == "asked" and (r["t"] < time.time() - WAIT or r["source"] != self.team.overseer)]
        if late:
            self.requests = [r for r in self.requests if r not in late]
            self.save()
        self.kick()
        return [self.public(r) for r in self.requests if r["state"] in OPEN and r["source"] != "owner"]

    def public(self, r):
        return dict({k: r.get(k) for k in ("id", "slot", "name", "engine", "reason", "careful", "t", "state", "alone", "error", "undoes")},
                    by=r["source"], changes=[{k: c[k] for k in ("name", "area", "value", "remove", "before") if k in c} for c in r["changes"]])

    async def view(self):
        bots = await asyncio.gather(*(self.agent(s) for s in self.keys))
        rows = []
        for slot, bot in zip(self.keys, bots):
            if bot and slot != self.team.overseer:
                mine = self.agents.get(slot, {})
                rows.append(dict(slot=slot, name=bot["name"], engine=bot["engine"], can=not self.why_not(bot),
                                 access=mine.get("access", "none"), areas=mine.get("areas", [])))
        now = self.engines.state()
        self.waiting()
        return dict(mode=self.mode, allow=self.allow, agents=rows, areas=rules.AREAS, overseer=self.team.overseer, docs=self.docs.public(),
                    online=bool(now["online"] and now.get("can_configure")), requests=[self.public(r) for r in reversed(self.requests)])

    async def change(self, body):
        action = body.get("action") if isinstance(body, dict) else None
        if action == "mode":
            mode, allow = body.get("mode"), body.get("allow", self.allow)
            if mode not in MODES or not isinstance(allow, list) or not all(a in rules.IDS for a in allow):
                raise HTTPException(400, "Choose how changes are approved")
            # Letting powerful settings change alone is the owner's clear choice, never a slip.
            bold = mode == "all" and self.mode != "all" or mode == "list" and set(allow) & rules.RISKY - (set(self.allow) if self.mode == "list" else set())
            if bold and body.get("confirm") is not True:
                raise HTTPException(409, "Confirm that powerful settings may change without asking")
            self.mode, self.allow = mode, [a for a in rules.IDS if a in allow]
        elif action == "access":
            slot, level, areas = body.get("slot"), body.get("access"), body.get("areas", [])
            if slot not in self.keys or level not in LEVELS or not isinstance(areas, list) or not all(a in rules.IDS for a in areas):
                raise HTTPException(400, "Choose what the overseer may change")
            bot = await self.agent(slot)
            if not bot or slot == self.team.overseer:
                raise HTTPException(409, "Choose a different deployed agent")
            self.agents[slot] = dict(access=level, areas=[a for a in rules.IDS if a in areas])
        elif action in ("decide", "undo"):
            item = next((r for r in self.requests if r["id"] == body.get("id")), None)
            bot = await self.agent(item["slot"]) if item else None
            if item not in self.requests:
                raise HTTPException(409, "This request is no longer waiting")
            if action == "decide":
                if item["state"] != "asked" or type(body.get("approve")) is not bool:
                    raise HTTPException(409, "This request is no longer waiting")
                if not body["approve"]:
                    item.update(state="denied")
                elif not self.current(item, bot):
                    raise HTTPException(409, "The agent or the overseer’s access changed. Nothing was changed.")
                else:
                    item.update(state="approved", ok=int(time.time()))
            else:
                if item["state"] != "done" or any(r["slot"] == item["slot"] and r["state"] in OPEN for r in self.requests):
                    raise HTTPException(409, "This cannot be undone right now")
                back = []
                for c in reversed(item["changes"]):
                    was = c["before"]
                    back.append(dict(path=c["path"], name=c["name"], area=c["area"], before={} if c.get("remove") else dict(value=c["value"]),
                                     **({"value": was["value"]} if "value" in was else {"remove": True})))
                if any(isinstance(c.get("value"), dict) and c["value"] for c in back):
                    raise HTTPException(409, "This removed a whole group of settings. Put it back in the engine’s own panel.")
                self.requests.append(dict(id=secrets.token_hex(12), source="owner", slot=item["slot"], name=item["name"], engine=item["engine"], changes=back,
                                          reason="Undo", t=int(time.time()), state="approved", alone=False, undoes=item["id"]))
            self.kick()
        elif action == "docs":
            if body.get("engine") not in (d["id"] for d in self.docs.public()):
                raise HTTPException(400, "Choose an engine")
            self.docs.fetch(body["engine"])
        else:
            raise HTTPException(400, "Unknown action")
        self.save()
        return await self.view()


def install(app, path, keys, forward, engines, team, docs, note):
    control = Control(path, keys, forward, engines, team, docs, note)

    @app.get("/api/control")
    async def read():
        return await control.view()

    @app.post("/api/control")
    async def change(body: dict):
        return await control.change(body)

    return control
