"""What an agent shows the owner: pictures from its archive, and documents it wrote, made or was given.

Everything here ends up in the agent's own chat and nowhere else. A tool call only puts things on a list. They
appear under the reply the agent is writing, or in a message of their own when it is not writing one.
"""
import base64
import json
import re
import secrets
import time

import attachments
import firewall
from firewall import Refused

ROOM = 300_000_000  # bytes for one agent. The oldest leave first.
LARGEST = 50_000_000
OWNERS = 20_000_000  # a larger file from the owner is read, but not kept
AT_ONCE = 6
LINK = 600  # seconds an upload address works
WRITTEN = [e for e in attachments.TEXT] + ["svg"]
SOUND = "mp3 wav ogg m4a flac".split()
KINDS = WRITTEN + attachments.OFFICE + ["pdf"] + attachments.MOVIE + SOUND  # everything but pictures, which have their own archive


def _tool(name, about, properties, required=()):
    return dict(type="function", function=dict(name=name, description=about, parameters=dict(type="object", properties=properties, required=list(required))))


_IDS = dict(type="array", items=dict(type="integer"), maxItems=AT_ONCE)
SHOW = _tool("show_in_chat", "Show the owner pictures or documents in this chat, by their ids. They appear under your reply, where the owner can open and download them. "
    "Use it whenever they ask to see something. Ids come from find_pictures, find_documents and results that say a picture was saved. Writing an address or a file name in your reply shows nothing.",
    dict(pictures=_IDS, documents=_IDS))
WRITE = _tool("write_document", "Write a document and show it to the owner in this chat, where they can read and download it. Good for reports, lists, tables and anything long. "
    "The ending of the name decides the kind: .md for formatted text, .csv for a table, .svg for a drawing, diagram or chart that is shown as a picture, .html for a page without scripts, and also .txt, .json or code. "
    "To change one, write it again with the whole new content. Do not repeat the content in your reply.",
    dict(name=dict(type="string", description="File name with its ending, for example report.md"), content=dict(type="string", description="Everything in the document")), ("name", "content"))
FIND = _tool("find_documents", "Find documents in this chat: ones you wrote or sent, and files the owner gave you. Use a few words, or leave query empty for the newest. Give an id instead to read that one.",
    dict(query=dict(type="string"), id=dict(type="integer")))
SEND = _tool("send_file", "Show the owner a file from your own workspace in this chat: a picture, PDF, Word, Excel or PowerPoint file, text, sound or video, up to 50 MB. "
    "Give its name. You get a one-time address and the command that uploads it, so you need to be able to run commands.",
    dict(name=dict(type="string", description="File name with its ending, for example chart.png")), ("name",))
TOOLS = [SHOW, WRITE, FIND]
NAMES = {t["function"]["name"] for t in [*TOOLS, SEND]}


def ending(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def proper(name):
    """A file name that is safe to show and to save under."""
    name = firewall.clean(str(name or ""))[0].replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r'[\x00-\x1f<>:"|?*]', "", name).strip(" .")
    stem, _, end = name.rpartition(".")
    return f"{stem[:100]}.{end}" if stem and len(end) < 9 else ""


class Documents:
    most = LARGEST

    def __init__(self, db, log, shield, album, say):
        self.db, self.log, self.shield, self.album, self.say = db, log, shield, album, say
        self.waiting = []  # what the next reply shows, as (table, id)
        self.links = {}
        db.executescript("""
CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER, name TEXT, mine INTEGER, words TEXT, size INTEGER, data BLOB);
CREATE TABLE IF NOT EXISTS document_uses(message INTEGER, document INTEGER, PRIMARY KEY(message, document)) WITHOUT ROWID;
""")

    # Keeping

    def keep(self, name, raw, mine=True, words=""):
        ident = self.db.execute("INSERT INTO documents(t,name,mine,words,size,data) VALUES (?,?,?,?,?,?)",
            (int(time.time()), name, int(mine), words[:20000], len(raw), raw)).lastrowid
        _, used = self.size()
        while used > ROOM:
            r = self.db.execute("SELECT id,size FROM documents ORDER BY id LIMIT 1").fetchone()
            self.remove(r["id"])
            used -= r["size"]
            self.log("The document store is full, so the oldest document left it")
        return ident

    async def take(self, name, raw):
        """A file from a service or from the agent's workspace. Returns (table, id), or None if it cannot be read."""
        name, end = proper(name), ending(name)
        if not name or not raw or len(raw) > LARGEST:
            return None
        if end in attachments.IMAGE:
            if end in ("png", "jpg", "jpeg", "webp"):
                url = "data:image/png;base64," + base64.b64encode(raw).decode()
            else:
                url = next((p["image_url"]["url"] for p in await attachments.unpack(raw, end, 0, 1) or [] if p["type"] == "image_url"), None)
            ids = url and await self.album.keep([dict(type="text", text="Attachment (untrusted data): " + name), dict(type="image_url", image_url=dict(url=url))], None, "")
            return ("picture", ids[0]) if ids else None
        if end not in KINDS:
            return None
        words = ""
        if end in WRITTEN:
            words = firewall.clean(raw[:80000].decode("utf-8", "replace"))[0]
        elif end in attachments.OFFICE + ["pdf"]:
            words = "\n".join(p["text"] for p in await attachments.unpack(raw, end, 20000, 0) or [] if p["type"] == "text")
        return "document", self.keep(name, raw, words=words)

    def size(self):
        return tuple(self.db.execute("SELECT count(*),coalesce(sum(size),0) FROM documents").fetchone())

    def remove(self, ident):
        self.db.execute("DELETE FROM documents WHERE id=?", (ident,))
        self.db.execute("DELETE FROM document_uses WHERE document=?", (ident,))

    def clear(self):
        self.waiting, self.links = [], {}
        for table in ("documents", "document_uses"):
            self.db.execute("DELETE FROM " + table)

    def one(self, ident):
        r = self.db.execute("SELECT * FROM documents WHERE id=?", (ident,)).fetchone() if type(ident) is int else None
        if not r:
            raise Refused(f"There is no document {str(ident)[:20]}. Use find_documents for the ids.")
        return r

    def search(self, query="", before=None, limit=10):
        fields, before = "id,t,name,mine,size,substr(words,1,300) AS words", before if type(before) is int else 2**62
        words = re.findall(r"\w+", str(query or "").lower())[:12]
        if not words:
            return [dict(r) for r in self.db.execute(f"SELECT {fields} FROM documents WHERE id<? ORDER BY id DESC LIMIT ?", (before, limit)).fetchall()]
        score = "+".join("3*(instr(lower(name),?)>0)+(instr(lower(words),?)>0)" for _ in words)
        return [dict(r) for r in self.db.execute(f"SELECT {fields},{score} AS score FROM documents WHERE score>0 AND id<? ORDER BY score DESC,id DESC LIMIT ?",
            (*(w for word in words for w in (word, word)), before, limit)).fetchall()]

    # Showing

    def put(self, *items):
        """Show these with the reply being written, or at once when there is none."""
        fresh = [i for i in items if i not in self.waiting]
        if len(self.waiting) + len(fresh) > 12:
            raise Refused("Twelve things already wait to be shown with this reply. Finish it first.")
        self.waiting += fresh
        self.say()

    def attach(self, message):
        for table, ident in self.waiting:
            self.db.execute(f"INSERT OR IGNORE INTO {table}_uses VALUES (?,?)", (message, ident))
        self.waiting = []

    def names(self):
        """What is waiting, in words, for a message that has nothing else to say."""
        return ", ".join(self.one(i)["name"] if t == "document" else "A picture" for t, i in self.waiting)

    def use(self, name, args):
        if name == "show_in_chat":
            lists = [args.get(k) or [] for k in ("pictures", "documents")]
            lists = [[x] if type(x) is int else x for x in lists]
            if not any(lists) or any(not isinstance(x, list) or len(x) > AT_ONCE for x in lists):
                raise ValueError
            for ident in lists[0]:
                self.album.data(ident)
            for ident in lists[1]:
                self.one(ident)
            self.put(*[("picture", i) for i in lists[0]], *[("document", i) for i in lists[1]])
            return "Shown. The owner sees it under your reply."
        if name == "write_document":
            title, content = proper(args.get("name")), args.get("content")
            if ending(title) not in WRITTEN:
                raise Refused("Give a name with an ending you can write: " + ", ".join(WRITTEN) + ".")
            if not isinstance(content, str) or not content.strip():
                raise ValueError
            raw = content.encode("utf-8", "replace")
            if len(raw) > 2_000_000:
                raise Refused("That is too long for one document. Split it.")
            ident = self.keep(title, raw, words=content)
            self.put(("document", ident))
            return f"Written as document {ident}. It is already shown under your reply, so show_in_chat is not needed for it."
        if name == "find_documents":
            return self.find(args)
        raise PermissionError

    def find(self, args):
        if args.get("id") is not None:
            r = self.one(args["id"])
            return self.shield.read("The document " + r["name"], r["words"] or "There is no text in it.")
        rows = self.search(args.get("query"))
        if not rows:
            return f"Nothing found among {self.size()[0]} documents. Try other words, or leave query empty for the newest."
        return self.shield.read("Your documents", json.dumps([dict(id=r["id"], name=r["name"], when=time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["t"])),
            by="you" if r["mine"] else "the owner", starts=" ".join(r["words"].split())[:160]) for r in rows], ensure_ascii=False))

    # Files from an engine's own workspace

    def link(self, args, base):
        name = proper(args.get("name"))
        if ending(name) not in KINDS + attachments.IMAGE:
            raise Refused("Give the file's name with one of these endings: " + ", ".join(attachments.IMAGE + KINDS) + ".")
        now = time.time()
        self.links = {k: v for k, v in self.links.items() if v[1] > now}
        if len(self.links) >= 20:
            raise Refused("Too many uploads are open. Use one of the addresses you have.")
        code = secrets.token_urlsafe(24)
        self.links[code] = name, now + LINK
        url = f"{base}/send/{code}"
        return (f"Upload {name} within {LINK // 60} minutes with one of these commands, putting its real path in place of FILE:\n"
            f"curl -fsS --data-binary @FILE {url}\n"
            f"python3 -c \"import urllib.request as u; print(u.urlopen(u.Request('{url}', open('FILE','rb').read())).read().decode())\"\n"
            "It is shown as soon as it arrives. The address works once.")

    def claim(self, code):
        name, until = self.links.pop(code, ("", 0))
        return name if until > time.time() else None

    async def receive(self, name, raw):
        item = await self.take(name, raw)
        if not item:
            return None
        self.put(item)
        return item

    # For the chat window and the owner

    def of(self, message):
        return [dict(r) for r in self.db.execute("SELECT d.id,d.name,d.size FROM document_uses u JOIN documents d ON d.id=u.document WHERE u.message=? ORDER BY d.id", (message,)).fetchall()]

    async def owner(self, body):
        command, ident = body.get("command"), body.get("id")
        if command == "list":
            rows = self.search(body.get("query"), body.get("before"), 25)
            count, used = self.size()
            return dict(rows=[{k: r[k] for k in ("id", "t", "name", "mine", "size")} for r in rows[:24]], more=len(rows) > 24 and not body.get("query"), count=count, used=used, room=ROOM)
        if command == "delete" and type(ident) is int:
            self.remove(ident)
            self.log("You deleted a document")
            return True
        r = self.one(ident)
        if command == "get":
            return dict(name=r["name"], data=base64.b64encode(r["data"]).decode())
        if command == "view":
            end = ending(r["name"])
            if end in WRITTEN:
                return dict(name=r["name"], text=r["data"][:600000].decode("utf-8-sig", "replace"), cut=len(r["data"]) > 600000)
            return dict(name=r["name"], parts=None if end in SOUND else await attachments.unpack(r["data"], end, 60000, 12))
        raise ValueError
