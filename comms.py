"""Messages between agents. The owner decides who may write to whom.

The console holds the permissions, delivers every message and keeps the record.
A worker can only ask. The sender comes from its key, never from the request.
"""

import asyncio
import hashlib
import json
import os
import re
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
FILES, ROOM = 6, 10_000_000  # files with one message, and their size together
RULES = {"wait": (120, 10, 600), "share": (3, 0, 20), "span": (3600, 300, 86400)}  # default, least, most. The owner sets them.
OPEN = ("waiting", "queued", "working")


def listed(files):
    """What an agent sends along: which of its files, and a fingerprint, so nothing else can be handed over later."""
    if files is None:
        return []
    good = isinstance(files, list) and len(files) <= FILES and all(
        isinstance(f, dict) and f.get("kind") in ("document", "picture") and type(f.get("id")) is int and type(f.get("size")) is int and f["size"] >= 0
        and isinstance(f.get("name"), str) and 0 < len(f["name"]) <= 200 and isinstance(f.get("hash"), str) and re.fullmatch("[0-9a-f]{64}", f["hash"])
        for f in files)
    if not good or sum(f["size"] for f in files if not f.get("left")) > ROOM:
        raise HTTPException(400, f"Send up to {FILES} files, {ROOM // 10**6} MB together")
    return [{**{k: f[k] for k in ("kind", "id", "name", "size", "hash")}, "left": bool(f.get("left"))} for f in files]


def shown(row):
    """A message as the owner sees it, with names and sizes of its files."""
    return {**dict(row), "files": [{k: f[k] for k in ("name", "size", "left")} for f in json.loads(row["files"] or "[]")]}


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
CREATE TABLE IF NOT EXISTS rules(k TEXT PRIMARY KEY, v INTEGER);
""")
        if "files" not in [r["name"] for r in self.db.execute("PRAGMA table_info(mail)")]:
            self.db.execute("ALTER TABLE mail ADD COLUMN files TEXT DEFAULT ''")
        # A restart in the middle of a delivery leaves its outcome unknown.
        self.db.execute(
            "UPDATE mail SET state='failed',detail='Resonance restarted' WHERE state='working'"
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

    def rules(self):
        """How long an agent may take to say who its answer is for, and how often two may answer each other."""
        kept = dict(tuple(r) for r in self.db.execute("SELECT k,v FROM rules"))
        return {k: min(most, max(least, kept.get(k, usual))) for k, (usual, least, most) in RULES.items()}

    def set_rules(self, body):
        new = {k: body[k] for k in RULES if k in body}
        if not new or any(type(v) is not int or not RULES[k][1] <= v <= RULES[k][2] for k, v in new.items()):
            raise HTTPException(400, "Choose a time and a number from the list")
        for pair in new.items():
            self.db.execute("INSERT OR REPLACE INTO rules VALUES (?,?)", pair)

    def allowance(self, src, dst):
        """How many messages `src` can still send to `dst`, and the seconds until there is room for another. None without a limit.
        Each may say so many things to the other in a rolling period, answers included. The other one needs room for its answer too."""
        rules, now = self.rules(), int(time.time())
        most, left, more = rules["share"], rules["share"], 0
        if not most:
            return None
        for a, b in ((src, dst), (dst, src)):
            times = [r[0] for r in self.db.execute(
                "SELECT t FROM mail WHERE src=? AND dst=? AND t>? AND state NOT IN ('denied','blocked','expired') ORDER BY t DESC LIMIT ?",
                (a, b, now - rules["span"], most))]
            room, until = most - len(times), max(1, times[-1] + rules["span"] - now) if times else 0
            if room < left:
                left, more = room, until
            elif room == left:
                more = max(more, until)
        return dict(left=left, most=most, minutes=max(1, round(more / 60)) if more else 0)

    def refusal(self, src, dst, parent, asked=False):
        """Why this agent may not write to that one now, or None."""
        if not self.mode(src, dst):
            return 403, "The owner has not allowed this"
        if parent:
            so_far = self.db.execute(
                "SELECT count(*) FROM mail WHERE thread=? AND kind='message'", (parent["thread"],)
            ).fetchone()[0]
            if parent["hop"] >= HOPS or so_far >= THREAD:
                return 429, "This exchange is long enough. Report to the owner."
        room = None if asked else self.allowance(src, dst)
        if room and not room["left"]:
            return 429, f"You two used up your messages for now. There is room again in about {room['minutes']} min. Until then go on without it, or tell the owner."
        recent = self.db.execute(
            "SELECT count(*) FROM mail WHERE src=? AND kind='message' AND t>?",
            (src, int(time.time()) - 3600),
        ).fetchone()[0]
        if recent >= HOURLY:
            return 429, "Hourly message limit reached"

    def wrote(self, src, dst, parent):
        """Whether it has already written to that agent while handling this answer."""
        return bool(self.db.execute(
            "SELECT 1 FROM mail WHERE thread=? AND id>? AND kind='message' AND src=? AND dst=?",
            (parent["thread"], parent["id"], src, dst),
        ).fetchone())

    def unheard(self, src, dst, parent, since):
        """Whether an earlier message to that agent has no answer yet, or its answer was not read yet.
        What the owner asks for goes ahead, but also only once in the same task, which began at `since`."""
        return bool(self.db.execute(
            "SELECT 1 FROM mail WHERE id<>? AND t>=? AND state IN ('waiting','queued','working')"
            " AND ((src=? AND dst=? AND kind='message') OR (src=? AND dst=? AND kind='reply'))",
            (parent["id"] if parent else 0, since, src, dst, dst, src),
        ).fetchone())

    def still(self, src, body):
        """Whether an answer to that agent would be sent now. Asked before the agent has to choose."""
        parent, dst = self.current.get(src), body.get("to")
        return dict(open=bool(
            parent and isinstance(dst, str) and not self.wrote(src, dst, parent) and not self.refusal(src, dst, parent)
        ))

    def waiting(self):
        self.lapse()
        rows = self.db.execute("SELECT * FROM mail WHERE state='waiting' ORDER BY id")
        return [shown(r) for r in rows]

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

    def record(self, src, dst, names, text, state, kind="message", thread=None, hop=1, files=()):
        now = int(time.time())
        key = self.db.execute(
            "INSERT INTO mail(thread,hop,kind,src,dst,src_name,dst_name,text,state,t,updated,files)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (thread or secrets.token_hex(8), hop, kind, src, dst, *names, text, state, now, now, json.dumps(list(files)) if files else ""),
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
        files = listed(body.get("files"))
        mode = self.mode(src, dst) if isinstance(dst, str) else None
        if not mode:
            raise HTTPException(403, "The owner has not allowed this")
        a, b = await asyncio.gather(self.team.status(src), self.team.status(dst))
        if not a or not b or not a["active"]:
            raise HTTPException(409, "Agent unavailable")
        parent = self.current.get(src)
        if body.get("answering") and (not parent or self.wrote(src, dst, parent)):
            raise HTTPException(409, "Already answered")
        if parent and parent["kind"] == "message" and parent["src"] == dst:
            raise HTTPException(409, f"You are answering {b['name']} now. Write it as your answer, with any files shown under it. It is sent by itself.")
        thread, hop = (parent["thread"], parent["hop"] + 1) if parent else (None, 1)
        if no := self.refusal(src, dst, parent, body.get("asked") is True):
            raise HTTPException(*no)
        since = body.get("since") if body.get("asked") is True and type(body.get("since")) is int else 0
        if not body.get("answering") and self.unheard(src, dst, parent, since):
            raise HTTPException(409, f"{b['name']} has not answered your last message yet, or its answer is on its way to you. It arrives as a new message after this turn, and you can go on from there. Finish your turn now.")
        if self.mode(src, dst) != mode:
            raise HTTPException(403, "The owner has not allowed this")
        state = "waiting" if mode == "ask" else "queued"
        self.record(
            src, dst, (a["name"], b["name"]), text.strip(), state, thread=thread, hop=hop, files=files
        )
        self.wake()
        return {"state": state, "room": self.allowance(src, dst)}

    async def react(self, src, body):
        """An emoji on the message this agent is answering now. It starts no work and uses none of their messages."""
        row, kind = self.current.get(src), body.get("kind")
        if not row or kind is not None and (not isinstance(kind, str) or len(kind) > 12):
            raise HTTPException(409, "No message is being answered")
        await self.forward(row["src"], "reacted", dict(name=row["dst_name"], kind=kind, text=row["text"]))
        return True

    def clear(self, slot):
        """The agent was deleted. Its slot can be reused by a different one."""
        self.db.execute("DELETE FROM links WHERE src=? OR dst=?", (slot, slot))
        self.db.execute("INSERT OR REPLACE INTO rules SELECT ?, coalesce(max(id),0) FROM mail", ("after " + slot,))
        self.db.execute(
            "UPDATE mail SET state='blocked',detail='Agent deleted' WHERE (src=? OR dst=?)"
            " AND state IN ('waiting','queued')",
            (slot, slot),
        )

    def feed(self, limit=150, slot=None):
        """The latest messages, of one agent or of all. An agent never shows those of an earlier one in its slot."""
        self.lapse()
        rows = self.db.execute(
            "SELECT * FROM mail WHERE ?1 IS NULL OR (src=?1 OR dst=?1) AND id>coalesce((SELECT v FROM rules WHERE k='after '||?1),0)"
            " ORDER BY id DESC LIMIT ?2", (slot, limit)
        ).fetchall()
        return [shown(r) for r in reversed(rows)]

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

    async def fetch(self, row):
        """The files of a message, from the agent that sent them. Only exactly what the message named."""
        found = []
        for f in json.loads(row["files"] or "[]"):
            item = dict(name=f["name"])
            if f["left"]:
                item["why"] = "too large to send"
            else:
                try:
                    r = await self.forward(row["src"], "hand", {k: f[k] for k in ("kind", "id", "hash")})
                    data = json.loads(r.body) if r.status_code == 200 else None
                    item["data"] = data["data"]
                except (ValueError, KeyError, TypeError, httpx.HTTPError):
                    item["why"] = "no longer there"
            found.append(item)
        return found

    async def deliver(self, row):
        dst = row["dst"]
        # Its own words count as said even while they are still on their way.
        earlier = [
            {"from": r["src_name"], "text": r["text"][:1500]}
            for r in self.db.execute(
                "SELECT * FROM mail WHERE id<>? AND ((src=? AND dst=? AND state='delivered')"
                " OR (src=? AND dst=? AND state IN ('queued','working','delivered'))) AND src_name IN (?,?) AND dst_name IN (?,?)"
                " ORDER BY id DESC LIMIT 6",
                (
                    row["id"], row["src"], dst, dst, row["src"],
                    row["src_name"], row["dst_name"], row["src_name"], row["dst_name"],
                ),
            )
        ][::-1]
        self.current[dst] = row
        answered = row["kind"] == "reply"
        rules = self.rules()
        try:
            response = await self.forward(
                dst,
                "inbox",
                {
                    "from": row["src_name"],
                    "text": row["text"],
                    "reply": answered,
                    "slot": row["src"],
                    "wait": rules["wait"],
                    "room": self.allowance(dst, row["src"]),
                    # Whether its answer can go back to that agent, or the exchange ends with the owner.
                    "open": answered and not self.refusal(dst, row["src"], row),
                    "earlier": earlier if row["kind"] == "message" else [],
                    **({"files": await self.fetch(row)} if row["files"] else {}),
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
            answer = data = None
        finally:
            self.current.pop(dst, None)
        if answer is not None:
            self.mark(row["id"], "delivered")
        if row["kind"] != "message":
            return  # the sender has read the answer, so the exchange ends here
        try:
            files = listed((data or {}).get("files"))
        except HTTPException:
            files = []
        self.record(
            dst,
            row["src"],
            (row["dst_name"], row["src_name"]),
            answer[:12000] if answer else "I could not complete this request.",
            "queued",
            kind="reply",
            thread=row["thread"],
            hop=row["hop"],
            files=files,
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
            rules=comms.rules(),
        )

    @app.get("/api/comms")
    async def read(brief: bool = False, seen: str = "", agent: str = ""):
        if brief:
            return dict(waiting=comms.waiting(), rules=comms.rules())
        if seen and seen == comms.version():
            return dict(same=True)
        if agent:
            if agent not in keys:
                raise HTTPException(404)
            return dict(messages=comms.feed(slot=agent), version=comms.version())
        return view()

    @app.post("/api/comms")
    async def change(body: dict):
        action = body.get("action")
        if action == "link":
            await comms.set_link(body)
        elif action == "decide":
            comms.decide(body)
        elif action == "rules":
            comms.set_rules(body)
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
        if action == "react":
            return await comms.react(i, await request.json())
        if action == "still":
            return comms.still(i, await request.json())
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
            " Say everything in one message. You can write to the same agent again once you have read its answer."
            " Share only what is needed. To send files along, give their ids from find_documents, write_document or find_pictures:"
            f" up to {FILES}, {ROOM // 10**6} MB together. The other agent gets its own copies.",
            {
                "to": {"type": "string", "enum": list(names)},
                "message": {"type": "string", "maxLength": 8000},
                "documents": {"type": "array", "items": {"type": "integer"}, "maxItems": FILES},
                "pictures": {"type": "array", "items": {"type": "integer"}, "maxItems": FILES},
            },
            ["to", "message"],
        )
    ], names


async def send(slot, key, names, args, files=(), asked=False, since=0):
    try:
        r = await _post(
            slot, key, "send", {"to": names[args["to"]], "text": args["message"], "files": list(files), "asked": asked, "since": since}, 30
        )
        data = r.json()
    except (httpx.HTTPError, ValueError):
        return "Not certain it was sent. Do not send it again."
    if r.status_code != 200:
        return "Not sent. " + str(data.get("detail", ""))
    if data["state"] == "waiting":
        return "Waiting for the owner to approve this message. It has not been delivered."
    return "Sent. The answer will arrive later as a new message. Finish your turn now." + room_note(args["to"], data.get("room"))


async def feel(slot, key, kind):
    """The other agent hears of a reaction when it can. Missing one is no harm."""
    try:
        await _post(slot, key, "react", {"kind": kind}, 10)
    except httpx.HTTPError:
        pass


# When an answer from another agent has arrived, the next words could be for that agent or for the owner.
# Nobody can tell from the words alone, so the agent says so: on a first line, or when asked.
CHOICE = (
    " Another agent's answer has arrived, so first decide who your next words are for, and make that your first line:"
    "\nTO: {name}\nThen what follows goes to {name}. Talk to {name}, not about {name}."
    "\nTO: owner\nThen what follows is for the owner to read. {name} does not see it."
    "\nTO: nobody\nWhen nothing more needs to be said."
    "\nWrite to {name} only if it helps what the owner asked for. Do not reply just to be polite, because every message uses the owner's allowance."
    " If a thumbs up says enough, use the react tool and write TO: nobody."
    " This is how you answer {name}, so do not also use a message tool for it."
)
CLOSED = " Your words now go to the owner. {name} does not see them, because this exchange has reached its limit or you may not write to {name}. Tell the owner the outcome."
ASKED = (
    "[Question from Resonance] {name} answered you, and you then wrote the text below. Nobody has received it yet. Who is it for?"
    " If it speaks to {name} or asks {name} something, it is for {name}. If it reports what came out or what was done, it is for the owner. Nobody is only for words that no one needs to read."
    " Answer with one word and nothing else, without using tools: {name}, owner or nobody.\n\nThe text:\n{text}"
)
def room_note(name, room, answering=False):
    """What an agent reads about its messages to another one, so it can plan what to say."""
    if not isinstance(room, dict) or not all(type(room.get(k)) is int for k in ("left", "most", "minutes")):
        return ""
    note = f" You have {room['left']} of {room['most']} messages left with {name}" + (", and this answer uses one." if answering and room["left"] else ".")
    if room["minutes"]:
        note += f" The next one frees up in {room['minutes']} min."
    return note + (" Say what matters in as few as you can." if 0 < room["left"] < room["most"] else "")


LINE = re.compile(r"^[\s*_`#>\[]*to\s*[*_]*\s*[:\uff1a]\s*(.+?)[\s*_`\].]*$", re.I)


def meant(word, name, owner=""):
    """Which of the three a short answer names. None if it is not clear. Agents often call the owner by name."""
    word = " ".join(re.sub(r"[*_`\"'.,!\[\]()]", " ", word).split()).casefold()
    plain = " ".join(name.split()).casefold()
    if word == plain:
        return "agent"
    if owner.strip() and word in (" ".join(owner.split()).casefold(), owner.split()[0].casefold()):
        return "owner"
    return {"owner": "owner", "the owner": "owner", "nobody": "nobody", "no one": "nobody"}.get(word)


def picked(said, name, owner=""):
    """What the agent answered when asked. More words than one are fine for the owner or nobody, if they name only that.
    Another agent is written to only when the answer is its name alone."""
    to = addressed(said, name, owner)[0] or meant(said, name, owner)
    # Many models give the choice first, and then their reason.
    to = to or meant(re.split(r"\s[-\u2013]\s|[\u2014:.,;(\n]", said, maxsplit=1)[0], name, owner)
    if to or len(said) > 200:
        return to
    low = said.casefold()
    found = {w for w, sign in (("owner", r"\bowner\b"), ("nobody", r"\b(nobody|no one)\b"), ("agent", r"\b" + re.escape(name.casefold()) + r"\b")) if re.search(sign, low)}
    return found.pop() if len(found) == 1 and "agent" not in found else None


def addressed(text, name, owner=""):
    """Who a text says it is for, and the text without that line."""
    first, _, rest = text.strip().partition("\n")
    line = LINE.match(first)
    to = line and meant(line[1], name, owner)
    return (to, rest.strip()) if to else (None, text)


async def settle(slot, key, peer, text, ask, log):
    """Send the agent's words to where it meant them to go. Returns the words, and what to show beside its name."""
    name, to = peer["name"], None
    owner = peer.get("owner") or ""
    to, text = addressed(text, name, owner)
    try:
        if not to:
            r = await _post(slot, key, "still", {"to": peer["slot"]}, 20)
            if r.status_code != 200 or not r.json()["open"]:
                return text, None
            try:
                async with asyncio.timeout(peer["wait"]):
                    said = await ask(ASKED.format(name=name, text=text[:6000]))
            except TimeoutError:
                log(f"Did not say in {peer['wait']} seconds who its answer was for, so {name} was not sent anything")
                return text, "not sent to " + name
            said = re.sub(r"(?s)<think>.*?</think>", "", said).strip()
            to = picked(said, name, owner)
            if not to:
                log(f"Did not say clearly who its answer was for, so {name} was not sent anything")
                return text, "not sent to " + name
            if to == "nobody" and len(text) > 240:
                return text, None  # it may still be a report, so the owner gets to see it
        if to == "nobody":
            return text or f"Nothing more to say to {name}.", "to nobody"
        if to == "owner" or not text:
            return text or "Nothing to add.", None
        r = await _post(slot, key, "send", {"to": peer["slot"], "text": text[:8000], "answering": True, "files": peer.get("files") or []}, 30)
        if r.status_code == 200:
            return text, "to " + name + (", once you approve it" if r.json()["state"] == "waiting" else "")
        log(f"Its answer to {name} was not sent. " + str(r.json().get("detail", ""))[:120])
    except Exception:  # whatever went wrong here, its words are kept
        log(f"Its answer to {name} could not be sent")
    return text, "not sent to " + name
