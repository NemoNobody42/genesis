"""What the owner uses to keep an eye on things: insights, the full log, the firewall level and token limits.

Numbers come from two places. The console sees every model call, and each worker
counts its own tools, tasks and approvals. No message text is stored here.
"""

import asyncio
import json
import sqlite3
import time

from fastapi import HTTPException

from firewall import LEVELS

DAY = 86400
KEEP = 90 * DAY
ROWS = 20000
# What the owner did, in words. Anything not listed is only looking, or a chat.
DEEDS = {
    ("login", 200): "Signed in", ("login", 401): "Someone entered a wrong password", ("login", 429): "Sign-in was blocked after too many tries",
    "logout": "Signed out", "password": "Changed the owner password", "session": "Changed how long this device stays signed in", "profile": "Changed the owner profile",
    "connections.save": "Saved a connection", "connections.delete": "Removed a connection", "connections.assign": "Changed who may use a connection",
    "endpoints.save": "Saved a model endpoint", "endpoints.delete": "Removed a model endpoint", "endpoints.toggle": "Turned a model endpoint on or off", "endpoints.bind": "Changed which model an agent uses",
    "comms.link": "Changed who may message whom", "comms.decide": "Decided on a message between agents", "team": "Chose the overseer", "team/removal": "Decided on a request to delete an agent",
    "control.mode": "Changed how the overseer's setting changes are approved", "control.access": "Changed which engine settings the overseer may change",
    "control.decide": "Decided on the overseer's change to engine settings", "control.undo": "Undid a change to engine settings", "control.docs": "Downloaded engine documentation",
    "safety": "Changed safety settings", "cloud.start": "Started signing in to an outside account", "cloud.forget": "Signed out of an outside account", "voice": "Changed voice settings",
    "updates.install": "Installed an update", "templates.save": "Saved a template", "templates.delete": "Deleted a template", "search-key": "Changed the shared Brave Search key", "access": "Changed an agent's tools or internet access", "access.apply": "Changed an agent's built-in tools",
    "machines.invite": "Made a code to add a machine", "machines.disconnect": "Disconnected a machine", "machines.add": "Saved an outside agent's address", "machines.remove": "Removed an outside agent's address",
    "machines.use": "Chose an outside agent", "machines.key": "Made a tools key for an outside agent", "machines.keyless": "Stopped an outside agent's tools key", "machines.permit": "Decided on an outside agent's request", "machines.uninstall": "Removed an outside agent from its machine",
    "engines.install": "Installed an engine", "engines.remove": "Removed an engine",
    "*/save": "Changed agent settings", "*/delete": "Deleted an agent", "*/pause": "Paused an agent", "*/resume": "Resumed an agent", "*/stop": "Stopped an agent's work",
    "*/goal": "Changed a goal", "*/protocol": "Changed or ran a protocol",
}
OWN = "Its own account"  # what an agent outside Resonance's model route used


class Oversight:
    def __init__(self, path, keys, forward):
        self.path, self.keys, self.forward = path, keys, forward
        saved = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
        self.level = saved.get("level") if saved.get("level") in LEVELS else "standard"
        self.limits = {k: v for k, v in saved.get("limits", {}).items() if k in keys}
        self.db = sqlite3.connect(str(path.with_name("insights.db")), isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS calls(t INTEGER, slot TEXT, model TEXT, server TEXT, input INTEGER, output INTEGER, ms INTEGER, counted INTEGER, cost REAL);
CREATE INDEX IF NOT EXISTS calls_t ON calls(slot,t);
CREATE TABLE IF NOT EXISTS deeds(id INTEGER PRIMARY KEY, t INTEGER, slot TEXT, text TEXT, ok INTEGER);
""")
        self.db.execute("DELETE FROM calls WHERE t<?", (time.time() - KEEP,))

    def save(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(dict(level=self.level, limits=self.limits)), encoding="utf8")
        temp.chmod(0o600)
        temp.replace(self.path)

    # Model calls

    def call(self, slot, endpoint, tokens, ms):
        given, made = tokens or (0, 0)
        cost = (given * (endpoint.get("price_in") or 0) + made * (endpoint.get("price_out") or 0)) / 1e6
        try:
            self.db.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?)", (int(time.time()), slot, endpoint["model"], endpoint["name"], given, made, int(ms), int(bool(tokens)), cost))
        except sqlite3.Error:
            pass  # a full disk must not stop an agent's reply

    def spent(self, slot):
        # A limit can only stop what goes through Resonance, so an agent's own account does not count toward it.
        return self.db.execute("SELECT coalesce(sum(input+output),0) FROM calls WHERE slot=? AND t>? AND server<>?", (slot, time.time() - DAY, OWN)).fetchone()[0]

    def check(self, slot):
        limit = self.limits.get(slot)
        if limit and self.spent(slot) >= limit:
            raise HTTPException(429, "This agent used all the tokens you allow it in 24 hours. Raise its limit on the Insights page, or wait")

    def clear(self, slot):
        self.db.execute("DELETE FROM calls WHERE slot=?", (slot,))
        self.db.execute("UPDATE deeds SET slot='' WHERE slot=?", (slot,))
        if self.limits.pop(slot, None):
            self.save()

    # What the owner did

    def deed(self, path, body, status):
        parts = path.removeprefix("/api/").split("/")
        slot = parts[0] if parts[0] in self.keys else ""
        name = "*/" + "/".join(parts[1:]) if slot else "/".join(parts)
        action = body.get("action") if isinstance(body, dict) else None
        text = DEEDS.get((name, status)) or (DEEDS.get(f"{name}.{action}") if isinstance(action, str) else None) or (DEEDS.get(name) if not isinstance(action, str) else None)
        if name in ("access", "search-key") and "test" in body:
            return
        if name == "*/decision" and isinstance(body, dict):
            text = "Approved a request" if body.get("approve") is True else "Denied a request"
        if not text or (status >= 400 and name != "login"):
            return
        slot = slot or (str(body.get("slot")) if isinstance(body, dict) and body.get("slot") in self.keys else "")
        self.write("" if name == "*/delete" else slot, text, status < 400)

    def write(self, slot, text, ok=True):
        try:
            self.db.execute("INSERT INTO deeds(t,slot,text,ok) VALUES (?,?,?,?)", (int(time.time()), slot, text, int(ok)))
            self.db.execute("DELETE FROM deeds WHERE id<=(SELECT max(id)-? FROM deeds)", (ROWS,))
        except sqlite3.Error:
            pass

    # Reading

    async def ask(self, action, body):
        replies = await asyncio.gather(*(self.forward(i, action, body) for i in self.keys))
        return {i: json.loads(r.body) for i, r in zip(self.keys, replies) if r.status_code == 200}

    async def insights(self, days, offset):
        now = int(time.time())
        step = 3600 if days == 1 else DAY
        shift = -offset * 60  # the browser says how far behind UTC it is
        last = (now + shift) // step
        first = last - (24 if days == 1 else days) + 1
        since = first * step - shift
        rows = self.db.execute(
            "SELECT slot,(t+?)/? AS bucket,sum(input),sum(output),count(*) FROM calls WHERE t>=? GROUP BY 1,2", (shift, step, since)).fetchall()
        series = {}
        for slot, bucket, given, made, _ in rows:
            series.setdefault(slot, [[0, 0] for _ in range(last - first + 1)])[bucket - first] = [given, made]
        models = [dict(r) for r in self.db.execute(
            "SELECT model,server,count(*) AS calls,sum(input) AS input,sum(output) AS output,avg(ms) AS ms,sum(cost) AS cost,sum(1-counted) AS silent"
            " FROM calls WHERE t>=? GROUP BY 1,2 ORDER BY sum(input+output) DESC,3 DESC LIMIT 20", (since,))]
        agents = {r["slot"]: dict(r) for r in self.db.execute(
            "SELECT slot,count(*) AS calls,sum(input) AS input,sum(output) AS output,avg(ms) AS ms,sum(cost) AS cost,sum(1-counted) AS silent FROM calls WHERE t>=? GROUP BY 1", (since,))}
        work = await self.ask("insights", {"since": since})
        return dict(
            buckets=[(first + n) * step - shift for n in range(last - first + 1)], series=series, models=models,
            agents={i: dict(agents.get(i, {}), **work.get(i, {}), spent=self.spent(i), limit=self.limits.get(i)) for i in self.keys if i in agents or i in work},
            level=self.level,
        )

    async def log(self, slot, kind, q, before, limit):
        """Everyone's activity and the owner's own, newest first, in pages by time."""
        want = dict(kind=kind, q=q, before=before, limit=limit)
        found = []
        if kind in ("", "owner") and not slot:
            words = "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            found = [dict(r, kind="owner") for r in self.db.execute(
                "SELECT t,slot,text,ok FROM deeds WHERE t<? AND text LIKE ? ESCAPE '!' ORDER BY id DESC LIMIT ?", (before, words, limit + 1))]
        if kind != "owner":
            if slot:
                reply = await self.forward(slot, "log", want)
                got = {slot: json.loads(reply.body)} if reply.status_code == 200 else {}
            else:
                got = await self.ask("log", want)
            found += [dict(r, slot=i) for i, rows in got.items() for r in rows]
        found.sort(key=lambda r: -r["t"])
        if len(found) <= limit:
            return dict(rows=found, more=None)
        # Never split one second over two pages, or its other half would be lost.
        page = [r for r in found if r["t"] > found[limit]["t"]] or [r for r in found if r["t"] == found[0]["t"]]
        return dict(rows=page, more=page[-1]["t"])


def install(app, path, keys, forward):
    state = Oversight(path, keys, forward)

    @app.get("/api/insights")
    async def insights(days: int = 7, offset: int = 0):
        if days not in (1, 7, 30, 90) or not -840 <= offset <= 840:
            raise HTTPException(400, "Choose a period")
        return await state.insights(days, offset)

    @app.get("/api/log")
    async def log(slot: str = "", kind: str = "", q: str = "", before: int = 0, limit: int = 100):
        if (slot and slot not in keys) or not 1 <= limit <= 5000 or len(q) > 100 or kind not in ("", "tool", "task", "firewall", "approval", "owner"):
            raise HTTPException(400, "Check the filter")
        return await state.log(slot, kind, q.strip(), before or 2**40, limit)

    @app.get("/api/safety")
    async def read():
        return dict(level=state.level, limits=state.limits)

    @app.post("/api/safety")
    async def change(body: dict):
        if "level" in body:
            if body["level"] not in LEVELS:
                raise HTTPException(400, "Choose a firewall level")
            state.level = body["level"]
        if "slot" in body:
            limit = body.get("limit")
            if body["slot"] not in keys or limit is not None and (type(limit) is not int or not 1000 <= limit <= 10**10):
                raise HTTPException(400, "Enter a limit of at least 1,000 tokens, or leave it empty")
            state.limits.pop(body["slot"], None)
            if limit:
                state.limits[body["slot"]] = limit
        state.save()
        if "level" in body:
            await state.ask("status", {})  # every message to a worker carries the level
        return await read()

    return state
