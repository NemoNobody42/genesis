"""Agent engines the owner can install, and the console side of installing one.

To add an engine: write a <name>_setup.py with IMAGE and service(network, token,
model_url, model, model_key), then add an entry here. The host helper only ever
installs what is listed here. The console cannot name an image or a command.
"""

import hashlib
import json
import re
import secrets
import time
from types import SimpleNamespace

import native_tools

# "panel" is an engine's own settings page. One without it has no settings to read or change here.
# "maker" is where such an engine thinks, and "account" is what the owner signs in to.
# "ours" means it runs in Resonance's own image, so there is none to download.
CATALOG = {
    "openclaw": dict(
        title="OpenClaw",
        module="openclaw_setup",
        port=18789,
        panel=18789,
        start="/settings/agents",
        origin="http://genesis.internal",  # must match openclaw_setup.ORIGIN
        model="openclaw/default",
        size="2.7 GB",
        about="Personal assistant with its own sessions and memory.",
    ),
    "hermes": dict(
        title="Hermes",
        module="hermes_setup",
        port=8642,
        panel=9119,
        start="/config",
        model="hermes-agent",
        size="5.9 GB",
        about="Nous Research agent that keeps its own notes between chats.",
    ),
    "antigravity": dict(
        title="Antigravity",
        module="antigravity_setup",
        port=8000,
        ours=True,
        model="antigravity",
        size="130 MB",
        maker="Google",
        account="Google",
        about="Google's agent, on your own Google account or AI plan. You sign in on Google's page after it is installed. Messages to it go to Google.",
    ),
}
# Slots used by AGENTS=1 before engines could be installed per agent.
# Kokoro-FastAPI v0.11.1, without need of a graphics card.
KOKORO = "ghcr.io/remsky/kokoro-fastapi-cpu@sha256:1a439534670f1a86004981f1618a5fe6b407e53d16eb7b684bb6826c1ccc1a89"
MAX_SLOTS = 20  # through the app. Edit SLOTS in .env for up to 32.
LEGACY = {"1": "openclaw", "2": "hermes"}


def access(engine, token):
    """Headers that prove to an engine that Resonance is calling."""
    if engine == "openclaw":
        return {
            "x-occ-browser-key": token,
            "x-occ-identity": "oce:v1:" + hashlib.sha256(b"genesis").hexdigest(),
            "x-openclaw-scopes": "operator.admin",
            # OpenClaw needs a client address that is not its own host.
            "x-forwarded-for": "203.0.113.1",
        }
    return {"authorization": "Bearer " + token}


def names(slot, engine):
    """Compose service, volume and key name. Older installs keep their data."""
    return engine if LEGACY.get(slot) == engine else f"{engine}-{slot}"


def adjustable(engine):
    """Whether this engine has settings that Resonance can read and change."""
    return "panel" in CATALOG.get(engine, {})


def assignments(saved, count, legacy):
    """Which engine each slot has. An empty value means it was removed."""
    chosen = {**(LEGACY if legacy else {}), **saved}
    return {
        slot: engine
        for slot, engine in sorted(chosen.items())
        if engine in CATALOG and re.fullmatch(r"\d{1,2}", slot) and int(slot) < count
    }


def valid_controls(action, changes, engine):
    if engine in CATALOG and not adjustable(engine):
        return False
    if action == "read":
        return changes == {}
    if action != "apply" or not isinstance(changes,dict) or not changes:
        return False
    for key,value in changes.items():
        if key == "tools":
            if not native_tools.valid(value, engine):
                return False
        elif key in ("web_fetch","web_search","web","browser"):
            if type(value) is not bool:
                return False
        elif key == "temperature":
            if type(value) not in (int,float) or not 0 <= value <= 2:
                return False
        elif key == "max_tokens":
            if type(value) is not int or not 128 <= value <= 32768:
                return False
        else:
            return False
    return True


def _settings(*job):
    from engine_config import valid_settings  # it needs this module's list first

    return valid_settings(*job)


def valid_job(job, count, now):
    return (
        isinstance(job, dict)
        and isinstance(job.get("id"), str)
        and re.fullmatch("[a-f0-9]{32}", job["id"]) is not None
        and isinstance(job.get("slot"), str)
        and re.fullmatch(r"0|[1-9]\d?", job["slot"]) is not None
        and int(job["slot"]) < count
        and (not {"controls", "sync", "settings", "adopt"} & set(job) or adjustable(job.get("engine")))
        and ("controls" not in job or ("sync" not in job and job.get("engine") in CATALOG
             and valid_controls(job["controls"],job.get("changes"),job["engine"])))
        and ("sync" not in job or (job["sync"] is True and job.get("engine") in CATALOG))
        and ("settings" not in job or (set(job) == {"id", "slot", "engine", "settings", "changes", "expires"}
             and _settings(job["settings"], job["changes"], job["engine"])))
        and ("adopt" not in job or ("sync" not in job and "controls" not in job and job.get("engine") in CATALOG
             and isinstance(job["adopt"],str) and re.fullmatch("[a-f0-9]{32}",job["adopt"]) is not None))
        and ("wipe" not in job or set(job) == {"id", "slot", "engine", "wipe", "expires"}
             and job["wipe"] is True and job["engine"] == "")
        and (job.get("engine") == "" or job.get("engine") in CATALOG)
        and type(job.get("expires")) is int
        and now < job["expires"] <= now + 310
    )


def valid_find(job, count, now):
    """A request to look for agents already on this computer. It names no place to look."""
    return (
        isinstance(job, dict)
        and set(job) == {"id", "find", "expires"}
        and isinstance(job["id"], str)
        and re.fullmatch("[a-f0-9]{32}", job["id"]) is not None
        and job["find"] is True
        and type(job["expires"]) is int
        and now < job["expires"] <= now + 310
    )


def valid_browser(job, count, now):
    """A request to add the agents' browser or the Kokoro voices, renew them or take them away."""
    what = "kokoro" if isinstance(job, dict) and "kokoro" in job else "browser"
    return (
        isinstance(job, dict)
        and set(job) == {"id", what, "expires"}
        and isinstance(job["id"], str)
        and re.fullmatch("[a-f0-9]{32}", job["id"]) is not None
        and type(job[what]) is bool
        and type(job["expires"]) is int
        and now < job["expires"] <= now + 310
    )


def valid_slots(job, count, now):
    """A request for more agent slots. Slots are never removed this way."""
    return (
        isinstance(job, dict)
        and set(job) == {"id", "slots", "expires"}
        and isinstance(job["id"], str)
        and re.fullmatch("[a-f0-9]{32}", job["id"]) is not None
        and type(job["slots"]) is int
        and count < job["slots"] <= MAX_SLOTS
        and type(job["expires"]) is int
        and now < job["expires"] <= now + 310
    )


def install(app, path, keys, forward, team):
    from fastapi import HTTPException

    def read(name):
        file = path.with_name(name)
        return json.loads(file.read_text(encoding="utf8")) if file.exists() else {}

    def state():
        now = time.time()
        job, host = read(path.name), read("engines-status.json")
        online = host.get("seen", 0) > now - 45
        pending = bool(job) and job["id"] != host.get("done")
        # The helper marks a job as its own before starting, then keeps reporting.
        working = pending and online and host.get("job") == job["id"]
        return dict(
            catalog=[
                dict(id=k, panel="panel" in v, **{f: v[f] for f in ("title", "size", "about", "maker", "account") if f in v})
                for k, v in CATALOG.items()
            ],
            online=online,
            can_sync=online and host.get("can_sync") is True,
            can_adopt=online and host.get("can_adopt") is True,
            can_wipe=online and host.get("can_wipe") is True,
            can_configure=online and host.get("can_configure") is True,
            wiping=job.get("wipe") is True,
            max_slots=MAX_SLOTS,
            slots=job.get("slots"),
            pending=working or (pending and online and job["expires"] > now),
            slot=job.get("slot"),
            browser=job.get("browser"),
            kokoro=job.get("kokoro"),
            engine=job.get("engine"),
            message=host.get("message", "") if host.get("job") == job.get("id") else "",
            failed=bool(job)
            and host.get("done") == job["id"]
            and host.get("failed") is True,
        )

    def file(job):
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(job), encoding="utf8")
        temp.replace(path)

    @app.get("/api/engines")
    async def engines():
        return state()

    @app.post("/api/engines")
    async def choose(body: dict):
        if "slots" in body:
            now = state()
            if now["pending"]:
                raise HTTPException(409, "Another change is still being made")
            if not now["online"]:
                raise HTTPException(
                    409, "The Resonance helper is not running on this computer"
                )
            job = dict(
                id=secrets.token_hex(16),
                slots=body["slots"],
                expires=int(time.time()) + 300,
            )
            if not valid_slots(job, len(keys), time.time()):
                raise HTTPException(400, f"Choose up to {MAX_SLOTS} agents")
            file(job)
            return state()
        slot, engine = body.get("slot"), body.get("engine")
        remove = body.get("remove") is True
        if (
            not isinstance(slot, str)
            or slot not in keys
            or engine not in ("genesis", *CATALOG)
        ):
            raise HTTPException(400, "Choose an agent and an engine")
        reply = await forward(slot, "status", {})
        bot = json.loads(reply.body)
        if reply.status_code != 200 or not bot.get("name"):
            raise HTTPException(409, "This agent is not available")
        now = state()
        if now["pending"]:
            raise HTTPException(409, "Another engine is being installed")
        if body.get("sync") is True:
            if remove or not adjustable(engine) or engine != bot.get("gateway") or engine != bot.get("engine"):
                raise HTTPException(409, "Choose the active engine for this agent")
            if not now["can_sync"]:
                raise HTTPException(409, "Start the updated Resonance helper first")
            if bot["busy"] or read("updater-status.json").get("busy"):
                raise HTTPException(409, "Wait for current work to finish")
            file(dict(id=secrets.token_hex(16), slot=slot, engine=engine,
                      sync=True, expires=int(time.time()) + 300))
            return state()
        if remove:
            if bot["engine"] != "genesis" or not bot["gateway"]:
                raise HTTPException(409, "Switch this agent to Resonance first")
        elif engine == bot["engine"]:
            return now
        elif engine != "genesis" and team.overseer == slot:
            raise HTTPException(
                409, "The overseer must run on Resonance or at an address of its own. Choose another overseer first."
            )
        install_first = remove or engine not in ("genesis", bot["gateway"])
        if install_first:
            if not now["online"]:
                raise HTTPException(
                    409, "The Resonance helper is not running on this computer"
                )
            if bot["busy"]:
                raise HTTPException(409, "Wait for the current task to finish")
            if read("updater-status.json").get("busy"):
                raise HTTPException(409, "Wait for the Resonance update to finish")
        if not remove:
            result = await forward(
                slot, "engine", dict(engine=engine, later=install_first)
            )
            if result.status_code != 200:
                raise HTTPException(
                    result.status_code,
                    json.loads(result.body).get("detail", "Could not switch"),
                )
            if team.machines:  # the agent at an address is no longer this one
                team.machines.revoke(slot)
        if install_first:
            file(
                dict(
                    id=secrets.token_hex(16),
                    slot=slot,
                    engine="" if remove else engine,
                    expires=int(time.time()) + 300,
                )
            )
        return state()

    def ask(**job):
        """Requests from guided setup and the overseer: find agents, copy one's notes, or read and change settings."""
        now = state()
        if not now["can_adopt"]:
            raise HTTPException(409, "The Resonance helper is not running on this computer")
        if now["pending"] or read("updater-status.json").get("busy"):
            raise HTTPException(409, "Another change is still being made")
        job = dict(id=secrets.token_hex(16), expires=int(time.time()) + 300, **job)
        if not (valid_find if "find" in job else valid_browser if "browser" in job or "kokoro" in job else valid_job)(job, len(keys), time.time()):
            raise HTTPException(400, "Choose an agent that was found")
        file(job)
        return job["id"]

    def found():
        """What the last search saw, or None if it is not done or was a while ago."""
        rows = read("engines-status.json").get("found")
        return rows if isinstance(rows, list) else None

    def report():
        return read("engines-status.json")

    async def can_delete(slot):
        """An agent's engine and notes go with it, so check that they can before anything does."""
        now = state()
        if now["pending"]:
            raise HTTPException(409, "Another change is still being made. Try again in a minute.")
        bot = json.loads((await forward(slot, "status", {})).body)
        if bot.get("gateway") and not now["can_wipe"]:
            raise HTTPException(
                409, "Start the Resonance helper first, so this agent's engine and its notes are removed too"
            )
        if bot.get("gateway") and read("updater-status.json").get("busy"):
            raise HTTPException(409, "Wait for the Resonance update to finish")

    def wipe(slot):
        """The next agent in this slot must not find the last one's notes, from any engine it used."""
        if state()["can_wipe"]:
            file(dict(id=secrets.token_hex(16), slot=slot, engine="", wipe=True,
                      expires=int(time.time()) + 300))

    return SimpleNamespace(state=state, choose=choose, ask=ask, found=found, report=report, can_delete=can_delete, wipe=wipe)
