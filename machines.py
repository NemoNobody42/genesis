"""Agents that do not run here: on a paired machine, or at an address of their own.

Permissions, approvals, connection keys and the chat stay with the agent's worker on this
computer. Only the conversation goes out. A machine calls in with its own key and asks for
work. Resonance can only name an agent the machine offered, never a program or a file, and
each agent on it gets a key that reaches that one agent's model route and tools.
"""

import asyncio
import collections
import contextlib
import hashlib
import io
import json
import re
import secrets
import time
import zipfile
from functools import lru_cache
from pathlib import Path

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response

import context
import firewall
import hangup
import integrations
import speak
from usage import plain

ROOT = Path(__file__).resolve().parent
PARTS = ("speak.py", "host_usage.py", "engines.py", "native_tools.py", "openclaw_setup.py", "hermes_setup.py")
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE, LATE, POLL = 600, 55, 20  # seconds a code lasts, until a silent machine is offline, and one wait for work
WAIT = 900  # seconds an approval waits
MACHINES = ADDRESSES = 20
NOTES = {
    "engine": "Runs in Docker on that machine, sealed off from its files.",
    "acp": "Runs directly on that machine and uses the model and account set up in it, often in the cloud. It can ask you before it acts, but follows its own rules.",
    "chat": "Works by itself, with its own tools. With a tools key it can also use the connections you give it, and be the overseer.",
    "a2a": "Works by itself, by its own rules. With a tools key it can also use the connections you give it, and be the overseer.",
}


@lru_cache(1)
def bundle():
    """The connector as one runnable file, always the same for the same version."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("connector.py", *PARTS):
            info = zipfile.ZipInfo("__main__.py" if name == "connector.py" else name)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, (ROOT / name).read_bytes().replace(b"\r\n", b"\n"))
    return out.getvalue()


def digest(text):
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


def same(given, kept):
    return isinstance(given, str) and given.isascii() and secrets.compare_digest(digest(given), kept)


def words(value, most):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > most or not value.isprintable():
        raise ValueError
    return value.strip()


def number(value):
    return value if type(value) in (int, float) and 0 <= value < 2**60 else 0


class Machines:
    def __init__(self, path, keys, forward, team):
        self.path, self.keys, self.forward, self.team = path, keys, forward, team
        saved = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
        self.data = {k: saved.get(k, {}) for k in ("machines", "addresses", "bound", "drops", "trust")}
        self.data["address"] = saved.get("address", "")
        self.live = {}  # machine: when it was last here, what it offers, how busy it is
        self.queue = collections.defaultdict(list)
        self.bell = collections.defaultdict(asyncio.Event)
        self.jobs, self.permits, self.code, self.tries = {}, {}, None, collections.deque()
        self.spent = lambda *_: None  # where usage is counted, see server.py
        self.sessions, self.sent = {}, collections.defaultdict(dict)
        for slot, b in list(self.data["bound"].items()):
            if not b.get("ready", True):  # Resonance stopped while it was being set up
                self.clear(slot)

    def save(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data), encoding="utf8")
        temp.chmod(0o600)
        temp.replace(self.path)

    # What there is

    def online(self, machine):
        return self.live.get(machine, {}).get("seen", 0) > time.time() - LATE

    def offers(self):
        """Every agent the owner can pick, with one fixed name each."""
        rows = []
        for mid, m in self.data["machines"].items():
            for a in self.live.get(mid, {}).get("agents") or m.get("agents", []):
                rows.append(dict(ref=f"{mid}:{a['id']}", title=a["title"], where=m["name"], kind=a["kind"], boxed=a["boxed"],
                                 size=a.get("size", ""), online=self.online(mid), about=NOTES[a["kind"]]))
        for aid, a in self.data["addresses"].items():
            rows.append(dict(ref=f"at:{aid}", title=a["name"], where=a["url"], kind=a["kind"], boxed=False, size="", online=True, about=NOTES[a["kind"]]))
        return rows

    def offer(self, ref):
        return next((o for o in self.offers() if o["ref"] == ref), None)

    def about(self, slot):
        """What an agent's page shows about where it runs."""
        b = self.data["bound"].get(slot)
        if not b:
            return None
        machine, _, _ = b["ref"].partition(":")
        gone = machine != "at" and machine not in self.data["machines"]
        return dict(ref=b["ref"], title=b["title"], where=b["where"], kind=b["kind"], gone=gone, ready=b.get("ready", True),
                    online=machine == "at" or self.online(machine), permits=self.waiting(slot), made=b.get("tools", {}).get("made"))

    def addressed(self, slot):
        """Whether this agent answers at an address of its own, which can lead the others. Programs on paired machines cannot."""
        mid, _, ident = self.data["bound"].get(slot, {}).get("ref", "").partition(":")
        return mid == "at" and ident in self.data["addresses"]

    def tools_key(self, slot):
        """A new key to this agent's own tools. Only its hash is kept, and it replaces the one before."""
        if not self.addressed(slot):
            raise HTTPException(409, "Only an agent at an address needs a tools key")
        key = secrets.token_hex(32)
        self.data["bound"][slot]["tools"] = dict(hash=digest(key), made=int(time.time()))
        self.save()
        return dict(key=key, address=self.data["address"] or self.shared())

    def revoke(self, slot):
        if self.data["bound"].get(slot, {}).pop("tools", None):
            self.save()

    def waiting(self, slot):
        return [{k: p[k] for k in ("id", "title", "kind", "details", "expires", "why")} for p in self.permits.values() if p["slot"] == slot]

    def view(self):
        now = digest(bundle())
        rows = []
        for mid, m in self.data["machines"].items():
            live = self.live.get(mid, {})
            rows.append(dict(id=mid, name=m["name"], system=m["system"], paired=m["paired"], seen=live.get("seen") or m.get("seen"), online=self.online(mid),
                             usage=live.get("usage"), behind=bool(live.get("version")) and live["version"] != now,
                             offers=[o for o in self.offers() if o["ref"].startswith(mid + ":")],
                             agents=[s for s, b in self.data["bound"].items() if b["ref"].startswith(mid + ":")]))
        return dict(machines=rows, address=self.data["address"] or self.shared(), note=self.note(),
                    addresses=[dict(id=k, **{f: a.get(f, "") for f in ("name", "kind", "url", "model", "header")}, has_key=bool(a["token"]),
                                    agents=[s for s, b in self.data["bound"].items() if b["ref"] == "at:" + k]) for k, a in self.data["addresses"].items()],
                    offers=self.offers())

    def shared(self):
        """What the host helper found. Only a suggestion for the owner."""
        with contextlib.suppress(OSError, ValueError, AttributeError):
            found = json.loads(self.path.with_name("engines-status.json").read_text(encoding="utf8")).get("address")
            return found if isinstance(found, str) and re.fullmatch(r"https://[a-z0-9.:-]{1,200}", found) else ""
        return ""

    def note(self):
        return next((j["note"] for j in self.jobs.values() if j["kind"] == "setup"), "")

    # Machines calling in

    def who(self, req):
        given = req.headers.get("authorization", "").removeprefix("Bearer ")
        mid = next((k for k, m in self.data["machines"].items() if same(given, m["token"])), None)
        if not mid:
            raise HTTPException(401)
        return mid

    def pair(self, body):
        now = time.time()
        while self.tries and self.tries[0] < now - 60:
            self.tries.popleft()
        if len(self.tries) >= 10:
            raise HTTPException(429, "Too many tries. Wait a minute.")
        self.tries.append(now)
        given = re.sub("[^A-Z0-9]", "", str(body.get("code", "")).upper())
        code = self.code
        if not code or code["expires"] < now or code["left"] < 1 or not same(given, code["hash"]):
            if code:
                code["left"] -= 1
            raise HTTPException(403, "The code is wrong or no longer valid. Make a new one in Resonance.")
        if len(self.data["machines"]) >= MACHINES:
            raise HTTPException(409, f"Resonance takes up to {MACHINES} machines.")
        name, system = words(body.get("name"), 48), words(body.get("system"), 80)
        self.code = None
        taken = {m["name"].casefold() for m in self.data["machines"].values()}
        name = next(n for n in (name, *(f"{name[:44]} {i}" for i in range(2, 99))) if n.casefold() not in taken)
        mid, token = secrets.token_hex(6), secrets.token_hex(32)
        self.data["machines"][mid] = dict(name=name, system=system, token=digest(token), paired=int(now), agents=[])
        self.save()
        return dict(token=token)

    def offered(self, rows):
        """A machine's own list, in the few fields that are used."""
        out = []
        for a in rows[:60] if isinstance(rows, list) else []:
            with contextlib.suppress(ValueError, KeyError, TypeError):
                if re.fullmatch(r"[\w][\w .-]{0,47}", a["id"]) and a["kind"] in NOTES:
                    out.append(dict(id=a["id"], title=words(a["title"], 48), kind=a["kind"], boxed=a["kind"] == "engine", size=str(a.get("size", ""))[:20]))
        return out

    def measured(self, u):
        with contextlib.suppress(KeyError, TypeError, AttributeError):
            pair = lambda d: dict(used=number(d["used"]), total=number(d["total"]))
            return dict(cpu=number(u["cpu"]), cores=number(u["cores"]), memory=pair(u["memory"]), disks=[dict(name=str(d["name"])[:60], **pair(d)) for d in u["disks"][:6]])
        return None

    async def poll(self, mid, body, gone):
        was = self.online(mid)
        agents = self.offered(body.get("agents"))
        self.live[mid] = dict(seen=time.time(), agents=agents, usage=self.measured(body.get("usage")), version=str(body.get("version", ""))[:64])
        m = self.data["machines"][mid]
        if m["agents"] != agents or not was:
            m.update(agents=agents, seen=int(time.time()))
            self.save()
        got = body.get("got") if isinstance(body.get("got"), list) else []
        self.queue[mid] = [j for j in self.queue[mid] if j["id"] not in got]
        # A task it took, but no longer works on, was lost when its connector restarted.
        running = body.get("running")
        for job in list(self.jobs.values()) if isinstance(running, list) else []:
            if job["machine"] == mid:
                if job["id"] in got:
                    job["taken"] = True
                elif job.get("taken") and job["id"] not in running:
                    self.end(job, wrong=f"The connector on {m['name']} restarted before it finished. Steps it had already completed are not undone.")
        end = time.monotonic() + POLL
        while True:
            self.bell[mid].clear()
            work = self.queue[mid] + self.data["drops"].get(mid, [])
            # What was sent is sent again until the machine says it has it. It does each once.
            sent = self.sent[mid]
            new = [j for j in work if sent.get(j["id"], 0) < time.time() - 10]
            if new or time.monotonic() > end or await gone():
                self.sent[mid] = {**{j["id"]: sent[j["id"]] for j in work if j["id"] in sent}, **{j["id"]: time.time() for j in new}}
                return dict(jobs=new)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.bell[mid].wait(), 2)
            if mid not in self.data["machines"]:
                raise HTTPException(401)
            self.live[mid]["seen"] = time.time()

    def give(self, mid, job):
        self.queue[mid].append(job)
        self.bell[mid].set()

    def event(self, mid, body):
        ident = body.get("job")
        drops = self.data["drops"].get(mid, [])
        if any(d["id"] == ident for d in drops):
            if body.get("done") is True:
                self.data["drops"][mid] = [d for d in drops if d["id"] != ident]
                self.save()
            return True
        job = self.jobs.get(ident)
        if not job or job["machine"] != mid:
            raise HTTPException(404)
        if body.get("done") is True:
            self.end(job, text=firewall.clean(str(body.get("text", "")))[0][:speak.SAID])
        elif "failed" in body:
            self.end(job, wrong=firewall.clean(str(body["failed"]))[0][:400])
        elif isinstance(body.get("step"), dict):
            if len(job["steps"]) < 200:
                job["steps"].append(dict(title=firewall.clean(str(body["step"].get("title")))[0][:160], ok=body["step"].get("ok") is True))
        elif isinstance(body.get("permit"), dict) and job["kind"] == "ask":
            p = body["permit"]
            if len(self.permits) < 50 and re.fullmatch("[a-f0-9]{16}", str(p.get("id"))):
                self.hold(p["id"], ident, job["slot"], p)
        elif isinstance(body.get("note"), str):
            job["note"] = body["note"][:160]
        return True

    def hold(self, ident, job, slot, p):
        """A step that waits for the owner."""
        details = firewall.clean(str(p.get("details", "")))[0]
        self.permits[ident] = row = dict(id=ident, job=job, slot=slot, title=firewall.clean(str(p.get("title")))[0][:300], kind=str(p.get("kind", ""))[:40],
            details=details[:12000] + (f"\n… {len(details) - 12000:,} more characters are not shown" if len(details) > 12000 else ""),
            why="it " + signs[0] if (signs := firewall.scan(details)) else "", expires=int(time.time()) + WAIT)
        return row

    async def permit(self, slot, p, gone):
        """The same for an engine on this computer that asks through its worker. Waits for the answer."""
        if len(self.permits) >= 50:
            return dict(allow=False)
        ident = secrets.token_hex(8)
        row = self.hold(ident, None, slot, p)
        trust = self.data["trust"].get(slot)
        # A step that looks like a trick is asked about whatever the owner chose.
        if not row["why"] and (trust == "all" or trust == "looks" and p.get("looks") is True):
            del self.permits[ident]
            return dict(allow=True, preset=True)
        answer = row["answer"] = asyncio.get_running_loop().create_future()
        try:
            while not (await asyncio.wait([answer], timeout=1))[0]:
                if row["expires"] < time.time() or await gone():
                    return dict(allow=False)
            return dict(allow=answer.result())
        finally:
            self.permits.pop(ident, None)

    def end(self, job, text=None, wrong=None):
        if not job["future"].done():
            job["future"].set_result((text, wrong))

    def decide(self, ident, allow):
        p = self.permits.pop(ident, None)
        if not p:
            raise HTTPException(404, "This request is no longer waiting")
        if "answer" in p:
            p["answer"].set_result(allow)
        job = self.jobs.get(p["job"])
        if job:
            self.give(job["machine"], dict(id=secrets.token_hex(8), kind="permit", permit=ident, allow=allow))
        return p["slot"]

    async def job(self, mid, kind, slot, limit, gone=None, **body):
        """Have a machine do something, and wait for it."""
        if not self.online(mid):
            raise HTTPException(503, self.away(mid))
        ident = secrets.token_hex(8)
        job = self.jobs[ident] = dict(id=ident, kind=kind, machine=mid, slot=slot, steps=[], note="", future=asyncio.get_running_loop().create_future())
        end, done = time.monotonic() + limit, False
        self.give(mid, dict(id=ident, kind=kind, slot=slot, **body))
        try:
            while True:
                await asyncio.wait([job["future"]], timeout=1)
                if job["future"].done():
                    done = True
                    return *job["future"].result(), job["steps"]
                for p in [p for p in self.permits.values() if p["job"] == ident and p["expires"] < time.time()]:
                    self.decide(p["id"], False)
                if not self.online(mid):
                    return None, self.data["machines"].get(mid, {}).get("name", "Its machine") + " went offline before it finished. Steps it had already completed are not undone.", job["steps"]
                if time.monotonic() > end:
                    return None, "It took too long.", job["steps"]
                if gone and await gone():
                    return None, "Stopped", job["steps"]
        finally:
            self.jobs.pop(ident, None)
            self.queue[mid] = [j for j in self.queue[mid] if j["id"] != ident]
            for p in [p for p in self.permits.values() if p["job"] == ident]:
                self.permits.pop(p["id"])
            if not done:
                self.give(mid, dict(id=secrets.token_hex(8), kind="stop", job=ident))

    def away(self, mid):
        m = self.data["machines"].get(mid)
        return f"{m['name']} is offline. Turn it on, or start the connector there." if m else "Its machine was disconnected. Choose what this agent runs on again."

    # An agent's worker asking

    def reach(self, slot):
        b = self.data["bound"].get(slot)
        mid = b["ref"].split(":")[0] if b else None
        # A removed machine is not worth waiting for, so that is reported as an answer.
        return dict(online=not b or mid == "at" or mid not in self.data["machines"] or self.online(mid), where=b["where"] if b else "",
                    addressed=self.addressed(slot), tools=bool(b and b.get("tools")))

    async def ask(self, slot, body, gone):
        b = self.data["bound"].get(slot)
        if not b or not all(isinstance(body.get(k), str) for k in ("system", "text", "session", "tools")):
            raise HTTPException(409, "Choose what this agent runs on again.")
        mid, _, agent = b["ref"].partition(":")
        began = time.monotonic()
        who = body.get("sender") if isinstance(body.get("sender"), dict) else {}
        # What Resonance adds may come from files and other people. An agent that is told who speaks must not
        # take it for the owner's words, so there it stands apart from them.
        before, after = (body[k] if isinstance(body.get(k), str) else "" for k in ("before", "after"))
        apart = mid == "at" and b["kind"] == "chat"
        ask = dict(text=body["text"] if apart else before + body["text"] + after, session=b["key"] + body["session"], history=body.get("history") or [],
                   system=body["system"] + (body["tools"] if b["kind"] in ("engine", "acp") or b.get("tools") else "") + ("\n\n" + before + after if apart and before + after else ""),
                   **(dict(sender=dict(kind=who["kind"], name=str(who.get("name") or "")[:100])) if who.get("kind") in speak.SENDERS else {}))
        if mid != "at":
            text, wrong, steps = await self.job(mid, "ask", slot, speak.LIMIT, gone, key=b["key"], **ask)
        else:
            at = self.data["addresses"].get(agent)
            if not at:
                raise HTTPException(409, "Its address was removed. Choose what this agent runs on again.")
            stop, steps, wrong, text = speak.Stop(), [], None, None
            task = asyncio.create_task(asyncio.to_thread(speak.KINDS[at["kind"]][0], at, ask, stop, memory=self.sessions))
            try:
                while not (await asyncio.wait([task], timeout=1))[0]:
                    if await gone():
                        stop.set()
                text = firewall.clean(task.result())[0]
            except speak.Stopped:
                wrong = "Stopped"
            except speak.Trouble as why:
                wrong = f"{at['name']}: {why}"
            finally:
                stop.set()
                self.sessions = dict(list(self.sessions.items())[-500:])
        if wrong:
            raise HTTPException(502, wrong)
        if mid == "at" or b["kind"] == "acp":  # other engines use the model route, which counts by itself
            self.spent(slot, b["title"], plain(ask.get("used")), (time.monotonic() - began) * 1000)
        return dict(text=text, steps=steps)

    # The owner

    async def use(self, slot, ref):
        """Run an agent on something else. It keeps its chat, instructions and connections."""
        offer = self.offer(ref)
        if slot not in self.keys or not offer:
            raise HTTPException(400, "Choose an agent that is offered")
        bot = json.loads((await self.forward(slot, "status", {})).body)
        if not bot.get("name"):
            raise HTTPException(409, "This agent is not available")
        if bot.get("busy"):
            raise HTTPException(409, "Wait for the current task to finish")
        if self.team.overseer == slot and not ref.startswith("at:"):
            raise HTTPException(409, "The overseer must run on Resonance or at an address of its own. Choose another overseer first.")
        if any(j["kind"] == "setup" for j in self.jobs.values()):
            raise HTTPException(409, "Another agent is still being set up")
        now = self.data["bound"].get(slot)
        mid, _, agent = ref.partition(":")
        if not now or now["ref"] != ref:
            if mid != "at" and not self.online(mid):
                raise HTTPException(409, self.away(mid))
            token, key = secrets.token_hex(32), secrets.token_hex(6)
            new = dict(ref=ref, key=key, title=offer["title"], where=offer["where"], kind=offer["kind"], token=digest(token), ready=mid == "at")
            before = now and dict(now)
            self.data["bound"][slot] = new
            self.save()
            if mid != "at":
                wrong = "It was interrupted."
                try:
                    _, wrong, _ = await self.job(mid, "setup", slot, 7800, key=key, agent=agent, token=token)
                finally:
                    if wrong:
                        if before:
                            self.data["bound"][slot] = before
                        else:
                            self.data["bound"].pop(slot, None)
                        self.drop(new)
                if wrong:
                    raise HTTPException(409, wrong)
                new["ready"] = True
                self.save()
            if before:
                self.drop(before)
        result = await self.forward(slot, "engine", dict(engine="outside", title=offer["title"]))
        if result.status_code != 200:
            raise HTTPException(result.status_code, json.loads(result.body).get("detail", "Could not switch"))
        return self.about(slot)

    def drop(self, b):
        """Remove an agent from its machine with its notes, now or when the machine is next here."""
        mid = b["ref"].split(":")[0]
        if mid in self.data["machines"]:
            self.data["drops"].setdefault(mid, []).append(dict(id=secrets.token_hex(8), kind="drop", key=b["key"], wipe=True))
            self.bell[mid].set()
        self.save()

    def clear(self, slot):
        b = self.data["bound"].pop(slot, None)
        if b:
            self.drop(b)

    def forget(self, mid):
        """Cut a machine off. Its key and those of its agents stop working at once."""
        if not self.data["machines"].pop(mid, None):
            raise HTTPException(404, "This machine is already gone")
        for job in list(self.jobs.values()):
            if job["machine"] == mid:
                self.end(job, wrong="Its machine was disconnected.")
        for b in self.data["bound"].values():
            if b["ref"].startswith(mid + ":"):
                b["token"] = digest(secrets.token_hex(32))
        self.data["drops"].pop(mid, None)
        for kept in (self.live, self.queue, self.sent):
            kept.pop(mid, None)
        self.save()
        self.bell[mid].set()

    def invite(self, body):
        address = str(body.get("address") or "").strip().rstrip("/")
        if not re.fullmatch(r"https?://[A-Za-z0-9.\[\]:-]{1,200}", address):
            raise ValueError
        if address.startswith("http://") and not re.fullmatch(r"http://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?", address):
            raise HTTPException(400, "Other machines need an https address, so that keys are never sent in the open.")
        code = "".join(secrets.choice(LETTERS) for _ in range(12))
        self.code = dict(hash=digest(code), expires=time.time() + CODE, left=5)
        self.data["address"] = address
        self.save()
        return dict(code="-".join(code[i:i + 4] for i in (0, 4, 8)), expires=int(self.code["expires"]), address=address)

    async def add(self, body):
        """An agent that Resonance can call by itself."""
        kind, old = body.get("kind"), self.data["addresses"].get(body.get("id"))
        if kind not in speak.KINDS or (body.get("id") and not old):
            raise ValueError
        token = body.get("token") or ""
        at = dict(name=words(body.get("name"), 48), kind=kind, url=words(body.get("url"), 300).rstrip("/"), token=token, model=str(body.get("model") or "")[:200],
                  header=str(body.get("header") or "").strip() if kind == "chat" else "")
        if not re.fullmatch(r"([Xx]-[A-Za-z0-9-]{1,60}|[Aa]pi-?[Kk]ey)?", at["header"]):
            raise HTTPException(400, "The name of the key's header starts with X-, or is api-key.")
        if old and not token and old["url"] == at["url"]:
            at["token"] = old["token"]
        integrations.validate(dict(kind="api", url=at["url"], token=at["token"], allow=[]))
        if any(a["name"].casefold() == at["name"].casefold() and k != body.get("id") for k, a in self.data["addresses"].items()):
            raise HTTPException(400, "Give it a name of its own")
        if not old and len(self.data["addresses"]) >= ADDRESSES:
            raise HTTPException(409, f"Resonance takes up to {ADDRESSES} addresses.")
        try:
            found = await asyncio.to_thread(speak.KINDS[kind][1], at)
        except speak.Trouble as why:
            raise HTTPException(409, str(why))
        if kind == "chat" and not at["model"]:
            if not found["models"]:
                raise HTTPException(409, "Enter the model or agent name to ask for")
            at["model"] = found["models"][0]
        ident = body.get("id") or secrets.token_hex(6)
        if self.data["addresses"].get(ident, at)["url"] != at["url"]:  # somebody else may answer there
            self.revoke_all(ident)
        self.data["addresses"][ident] = at
        self.save()

    def revoke_all(self, ident):
        for slot, b in self.data["bound"].items():
            if b["ref"] == "at:" + ident:
                self.revoke(slot)

    async def act(self, body):
        action, ident = body.get("action"), body.get("id")
        if action == "invite":
            return self.invite(body)
        if action == "use":
            return await self.use(body.get("slot"), body.get("ref"))
        if action == "key":
            return self.tools_key(body.get("slot"))
        if action == "permit":
            if type(body.get("allow")) is not bool:
                raise ValueError
            return self.decide(ident, body["allow"])
        if action == "trust":
            slot, trust = body.get("slot"), body.get("trust")
            if slot not in self.keys or trust not in ("ask", "looks", "all"):
                raise ValueError
            self.data["trust"].pop(slot, None)
            if trust != "ask":
                self.data["trust"][slot] = trust
            self.save()
            return trust
        if action == "add":
            await self.add(body)
        elif action == "rename" and ident in self.data["machines"]:
            name = words(body.get("name"), 48)
            if any(m["name"].casefold() == name.casefold() and k != ident for k, m in self.data["machines"].items()):
                raise HTTPException(400, "Give it a name of its own")
            self.data["machines"][ident]["name"] = name
            for b in self.data["bound"].values():
                if b["ref"].startswith(ident + ":"):
                    b["where"] = name
            self.save()
        elif action == "keyless" and body.get("slot") in self.data["bound"]:
            self.revoke(body["slot"])
        elif action == "disconnect":
            self.forget(ident)
        elif action == "remove" and ident in self.data["addresses"]:
            self.revoke_all(ident)
            del self.data["addresses"][ident]
            self.save()
        elif action == "uninstall":
            slot = body.get("slot")
            bot = json.loads((await self.forward(slot, "status", {})).body) if slot in self.keys else {}
            if bot.get("engine") == "outside" or slot not in self.data["bound"]:
                raise HTTPException(409, "Switch this agent to something else first")
            if not self.data["bound"][slot].get("ready", True):
                raise HTTPException(409, "It is still being set up")
            self.clear(slot)
        else:
            raise ValueError
        return self.view()

    def link(self, path, given):
        """An outside agent's key opens its own tools, and the model route if it runs in Docker. Nothing else.
        One at an address has no key until the owner makes one, and that opens only the tools."""
        _, _, slot, rest = path.split("/", 3)
        b = self.data["bound"].get(slot)
        if b and b["ref"].startswith("at:"):
            return rest == "mcp/" and bool(b.get("tools")) and given.startswith("Bearer ") and same(given[7:], b["tools"]["hash"])
        return bool(b) and (b["kind"] == "engine" or b["kind"] == "acp" and rest == "mcp/") and given.startswith("Bearer ") and same(given[7:], b["token"])


def install(app, path, keys, forward, team, relay):
    state = Machines(path, keys, forward, team)

    leaving = hangup.watch

    @app.get("/connector.pyz")
    async def download():
        return Response(bundle(), media_type="application/octet-stream")

    @app.post("/machine/{action}")
    async def machine(action: str, req: Request):
        try:
            body = await req.json()
            if not isinstance(body, dict):
                raise ValueError
            if action == "pair":
                return state.pair(body)
            mid = state.who(req)
            if action == "poll":
                return await state.poll(mid, body, leaving(req))
            if action == "event":
                return state.event(mid, body)
            if action == "leave":
                state.forget(mid)
                return True
        except (ValueError, TypeError):
            raise HTTPException(400, "Check the request")
        raise HTTPException(404)

    @app.post("/outside/{slot}")
    async def outside(slot: str, req: Request):
        given = req.headers.get("x-key", "")
        if slot not in keys or not given.isascii() or not secrets.compare_digest(given, keys[slot]):
            raise HTTPException(403)
        body = await req.json()
        return state.reach(slot) if body == {} else await state.ask(slot, body, leaving(req))

    @app.post("/outside/{slot}/used")
    async def used(slot: str, req: Request):
        """What one answer of an engine on the owner's own plan took."""
        given = req.headers.get("x-key", "")
        if slot not in keys or not given.isascii() or not secrets.compare_digest(given, keys[slot]):
            raise HTTPException(403)
        body = await req.json()
        ms = body.get("ms")
        state.spent(slot, str(body.get("title"))[:60], plain(body.get("tokens")), ms if type(ms) is int and 0 <= ms < 10**8 else 0)
        return True

    @app.post("/outside/{slot}/permit")
    async def permit(slot: str, req: Request):
        given = req.headers.get("x-key", "")
        if slot not in keys or not given.isascii() or not secrets.compare_digest(given, keys[slot]):
            raise HTTPException(403)
        body = await req.json()
        return await state.permit(slot, body if isinstance(body, dict) else {}, leaving(req))

    @app.get("/agent-link/{slot}/v1/models")
    @app.get("/agent-link/{slot}/v1/props")
    @app.get("/agent-link/{slot}/props")
    @app.post("/agent-link/{slot}/v1/chat/completions")
    async def model(slot: str, req: Request):
        return await relay(slot, req)

    @app.post("/agent-link/{slot}/mcp")
    async def tools(slot: str, req: Request):
        call = (await req.json()).get("params")
        # An overseer waits for the whole task it handed out.
        limit = context.TASK + 40 if isinstance(call, dict) and call.get("name") == "delegate_task" else context.PATIENCE + 30
        async with httpx.AsyncClient(timeout=limit, trust_env=False) as client:
            r = await client.post(f"http://bot{slot}:8000/mcp", content=await req.body(), headers={"Authorization": "Bearer " + keys[slot], "Content-Type": "application/json"})
        return Response(r.content, r.status_code, media_type="application/json")

    @app.get("/api/machines")
    async def show():
        return state.view()

    @app.post("/api/machines")
    async def act(body: dict):
        try:
            return JSONResponse(await state.act(body))
        except (ValueError, TypeError, KeyError):
            raise HTTPException(400, "Check what you entered")

    return state
