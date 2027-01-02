"""Warnings before something breaks: a nearly full disk, too little memory, backups that fail.

Modeled on Noesis. The host helper measures once a minute. A warning is told once when it starts and not again within
six hours, so a reading that hovers at the line does not become a stream.
"""

import asyncio
import time

# The helper imports this on a computer that has nothing but Python, so the console's parts are imported where they are used.
GB = 2**30
LASTS = 300  # seconds that memory must be short. A moment does not matter
QUIET = 6 * 3600


def measure(folder):
    """On the host: the disk Resonance and its containers are on, and memory."""
    import shutil
    from pathlib import Path

    import host_usage

    spaces = []
    for path in {str(folder)} if host_usage.WINDOWS else {str(folder), "/var/lib"}:
        try:
            space = shutil.disk_usage(path)
            spaces.append(dict(name=Path(path).anchor.rstrip("\\") if host_usage.WINDOWS else "disk", free=space.free, total=space.total))
        except OSError:
            continue
    used, total = host_usage.memory()
    return dict(t=int(time.time()), disk=min(spaces, key=lambda s: s["free"], default=None), memory=dict(free=total - used, total=total))


def room(n):
    return f"{n / GB:.1f} GB" if n < 10 * GB else f"{n / GB:.0f} GB"


def judge(seen, backup):
    """What is wrong now: key, how bad, title and what to do."""
    found, disk, memory = {}, seen.get("disk"), seen.get("memory")
    if disk:
        name = "The disk" if disk["name"] == "disk" else "Disk " + disk["name"]
        left = f"{room(disk['free'])} of {room(disk['total'])} is free. "
        if disk["free"] < min(5 * GB, disk["total"] * 0.03):
            found["disk"] = (2, name + " is almost full", left + "Agents will soon be unable to save anything. Free some space now.")
        elif disk["free"] < min(20 * GB, disk["total"] * 0.1):
            found["disk"] = (1, name + " is getting full", left + "Resonance keeps its chats and memory there.")
    if memory and memory["free"] < min(GB, memory["total"] * 0.06):
        found["memory"] = (1, "This computer is short of memory", f"{room(memory['free'])} of {room(memory['total'])} is free. Agents get slow or stop. Close programs you do not need, or pause an agent.")
    if backup["failed"] and not backup["step"]:
        found["backup"] = (1, "The last backup did not work", backup["message"])
    return found


class Vitals:
    def __init__(self, path, backup, tell):
        from updater import load

        self.path, self.backup, self.tell, self.short, self.task = path, backup, tell, None, None
        self.active = load(path)

    async def look(self):
        from updater import load, save

        host, now = load(self.path.with_name("engines-status.json")), time.time()
        seen = host.get("vitals") or {}
        fresh = seen.get("t", 0) > now - 300
        found = judge(seen if fresh else {}, self.backup())
        if "memory" in found:
            self.short = self.short or now
            if now - self.short < LASTS:
                found.pop("memory")
        elif fresh:
            self.short = None
        news = []
        for key, (bad, title, text) in found.items():
            was = self.active.get(key) or {}
            worse = not was.get("on") or bad > was.get("bad", 0)
            loud = bad > was.get("said", 0) or now - was.get("told", 0) > QUIET
            self.active[key] = dict(on=True, bad=bad, title=title, text=text, since=was["since"] if was.get("on") else int(now),
                told=int(now) if worse and loud else was.get("told", 0), said=bad if worse and loud else was.get("said", 0), hidden=bool(was.get("hidden")) and not (worse and loud))
            if worse and loud:
                news.append((title, text))
        for key, was in self.active.items():
            if key not in found and was.get("on") and (fresh or key == "backup"):
                was.update(on=False, bad=0)
        save(self.path, self.active)
        for title, text in news:
            await self.tell("warning", title, text, "")

    def list(self):
        return [dict(id=k, title=w["title"], text=w["text"], since=w["since"], bad=w["bad"]) for k, w in self.active.items() if w["on"] and not w["hidden"]]

    def wake(self):
        async def loop():
            while True:
                await asyncio.sleep(60)
                try:
                    await self.look()
                except Exception as exc:
                    print("Checking this computer failed:", type(exc).__name__, flush=True)

        self.task = asyncio.create_task(loop())


def install(app, path, backup, tell):
    from fastapi import HTTPException

    from updater import save

    vitals = Vitals(path, backup, tell)

    @app.get("/api/warnings")
    async def read():
        return vitals.list()

    @app.post("/api/warnings")
    async def hide(body: dict):
        was = vitals.active.get(body.get("hide"))
        if not was:
            raise HTTPException(404, "This warning is over.")
        was["hidden"] = True
        save(path, vitals.active)
        return vitals.list()

    return vitals
