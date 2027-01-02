"""What can start an agent besides the clock: a file that arrives in a folder, or a signal from another program.

Modeled on Noesis. Only the owner sets one up, and writes the task. What arrives is information for that task and never
an instruction. No model runs while waiting. Folders are looked at by the host helper, beside Docker: agents see only the
new files it hands over, never the folder. A signal's address is the secret, so only its hash is stored.
"""

import asyncio
import hashlib
import json
import os
import secrets
import time

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from folders import watchable
from updater import load, save

MOST = 40
HOURLY = 60  # signals that one address may start in an hour
LINES = 32_000


def sealed(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


class Wakeups:
    def __init__(self, folder, keys, forward):
        self.path, self.watch, self.status = folder / "wakeups.json", folder / "watch.json", folder / "engines-status.json"
        self.drop, self.keys, self.forward = folder / "dropped", keys, forward
        self.items = load(self.path).get("items", [])
        self.recent, self.busy, self.task = {}, asyncio.Lock(), None
        self.publish()

    def store(self):
        save(self.path, dict(items=self.items))
        self.path.chmod(0o600)
        self.publish()

    def publish(self):
        save(self.watch, [dict(id=w["id"], folder=w["folder"]) for w in self.items if w["kind"] == "folder" and w["on"]])

    def find(self, slot, key):
        item = next((w for w in self.items if w["id"] == key and w["slot"] == slot), None)
        if not item:
            raise HTTPException(404, "This wake-up is no longer there")
        return item

    def list(self, slot):
        told = load(self.status)
        seen = told.get("folders") or {} if told.get("seen", 0) > time.time() - 60 else None
        problem = lambda w: w["problem"] or (w["kind"] == "folder" and w["on"] and ("The Resonance helper is not running, so nobody is looking at this folder." if seen is None else seen.get(w["id"], ""))) or ""
        return [{**{k: w[k] for k in ("id", "kind", "name", "task", "folder", "on", "last", "count")}, "problem": problem(w)} for w in self.items if w["slot"] == slot]

    def act(self, slot, body):
        """What the owner does with them. Returns a new secret, if there is one."""
        command, secret = body.get("command"), None
        if command == "add":
            name, task, kind = (" ".join(str(body.get("name") or "").split()), str(body.get("task") or "").strip(), body.get("kind"))
            folder = str(body.get("folder") or "").strip() if kind == "folder" else ""
            if not 1 <= len(name) <= 80 or not name.isprintable() or not 1 <= len(task) <= 4000 or kind not in ("folder", "signal"):
                raise HTTPException(400, "Enter a name and what the agent should do")
            if kind == "folder" and not watchable(folder):
                raise HTTPException(400, "Enter the whole path of a folder on this computer, such as C:\\Users\\you\\Documents\\Scans. Folders that programs keep for themselves cannot be watched.")
            if len(self.items) >= MOST:
                raise HTTPException(400, f"There are {MOST} wake-ups already. Delete one first.")
            item = dict(id=secrets.token_hex(8), slot=slot, kind=kind, name=name, task=task, folder=folder, on=True, last=0, count=0, problem="", seal="")
            self.items.append(item)
        else:
            item = self.find(slot, body.get("id"))
        if command == "delete":
            self.items.remove(item)
        elif command == "toggle":
            item.update(on=not item["on"], problem="")
        elif command == "renew" and item["kind"] != "signal" or command not in ("add", "renew"):
            raise HTTPException(400, "Unknown action")
        elif item["kind"] == "signal":
            secret = secrets.token_urlsafe(32)
            item["seal"] = sealed(secret)
        self.store()
        return secret

    def clear(self, slot):
        self.items = [w for w in self.items if w["slot"] != slot]
        self.store()

    async def fire(self, item, **what):
        r = await self.forward(item["slot"], "wake", dict(id=item["id"], name=item["name"], task=item["task"], kind=item["kind"], **what))
        said = json.loads(r.body)
        item["problem"] = "" if r.status_code == 200 else str(said.get("detail") if isinstance(said, dict) else "")[:300] or "The agent did not answer."
        if r.status_code == 200:
            item.update(last=int(time.time()), count=item["count"] + 1)
        if item in self.items:
            self.store()
        return r.status_code == 200

    async def signal(self, secret, text):
        seal = sealed(secret)
        item = next((w for w in self.items if w["seal"] and secrets.compare_digest(w["seal"], seal)), None)
        if not item or not item["on"]:
            return 404
        now = time.time()
        times = [t for t in self.recent.get(item["id"], []) if t > now - 3600]
        if len(times) >= HOURLY:
            item["problem"] = f"More than {HOURLY} signals came within an hour. The rest were turned away."
            return 429
        self.recent[item["id"]] = times + [now]
        return 202 if await self.fire(item, text=text) else 503

    async def sweep(self):
        """Hand over what the helper left here. It stays until the agent took it, for a day at most."""
        async with self.busy:
            waiting = {}
            for path in sorted(self.drop.glob("*.json")) if self.drop.is_dir() else []:
                try:
                    news = json.loads(path.read_text(encoding="utf8"))
                    old = path.stat().st_mtime < time.time() - 86400
                except (OSError, ValueError):
                    path.unlink(missing_ok=True)
                    continue
                left = []
                for ident in dict.fromkeys(n["id"] for n in news):
                    item = next((w for w in self.items if w["id"] == ident and w["on"]), None)
                    mine = [n for n in news if n["id"] == ident]
                    # One that could not be handed over keeps its place, and the ones behind it.
                    if item and not old and (waiting.get(ident) or not await self.fire(item, files=[{k: v for k, v in n.items() if k != "id"} for n in mine])):
                        waiting[ident] = True
                        left += mine
                if not left:
                    path.unlink(missing_ok=True)
                elif len(left) != len(news):
                    made = path.stat().st_mtime
                    save(path, left)
                    os.utime(path, (made, made))

    def wake(self):
        async def loop():
            while True:
                await asyncio.sleep(5)
                try:
                    await self.sweep()
                except Exception as exc:
                    print("Handing over files failed:", type(exc).__name__, flush=True)

        self.task = asyncio.create_task(loop())


def install(app, folder, keys, forward):
    wakeups = Wakeups(folder, keys, forward)

    @app.post("/api/wakeups")
    async def change(body: dict):
        slot = body.get("slot")
        if slot not in keys:
            raise HTTPException(404)
        secret = wakeups.act(slot, body) if body.get("command") else None
        return dict(items=wakeups.list(slot), secret=secret)

    @app.post("/signal/{secret}")
    async def signal(secret: str, req: Request):
        text = bytes(await req.body()).decode("utf-8", "replace")
        code = await wakeups.signal(secret[:200], text[:LINES])
        said = {202: "Received", 404: "There is no such signal", 429: "Too many signals", 503: "The agent cannot take this now"}[code]
        return JSONResponse(dict(detail=said), code)

    return wakeups
