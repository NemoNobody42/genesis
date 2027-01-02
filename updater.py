"""Looks for new Resonance releases. It can ask the host helper to install one, never do it itself.

Modeled on Noesis: the first check runs a minute after starting, then every few
hours. A failed check is recorded and never disturbs anything else.
"""

import asyncio
import json
import time
import uuid

import httpx
from fastapi import HTTPException

from update_host import REPO, VERSION, asset, version

HOURS = 6
MOST = 168
PAGE = f"https://github.com/{REPO}/releases"


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data), encoding="utf8")
    temp.replace(path)


async def latest():
    try:
        # GitHub sends askers on when a repository has a new name. What is installed is still checked by its signature.
        async with httpx.AsyncClient(timeout=15, trust_env=False, follow_redirects=True) as client:
            response = await client.get(
                f"https://api.github.com/repos/{REPO}/releases/latest",
                headers={"Accept": "application/vnd.github+json"},
            )
            if response.status_code == 404:
                (await client.get(f"https://api.github.com/repos/{REPO}")).raise_for_status()
                return {"empty": True, "checked": int(time.time())}
            response.raise_for_status()
            data = response.json()
        tag = data["tag_name"]
        release = tag.removeprefix("v")
        version(release)
        if data["draft"] or data["prerelease"]:
            raise ValueError
        files = {a["name"] for a in data["assets"] if a["state"] == "uploaded"}
        name = asset(release)
        return {
            "tag": tag,
            "version": release,
            "notes": str(data.get("body") or "")[:6000],
            "packaged": {name, name + ".sig"} <= files,
            "checked": int(time.time()),
        }
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
        raise HTTPException(502, "Could not reach GitHub or read its latest release. Try again later.") from None


class Updates:
    def __init__(self, path, working):
        self.path, self.working = path, working
        self.lock = asyncio.Lock()
        self.task = None

    def data(self):
        return load(self.path)

    def change(self, **values):
        save(self.path, {**self.data(), **values})

    def state(self):
        data, host = self.data(), load(self.path.with_name("updater-status.json"))
        release, job = data.get("release") or {}, data.get("job") or {}
        online = host.get("seen", 0) > time.time() - 90
        newer = version(release.get("version", VERSION)) > version(VERSION)
        pending = bool(job and job["expires"] > time.time() and job["id"] != host.get("done"))
        fresh = pending and not host.get("busy")  # what the helper last said is about an earlier update
        if not online:
            blocked = "The Resonance helper is not running. Run Start Resonance, or python3 engine_host.py start on Linux."
        elif host.get("blocked", True):
            blocked = host.get("blocked") or "Restart the Resonance helper first."
        else:
            blocked = "" if release.get("packaged") else "This release is not signed, so download and install it by hand."
        return dict(
            installed=VERSION, page=PAGE, hours=data.get("hours", HOURS), release=release, newer=newer,
            problem=data.get("problem", ""), notice=newer and data.get("later") != release.get("version"),
            blocked=blocked, busy=pending or bool(online and host.get("busy")),
            message="Starting the update" if fresh else host.get("message", "") if job else "",
            failed=bool(job and not fresh and host.get("failed")),
        )

    async def check(self, fresh=0):
        """Ask GitHub, unless that was done less than `fresh` seconds ago."""
        async with self.lock:
            if self.data().get("tried", 0) > time.time() - fresh:
                return self.state()
            try:
                result = await latest()
            except HTTPException as exc:
                self.change(tried=int(time.time()), problem=exc.detail)
                raise
            self.change(tried=int(time.time()), problem="", release=result)
            return self.state()

    async def install(self, tag):
        state = await self.check()
        if tag != state["release"].get("tag"):
            raise HTTPException(409, "A different version is out now. Read its notes, then install.")
        if state["busy"]:
            raise HTTPException(409, "An update is already on its way.")
        if not state["newer"]:
            raise HTTPException(409, "This version is already installed.")
        if state["blocked"]:
            raise HTTPException(409, state["blocked"])
        if await self.working():
            raise HTTPException(409, "An agent is working. Wait for it or stop it, then install.")
        self.change(job=dict(id=uuid.uuid4().hex, tag=tag, expires=int(time.time()) + 300))
        return self.state()

    async def report(self):
        """What the overseer may know. It can look, and only the owner can install."""
        problem = ""
        try:
            state = await self.check(fresh=300)
        except HTTPException as exc:
            state, problem = self.state(), exc.detail
        release = state["release"]
        problem = problem or state["problem"]
        return dict(
            installed=state["installed"], update_available=state["newer"],
            latest=release.get("version") or ("nothing released yet" if release.get("empty") else "unknown"),
            checked=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(release["checked"])) if release else "never",
            automatic_check=f"every {state['hours']} hours" if state["hours"] else "off",
            **({"problem": problem} if problem else {}),
            **({"release_notes": release["notes"][:3000]} if state["newer"] else {}),
            next_step="Only the owner can install it, in Settings, under Software updates." if state["newer"] else "None",
        )

    async def due(self):
        data = self.data()
        hours = data.get("hours", HOURS)
        if hours and data.get("tried", 0) + hours * 3600 <= time.time():
            try:
                await self.check()
            except HTTPException:
                pass  # recorded, and tried again next time

    def wake(self):
        async def loop():
            while True:
                await asyncio.sleep(60)
                try:
                    await self.due()
                except Exception as exc:
                    print("Update check failed:", type(exc).__name__, flush=True)

        self.task = asyncio.create_task(loop())


def install(app, path, working):
    updates = Updates(path, working)

    @app.get("/api/updates")
    async def status():
        return updates.state()

    @app.post("/api/updates")
    async def change(body: dict):
        action = body.get("action")
        if action == "check":
            return await updates.check()
        if action == "install":
            return await updates.install(body.get("tag"))
        if action == "hours":
            hours = body.get("hours")
            if type(hours) is not int or not 0 <= hours <= MOST:
                raise HTTPException(400, f"Choose 1 to {MOST} hours, or 0 to turn automatic checks off.")
            updates.change(hours=hours)
        elif action == "later":
            updates.change(later=updates.state()["release"].get("version"))
        else:
            raise HTTPException(400, "Unknown action.")
        return updates.state()

    return updates
