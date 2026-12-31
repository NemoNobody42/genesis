"""Messages between agents. The owner decides who may write to whom.

The console holds the permissions, delivers every message and keeps the record.
A worker can only ask. The sender comes from its key, never from the request.
"""

import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import time

import httpx
from fastapi import HTTPException, Request

from integrations import tool

TLS = httpx.create_ssl_context()  # loading certificates costs more than most requests here
MODES = ("ask", "allow")
HOPS = 8  # messages one request can set off before the agents must stop
THREAD = 16  # and in total, when agents answer with more questions
HOURLY = 40  # messages one agent can send in an hour
LIFE = 86400  # an undelivered or undecided message lapses after a day
OPEN = ("waiting", "queued", "working")


class Comms:
    def __init__(self, path, keys, forward, team):
        self.keys, self.forward, self.team = keys, forward, team
        self.db = sqlite3.connect(str(path), isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
CREATE TABLE IF NOT EXISTS links(src TEXT, dst TEXT, mode TEXT, PRIMARY KEY(src,dst));
CREATE TABLE IF NOT EXISTS mail(id INTEGER PRIMARY KEY, thread TEXT, hop INTEGER, kind TEXT,
 src TEXT, dst TEXT, src_name TEXT, dst_name TEXT, text TEXT, state TEXT, detail TEXT DEFAULT '',
 t INTEGER, updated INTEGER);
""")
        # A restart in the middle of a delivery leaves its outcome unknown.
        self.db.execute(
            "UPDATE mail SET state='failed',detail='Genesis restarted' WHERE state='working'"
        )
        self.current = {}  # slot -> message it is handling now
        self.jobs = {}
        self.loop = None

    def links(self):
        return [
            dict(r)
            for r in self.db.execute("SELECT * FROM links ORDER BY src,dst")
            if r["src"] in self.keys and r["dst"] in self.keys
        ]

    def mode(self, src, dst):
        row = self.db.execute(
            "SELECT mode FROM links WHERE src=? AND dst=?", (src, dst)
        ).fetchone()
        return row and row["mode"]

    def waiting(self):
        self.lapse()
        rows = self.db.execute("SELECT * FROM mail WHERE state='waiting' ORDER BY id")
        return [dict(r) for r in rows]

    def version(self):
        self.lapse()
        return hashlib.sha256(json.dumps(self.links()).encode()).hexdigest() + "-" + "-".join(
            str(v)
            for v in self.db.execute(
                "SELECT max(id),max(updated),sum(state='waiting'),sum(state='queued'),"
                "sum(state='working'),sum(state='delivered') FROM mail"
            ).fetchone()
        )

    def lapse(self):
        self.db.execute(
            "UPDATE mail SET state='expired',updated=? WHERE state IN ('waiting','queued') AND t<?",
            (int(time.time()), int(time.time()) - LIFE),
        )

    def mark(self, key, state, detail=""):
        self.db.execute(
            "UPDATE mail SET state=?,detail=?,updated=? WHERE id=?",
            (state, detail, int(time.time()), key),
        )

    def record(self, src, dst, names, text, state, kind="message", thread=None, hop=1):
        now = int(time.time())
        key = self.db.execute(
            "INSERT INTO mail(thread,hop,kind,src,dst,src_name,dst_name,text,state,t,updated)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (thread or secrets.token_hex(8), hop, kind, src, dst, *names, text, state, now, now),
        ).lastrowid
        self.db.execute("DELETE FROM mail WHERE id<=(SELECT max(id)-3000 FROM mail)")
        return key

    async def set_link(self, body):
        src, dst, mode = body.get("from"), body.get("to"), body.get("mode")
        if src not in self.keys or dst not in self.keys or src == dst:
            raise HTTPException(400, "Choose two different agents")
        if mode is None:
            self.db.execute("DELETE FROM links WHERE src=? AND dst=?", (src, dst))
            self.db.execute(
                "UPDATE mail SET state='blocked',detail='Permission removed' WHERE src=? AND dst=?"
                " AND kind='message' AND state IN ('waiting','queued')",
                (src, dst),
            )
            return
        if mode not in MODES:
            raise HTTPException(400, "Choose how messages are allowed")
        pair = await asyncio.gather(self.team.status(src), self.team.status(dst))
        if not all(pair):
            raise HTTPException(409, "Both agents must be deployed")
        self.db.execute("INSERT OR REPLACE INTO links VALUES (?,?,?)", (src, dst, mode))

    def decide(self, body):
        if type(body.get("approve")) is not bool or type(body.get("id")) is not int:
            raise HTTPException(400, "Choose approve or deny")
        self.lapse()
        row = self.db.execute(
            "SELECT * FROM mail WHERE id=? AND state='waiting'", (body["id"],)
        ).fetchone()
        if not row:
            raise HTTPException(409, "This message is no longer waiting")
        self.mark(row["id"], "queued" if body["approve"] else "denied")
        self.wake()

    async def contacts(self, src):
        rows = [r for r in self.links() if r["src"] == src]
        found = await asyncio.gather(*(self.team.status(r["dst"]) for r in rows))
        return [
            dict(slot=r["dst"], name=s["name"], mode=r["mode"])
            for r, s in zip(rows, found)
            if s
        ]

    async def send(self, src, body):
        dst, text = body.get("to"), body.get("text")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 8000:
            raise HTTPException(400, "Write 1 to 8,000 characters")
        mode = self.mode(src, dst) if isinstance(dst, str) else None
        if not mode:
            raise HTTPException(403, "The owner has not allowed this")
        a, b = await asyncio.gather(self.team.status(src), self.team.status(dst))
        if not a or not b or not a["active"]:
            raise HTTPException(409, "Agent unavailable")
        parent = self.current.get(src)
        thread, hop = (parent["thread"], parent["hop"] + 1) if parent else (None, 1)
        so_far = self.db.execute(
            "SELECT count(*) FROM mail WHERE thread=? AND kind='message'", (thread,)
        ).fetchone()[0]
        if hop > HOPS or so_far >= THREAD:
            raise HTTPException(429, "This exchange is long enough. Report to the owner.")
        recent = self.db.execute(
            "SELECT count(*) FROM mail WHERE src=? AND kind='message' AND t>?",
            (src, int(time.time()) - 3600),
        ).fetchone()[0]
        if recent >= HOURLY:
            raise HTTPException(429, "Hourly message limit reached")
        if self.mode(src, dst) != mode:
            raise HTTPException(403, "The owner has not allowed this")
        state = "waiting" if mode == "ask" else "queued"
        self.record(
            src, dst, (a["name"], b["name"]), text.strip(), state, thread=thread, hop=hop
        )
        self.wake()
        return {"state": state}

    def clear(self, slot):
        """The agent was deleted. Its slot can be reused by a different one."""
        self.db.execute("DELETE FROM links WHERE src=? OR dst=?", (slot, slot))
        self.db.execute(
            "UPDATE mail SET state='blocked',detail='Agent deleted' WHERE (src=? OR dst=?)"
            " AND state IN ('waiting','queued')",
            (slot, slot),
        )

    def feed(self, limit=150):
        self.lapse()
        rows = self.db.execute(
            "SELECT * FROM mail ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    # Delivery

    def wake(self):
        if not self.loop or self.loop.done():
            self.loop = asyncio.create_task(self.run())

    async def run(self):
        while True:
            self.lapse()
            rows = self.db.execute(
                "SELECT * FROM mail WHERE state='queued' ORDER BY id"
            ).fetchall()
            if not rows and not self.jobs:
                return
            tried = set()
            for row in rows:
                if row["dst"] in self.jobs or row["dst"] in tried:
                    continue
                tried.add(row["dst"])
                peer = await self.team.status(row["dst"])
                if not peer or not peer["active"] or peer["busy"]:
                    continue
                if peer["name"] != row["dst_name"]:
                    self.mark(row["id"], "blocked", "Agent changed")
                    continue
                if row["kind"] == "message" and not self.mode(row["src"], row["dst"]):
                    self.mark(row["id"], "blocked", "Permission removed")
                    continue
                self.mark(row["id"], "working")
                task = asyncio.create_task(self.deliver(dict(row)))
                self.jobs[row["dst"]] = task
                task.add_done_callback(lambda _, d=row["dst"]: self.jobs.pop(d, None))
            await asyncio.sleep(2)

    async def deliver(self, row):
        dst = row["dst"]
        earlier = [
            {"from": r["src_name"], "text": r["text"][:1500]}
            for r in self.db.execute(
                "SELECT * FROM mail WHERE id<? AND state='delivered' AND ((src=? AND dst=?)"
                " OR (src=? AND dst=?)) AND src_name IN (?,?) AND dst_name IN (?,?)"
                " ORDER BY id DESC LIMIT 6",
                (
                    row["id"], row["src"], dst, dst, row["src"],
                    row["src_name"], row["dst_name"], row["src_name"], row["dst_name"],
                ),
            )
        ][::-1]
        self.current[dst] = row
        try:
            response = await self.forward(
                dst,
                "inbox",
                {
                    "from": row["src_name"],
                    "text": row["text"],
                    "reply": row["kind"] == "reply",
                    "earlier": earlier if row["kind"] == "message" else [],
                },
            )
            data = json.loads(response.body)
            if response.status_code == 409:
                self.mark(row["id"], "queued")  # it became busy first
                return
            answer = data.get("reply") if isinstance(data, dict) else None
            if response.status_code != 200 or not isinstance(answer, str) or not answer:
                raise ValueError
        except (ValueError, httpx.HTTPError):
            self.mark(row["id"], "failed", "No answer")
            answer = None
        finally:
            self.current.pop(dst, None)
        if answer is not None:
            self.mark(row["id"], "delivered")
        if row["kind"] != "message":
            return  # the sender has read the answer, so the exchange ends here
        self.record(
            dst,
            row["src"],
            (row["dst_name"], row["src_name"]),
            answer[:12000] if answer else "I could not complete this request.",
            "queued",
            kind="reply",
            thread=row["thread"],
            hop=row["hop"],
        )


def install(app, path, keys, forward, team):
    comms = Comms(path, keys, forward, team)

    def view():
        messages = comms.feed()
        return dict(
            links=comms.links(),
            messages=messages,
            waiting=comms.waiting(),
            version=comms.version(),
        )

    @app.get("/api/comms")
    async def read(brief: bool = False, seen: str = ""):
        if brief:
            return dict(waiting=comms.waiting())
        if seen and seen == comms.version():
            return dict(same=True)
        return view()

    @app.post("/api/comms")
    async def change(body: dict):
        action = body.get("action")
        if action == "link":
            await comms.set_link(body)
        elif action == "decide":
            comms.decide(body)
        else:
            raise HTTPException(400, "Unknown action")
        return view()

    @app.post("/comms/{i}/{action}")
    async def worker(i: str, action: str, request: Request):
        key = request.headers.get("x-key", "")
        if (
            i not in keys
            or not key.isascii()
            or not secrets.compare_digest(key, keys[i])
        ):
            raise HTTPException(403)
        if action == "contacts":
            return await comms.contacts(i)
        if action == "send":
            return await comms.send(i, await request.json())
        raise HTTPException(404)

    return comms


# Worker side


async def _post(slot, key, action, body, timeout):
    async with httpx.AsyncClient(timeout=timeout, trust_env=False, verify=TLS) as client:
        return await client.post(
            f"http://console:8000/comms/{slot}/{action}",
            json=body,
            headers={"x-key": key, "x-genesis": "1"},
        )


async def message_tools(slot, key):
    """The tool, and which agent each name stands for. Nothing if no one is allowed."""
    if os.getenv("TEAM_ENABLED") != "1":
        return [], {}
    r = await _post(slot, key, "contacts", {}, 20)
    r.raise_for_status()
    names = {}
    for p in r.json():
        name = p["name"] if p["name"] not in names else f"{p['name']} ({p['slot']})"
        names[name] = p["slot"]
    if not names:
        return [], {}
    return [
        tool(
            "message_agent",
            "Send a message to another agent the owner allows you to contact. It is delivered when that agent is free,"
            " and its answer reaches you later as a new message, so do not wait or send it twice."
            " Share only what is needed.",
            {
                "to": {"type": "string", "enum": list(names)},
                "message": {"type": "string", "maxLength": 8000},
            },
        )
    ], names


async def send(slot, key, names, args):
    try:
        r = await _post(
            slot, key, "send", {"to": names[args["to"]], "text": args["message"]}, 30
        )
        data = r.json()
    except (httpx.HTTPError, ValueError):
        return "Not certain it was sent. Do not send it again."
    if r.status_code != 200:
        return "Not sent. " + str(data.get("detail", ""))
    if data["state"] == "waiting":
        return "Waiting for the owner to approve this message. It has not been delivered."
    return "Sent. The answer will arrive later as a new message. Finish your turn now."
