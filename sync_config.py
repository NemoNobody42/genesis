"""Owner review of a redacted engine configuration. No engine credentials here."""
import asyncio
import hashlib
import json
import secrets
import time
from fastapi import HTTPException, Request
from engines import CATALOG, adjustable

# What Resonance itself writes into a new engine. These are not the owner's changes.
STARTING = {
    "hermes": dict(model="genesis/genesis", provider="custom"),
    "openclaw": dict(model="genesis/genesis", provider="genesis", heartbeat="0m",
                     context_window="32768", max_tokens="2048"),
}


def differences(engine, settings, accepted, name):
    """Changes made in the engine since the last review, or since Resonance set it up."""
    starting = {k: v for k, v in STARTING.get(engine, {}).items() if k in settings}
    before = {**starting, **accepted}
    return [dict(key=k, before=before.get(k, ""), after=settings.get(k, ""))
            for k in sorted(set(settings) | set(before))
            # Tools shows the engine's live switches. A name Resonance already uses is not news.
            if k != "tools" and before.get(k) != settings.get(k) and not (k == "name" and settings.get(k) == name)]


def read(path):
    return json.loads(path.read_text()) if path.exists() else {}


def save(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value))
    temp.chmod(0o600)
    temp.replace(path)


class Reviews:
    def __init__(self, root, keys, forward, router):
        self.root, self.keys, self.forward, self.router = root, keys, forward, router
        self.lock = asyncio.Lock()

    def clear(self, slot):
        for engine in CATALOG:
            (self.root / f"accepted-{slot}-{engine}.json").unlink(missing_ok=True)
        (self.root / f"scan-{slot}.json").unlink(missing_ok=True)

    async def inspect(self, slot, body):
        if not isinstance(slot, str) or slot not in self.keys:
            raise HTTPException(400, "Choose an agent")
        reply = await self.forward(slot, "status", {})
        bot = json.loads(reply.body)
        engine = bot.get("engine")
        if not bot.get("name") or not adjustable(engine) or bot.get("gateway") != engine:
            raise HTTPException(409, "This engine is not active")
        path = self.root / f"accepted-{slot}-{engine}.json"
        request = self.root / f"scan-{slot}.json"
        accepted = read(path)
        action = body.get("action")
        now = time.time()
        if action == "scan":
            host = read(self.root / "engines-status.json")
            if not host.get("can_sync") or now-host.get("seen",0)>45:
                raise HTTPException(409, "Start the updated Resonance helper to check settings")
            save(request, dict(slot=slot,engine=engine,id=secrets.token_hex(16),expires=int(now)+35))
        elif action not in (None, "accept"):
            raise HTTPException(400, "Unknown sync action")
        job = read(request)
        host = read(self.root / "engines-status.json")
        result = host.get("snapshots", {}).get(slot, {})
        valid = bool(job and job["engine"] == engine)
        ready = valid and result.get("id") == job["id"]
        pending = valid and not ready and job["expires"] > now
        settings = result.get("settings", {}) if ready else {}
        error = "Unable to read the engine. Check that it is running and retry." if valid and not pending and not settings else ""
        model = settings.get("model", "")
        candidates = [e for e in self.router.data["endpoints"] if e["enabled"] and model
                      and model != "genesis/genesis" and e["model"] in (model,model.partition("/")[2]) and e["model"]]
        match = None
        binding = self.router.data["bindings"].get(slot)
        if len(candidates)==1 and binding != candidates[0]["id"]:
            match = {k:candidates[0][k] for k in ("id","name")}
        changes = []
        if settings:
            changes = differences(engine, settings, accepted, bot["name"])
        # Bind consent to this scan, the exact diff, the current name and endpoint.
        revision = hashlib.sha256(json.dumps([job,changes,bot["name"],binding,candidates],sort_keys=True).encode()).hexdigest()
        if action == "accept":
            if not settings or job["expires"]+265 < now or body.get("revision")!=revision:
                raise HTTPException(409,"Settings changed or the review expired. Check again.")
            if body.get("bind") is True and not match:
                raise HTTPException(409,"No unique matching endpoint")
            if bot["busy"]:
                raise HTTPException(409,"Wait for this agent to finish")
            if settings.get("name") and settings["name"] not in (accepted.get("name"),bot["name"]):
                rename = await self.forward(slot,"sync-name",dict(name=settings["name"],previous=bot["name"],engine=engine))
                if rename.status_code != 200:
                    raise HTTPException(409,"Agent changed. Review again.")
            if body.get("bind") is True:
                self.router.bind(slot, match["id"])
                match = None
            save(path, settings)
            accepted, changes = settings, []
        return dict(slot=slot,engine=engine,pending=pending,error=error,settings=settings,
                    accepted=accepted,changes=changes,revision=revision,match=match)


def install(app, root, keys, forward, router):
    reviews = Reviews(root,keys,forward,router)

    @app.get("/api/sync")
    async def status(slot: str):
        async with reviews.lock:
            return await reviews.inspect(slot,{})

    @app.post("/api/sync")
    async def sync(req: Request):
        body = await req.json()
        async with reviews.lock:
            return await reviews.inspect(body.get("slot"),body)

    return reviews
