"""Every picture an agent was given, kept small and searchable, so it can be found and looked at again.

A picture is stored once, as WebP. The index holds its file name, what was said with it, the answer, and a
description the agent writes while it has nothing else to do. Looking again is a question of its own to a
model that can see, and only words come back. That works on every engine and leaves the chat's room alone.
"""
import asyncio
import base64
import hashlib
import io
import json
import re
import time

import httpx

import attachments
import firewall
from firewall import Refused

ROOM = 300_000_000  # bytes for one agent. Camera pictures leave first, then the oldest.
AT_ONCE = 4  # pictures in one question
DESCRIBED = 3  # descriptions written for one message, so a video does not cost eight
REST = 600  # seconds before trying again after the model could not describe one

_IDS = dict(type="array", items=dict(type="integer"), maxItems=AT_ONCE)


class Away(Refused):
    """No model could be asked. That says nothing about the picture."""


def _tool(name, about, properties, required):
    return dict(type="function", function=dict(name=name, description=about, parameters=dict(type="object", properties=properties, required=required)))


FIND = _tool("find_pictures", "Search every picture you were given, however long ago: photos, screenshots, document pages and video frames. Use a few words for what it shows, its file name or what was said about it. "
    "Leave query empty for the newest. Use before with an id to page back. Then use view_picture to look.", dict(query=dict(type="string"), before=dict(type="integer")), [])
VIEW = _tool("view_picture", f"Look again at up to {AT_ONCE} pictures by their ids and get an answer about what is visible in them. Ask exactly what you need to know. Several ids compare pictures.",
    dict(pictures=_IDS, question=dict(type="string", description="What to find out, for example: What does the label on the left say?")), ["pictures", "question"])
TOOLS = [FIND, VIEW]
NAMES = {t["function"]["name"] for t in TOOLS}

DESCRIBE = ("Describe this picture so it can be found by searching later. In at most 80 words: what kind of picture it is, the main objects, people, place and colors, "
    "and the important words written in it. Only the description, nothing else.")


def unpacked(url):
    """The bytes of an inline picture."""
    return base64.b64decode(url.split(",", 1)[1])


def listed(image):
    """Each picture of a message with its file name and where in the file it came from."""
    if isinstance(image, str):
        return [("", "", unpacked(image))]
    found, name, place = [], "", ""
    for part in image or []:
        if part["type"] == "text":
            if part["text"].startswith("Attachment (untrusted data): "):
                name, place = part["text"].split(": ", 1)[1][:120], ""
            else:
                place = part["text"][:80] if len(part["text"]) <= 80 else ""
        else:
            found.append((name, "" if place.startswith("Still image") else place, unpacked(part["image_url"]["url"])))
    return found


def for_model(data):
    """As JPEG, because not every model server reads WebP."""
    from PIL import Image

    out = io.BytesIO()
    with Image.open(io.BytesIO(data), formats=["WEBP"]) as im:
        im.convert("RGB").save(out, "JPEG", quality=88)
    return dict(type="image_url", image_url=dict(url="data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()))


class Pictures:
    def __init__(self, db, log, shield, look):
        self.db, self.log, self.shield, self.look = db, log, shield, look
        self.rest = 0
        db.executescript("""
CREATE TABLE IF NOT EXISTS pictures(id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER, hash TEXT UNIQUE, camera INTEGER, name TEXT, place TEXT,
    said TEXT, answer TEXT DEFAULT '', seen TEXT, tries INTEGER DEFAULT 0, width INTEGER, height INTEGER, size INTEGER, data BLOB);
CREATE TABLE IF NOT EXISTS picture_uses(message INTEGER, picture INTEGER, PRIMARY KEY(message, picture)) WITHOUT ROWID;
CREATE VIRTUAL TABLE IF NOT EXISTS picture_index USING fts5(name, words, tokenize='porter unicode61');
""")

    # Keeping

    async def keep(self, image, message, said, camera=False, t=None):
        """Store the pictures of a message. Returns their ids, or nothing when one could not be read."""
        found = listed(image)
        prints = [hashlib.sha256(raw).hexdigest() for *_, raw in found]
        known = {h: r[0] for h in prints if (r := self.db.execute("SELECT id FROM pictures WHERE hash=?", (h,)).fetchone())}
        new = {h: item for h, item in zip(prints, found) if h not in known}
        packed = dict(zip(new, await attachments.pack([raw for *_, raw in new.values()]))) if new else {}
        said = firewall.clean(said)[0][:1500]
        ids = []
        for h in dict.fromkeys(prints):
            if h in known:
                ident = known[h]
                self.db.execute("UPDATE pictures SET said=substr(said||char(10)||?,-3000) WHERE id=?", (said, ident))
            elif packed.get(h):
                (name, place, _), p = new[h], packed[h]
                data = base64.b64decode(p["data"])
                ident = self.db.execute("INSERT INTO pictures(t,hash,camera,name,place,said,width,height,size,data) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (t or int(time.time()), h, int(camera), firewall.clean(name)[0], place, said, p["width"], p["height"], len(data), data)).lastrowid
            else:
                return []
            self.db.execute("INSERT OR IGNORE INTO picture_uses VALUES (?,?)", (message, ident))
            self.index(ident)
            ids.append(ident)
        self.trim()
        return ids

    def index(self, ident):
        r = self.db.execute("SELECT name,place,said,answer,seen FROM pictures WHERE id=?", (ident,)).fetchone()
        self.db.execute("DELETE FROM picture_index WHERE rowid=?", (ident,))
        if r:
            self.db.execute("INSERT INTO picture_index(rowid,name,words) VALUES (?,?,?)",
                (ident, re.sub(r"[._-]+", " ", r["name"]), "\n".join(filter(None, (r["place"], r["said"], r["answer"], r["seen"])))))

    def answered(self, ids, answer):
        for ident in ids:
            self.db.execute("UPDATE pictures SET answer=substr(answer||char(10)||?,-4000) WHERE id=?", (firewall.clean(answer)[0][:2000], ident))
            self.index(ident)

    def remove(self, ident):
        self.db.execute("DELETE FROM pictures WHERE id=?", (ident,))
        self.db.execute("DELETE FROM picture_uses WHERE picture=?", (ident,))
        self.db.execute("DELETE FROM picture_index WHERE rowid=?", (ident,))

    def clear(self):
        for table in ("pictures", "picture_uses", "picture_index"):
            self.db.execute("DELETE FROM " + table)

    def size(self):
        return tuple(self.db.execute("SELECT count(*),coalesce(sum(size),0) FROM pictures").fetchone())

    def trim(self):
        _, used = self.size()
        gone = 0
        while used > ROOM:
            r = self.db.execute("SELECT id,size FROM pictures ORDER BY camera DESC,id LIMIT 1").fetchone()
            self.remove(r["id"])
            used -= r["size"]
            gone += 1
        if gone:
            self.log(f"The picture archive is full, so the {'oldest picture' if gone == 1 else f'{gone} oldest pictures'} left it")

    # Describing, while there is nothing else to do

    def undescribed(self):
        """The next picture nobody has described yet. Camera pictures already have their review."""
        if time.time() < self.rest:
            return None
        r = self.db.execute("""SELECT id FROM pictures p WHERE camera=0 AND seen IS NULL AND tries<2 AND
            (SELECT count(*) FROM picture_uses a JOIN picture_uses b ON a.message=b.message WHERE a.picture=p.id AND b.picture<p.id)<? ORDER BY id DESC LIMIT 1""", (DESCRIBED,)).fetchone()
        return r and r[0]

    async def describe(self, ident):
        try:
            text = await self.look([await self.part(ident)], DESCRIBE)
        except (Away, httpx.TransportError):
            self.rest = time.time() + REST
            return
        except Exception:
            self.rest = time.time() + REST
            self.db.execute("UPDATE pictures SET tries=tries+1 WHERE id=?", (ident,))
            return
        self.db.execute("UPDATE pictures SET seen=? WHERE id=?", (firewall.clean(text)[0].strip()[:1200], ident))
        self.index(ident)

    # Finding and looking

    def data(self, ident):
        r = self.db.execute("SELECT data FROM pictures WHERE id=?", (ident,)).fetchone() if type(ident) is int else None
        if not r:
            raise Refused(f"There is no picture {str(ident)[:20]}. Use find_pictures for the ids.")
        return r[0]

    async def part(self, ident):
        return await asyncio.to_thread(for_model, self.data(ident))

    def search(self, query="", before=None, limit=8):
        """Best matches first, or the newest."""
        fields = "p.id,p.t,p.camera,p.name,p.place,p.said,p.answer,p.seen,p.width,p.height"
        before = before if type(before) is int else 2**62
        words = re.findall(r"\w+", str(query or "").lower())[:12]
        if not words:
            rows = self.db.execute(f"SELECT {fields} FROM pictures p WHERE p.id<? ORDER BY p.id DESC LIMIT ?", (before, limit))
        else:
            match = " OR ".join(f'"{w}"' + ("*" if len(w) > 3 else "") for w in words)
            rows = self.db.execute(f"SELECT {fields} FROM picture_index i JOIN pictures p ON p.id=i.rowid WHERE picture_index MATCH ? AND p.id<? ORDER BY bm25(picture_index,3,1) LIMIT ?", (match, before, limit))
        return [dict(r) for r in rows.fetchall()]

    def find(self, args):
        rows = self.search(args.get("query"), args.get("before"))
        if not rows:
            return f"Nothing found among {self.size()[0]} pictures. Try other words, or leave query empty for the newest."
        short = lambda text, n: " ".join((text or "").split())[:n]
        return self.shield.read("Your picture archive", json.dumps(dict(total=self.size()[0], pictures=[{k: v for k, v in dict(
            id=r["id"], when=time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["t"])), file=r["name"], part=r["place"], source="camera" if r["camera"] else "",
            said=short(r["said"], 200), shows=short(r["seen"] or r["answer"], 400)).items() if v} for r in rows]), ensure_ascii=False))

    async def view(self, args):
        ids, question = args.get("pictures"), args.get("question")
        ids = [ids] if type(ids) is int else ids
        if not isinstance(ids, list) or not 1 <= len(ids) <= AT_ONCE or not isinstance(question, str) or not question.strip():
            raise ValueError
        parts = []
        for ident in dict.fromkeys(ids):
            parts += [dict(type="text", text=f"Picture {ident}:"), await self.part(ident)]
        return self.shield.read("What is visible in the picture", await self.look(parts, question.strip()[:2000]))

    async def use(self, name, args):
        return self.find(args) if name == "find_pictures" else await self.view(args)

    def tools(self):
        return TOOLS if self.db.execute("SELECT 1 FROM pictures LIMIT 1").fetchone() else []

    # For the chat window and the owner

    def of(self, message):
        return [dict(r) for r in self.db.execute("SELECT p.id,p.width,p.height FROM picture_uses u JOIN pictures p ON p.id=u.picture WHERE u.message=? ORDER BY p.id", (message,)).fetchall()]

    def owner(self, body):
        command, ident = body.get("command"), body.get("id")
        if command == "list":
            rows = self.search(body.get("query"), body.get("before"), 25)
            count, used = self.size()
            return dict(rows=[{**{k: r[k] for k in ("id", "t", "name", "place", "camera", "width", "height")}, "about": (r["seen"] or r["answer"] or "").strip()[:1200], "said": r["said"].strip()[:400]} for r in rows[:24]],
                more=len(rows) > 24 and not body.get("query"), count=count, used=used, room=ROOM)
        if command == "get":
            return dict(url="data:image/webp;base64," + base64.b64encode(self.data(ident)).decode())
        if command == "delete" and type(ident) is int:
            self.remove(ident)
            self.log("You deleted a picture")
            return True
        raise ValueError
