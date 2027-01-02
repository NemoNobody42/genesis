"""Owner-only internet preferences and typed requests to the local engine helper."""
import json
import secrets
import time
from types import SimpleNamespace
from fastapi import HTTPException, Request
import internet
import native_tools
from engines import adjustable, valid_controls


def install(app, root, keys, forward):
    def load(filename):
        path = root / filename
        return json.loads(path.read_text()) if path.exists() else {}

    # One Brave Search key for every agent without its own. It stays here: agents send the
    # words to look for, and this searches. So no agent can read it or give it away.
    keyfile = root / "search.json"

    def shared():
        return load(keyfile.name).get("key","")

    @app.get("/api/search-key")
    async def show_key():
        return dict(has_key=bool(shared()))

    @app.post("/api/search-key")
    async def set_key(body: dict):
        if body == {"test":True}:
            if not shared():
                raise HTTPException(409,"Save a key first")
            try:
                await internet.search("Resonance",shared())
            except Exception:
                raise HTTPException(502,"The test failed. Check the key and your internet connection.") from None
            return dict(result="Brave Search works with this key.")
        key = body.get("key")
        if set(body) != {"key"} or not isinstance(key,str) or len(key)>512 or any(not 33<=ord(c)<=126 for c in key):
            raise HTTPException(400,"Check the Brave Search key")
        if key:
            temp = keyfile.with_suffix(".new")
            with temp.open("w",encoding="utf-8") as stream:
                temp.chmod(0o600)
                json.dump(dict(key=key),stream)
            temp.replace(keyfile)
        else:
            keyfile.unlink(missing_ok=True)
        return await show_key()

    @app.post("/search/{slot}")
    async def search(slot: str, req: Request):
        given = req.headers.get("x-key","")
        if slot not in keys or not given.isascii() or not secrets.compare_digest(given,keys[slot]):
            raise HTTPException(403)
        key = shared()
        if not key:
            raise HTTPException(409,"No key")
        try:
            return dict(text=await internet.search((await req.json()).get("query"),key))
        except ValueError:
            raise HTTPException(400,"Check the search words") from None
        except RuntimeError:
            raise HTTPException(502,"Search failed") from None

    async def call(slot, action, body):
        if not isinstance(slot,str) or slot not in keys:
            raise HTTPException(400,"Choose an agent")
        response = await forward(slot, action, body)
        result = json.loads(response.body)
        if response.status_code != 200:
            raise HTTPException(response.status_code,result.get("detail","Agent unavailable"))
        return result

    def status(slot):
        job = load("engines.json")
        host = load("engines-status.json")
        now = time.time()
        online = host.get("can_control") is True and host.get("seen",0)>now-45
        pending = bool(job and job["id"] != host.get("done") and (
            job["expires"]>now or (online and host.get("job")==job["id"])))
        mine = job.get("slot")==slot and "controls" in job
        done = mine and host.get("done")==job["id"]
        return dict(online=online, pending=bool(mine and pending),
                    error=host.get("message","") if done and host.get("failed") else "",
                    native=host.get("native") if done and not host.get("failed") else None), pending

    async def controls(slot):
        """A Resonance agent answers for itself. The host helper answers for an engine."""
        own = await call(slot,"own-tools",{})
        if own.get("engine") != "genesis":
            return status(slot)[0]
        return dict(online=True,pending=False,error="",
                    native=dict(catalog=native_tools.catalog("genesis",own["tools"])))

    @app.get("/api/access")
    async def show_access(slot: str):
        web = await call(slot,"web-settings",{})
        return {**web,"shared_key":bool(shared()),**await controls(slot)}

    @app.post("/api/access")
    async def set_access(body: dict):
        slot = body.get("slot")
        if "test" in body:
            if body["test"] not in ("fetch","search"):
                raise HTTPException(400,"Choose a web tool")
            return await call(slot,"web-settings",dict(test=body["test"]))
        if "action" not in body:
            if set(body)-{"slot","fetch","search","key"} or not all(type(body.get(k)) is bool for k in ("fetch","search")):
                raise HTTPException(400,"Choose both internet permissions")
            web = await call(slot,"web-settings",{**{k:v for k,v in body.items() if k!="slot"},**({"shared":True} if shared() else {})})
            return {**web,"shared_key":bool(shared()),**await controls(slot)}
        action = body["action"]
        changes = body.get("changes",{})
        bot = await call(slot,"status",{})
        engine = bot.get("engine")
        if not valid_controls(action,changes,engine):
            raise HTTPException(400,"Check the engine settings")
        if engine == "genesis":
            if action == "apply":
                if set(changes) != {"tools"}:
                    raise HTTPException(400,"Check the tools")
                await call(slot,"own-tools",changes)
            return await show_access(slot)
        if not bot.get("name") or not adjustable(engine) or bot.get("gateway") != engine:
            raise HTTPException(409,"Open the active engine first")
        state, busy = status(slot)
        if not state["online"]:
            raise HTTPException(409,"Start the updated Resonance helper first")
        if busy or load("updater-status.json").get("busy"):
            raise HTTPException(409,"Another settings change is running")
        if bot.get("busy") and action=="apply":
            raise HTTPException(409,"Wait for the agent to finish first")
        job = dict(id=secrets.token_hex(16),slot=slot,engine=engine,controls=action,
                   changes=changes,expires=int(time.time())+120)
        path = root / "engines.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(job))
        temp.replace(path)
        return await show_access(slot)

    return SimpleNamespace(show=show_access, change=set_access, shared=shared)
