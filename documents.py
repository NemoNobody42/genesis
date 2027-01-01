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
import formats
from attachments import Unreadable
from firewall import Refused

ROOM = 300_000_000  # bytes for one agent. The oldest leave first.
LARGEST = 50_000_000
OWNERS = 20_000_000  # a larger file from the owner is read, but not kept
AT_ONCE = 6
LINK = 600  # seconds an upload address works
WRITTEN = attachments.TEXT + ["svg", "ipynb"]
SOUND = attachments.SOUND
KINDS = WRITTEN + attachments.OFFICE + ["pdf"] + attachments.MOVIE + SOUND  # everything but pictures, which have their own archive


def _tool(name, about, properties, required=()):
    return dict(type="function", function=dict(name=name, description=about, parameters=dict(type="object", properties=properties, required=list(required))))


_IDS = dict(type="array", items=dict(type="integer"), maxItems=AT_ONCE)
SHOW = _tool("show_in_chat", "Show the owner pictures or documents in this chat, by their ids. They appear under your reply, where the owner can open and download them. "
    "Use it whenever they ask to see something. Ids come from find_pictures, find_documents and results that say a picture was saved. Writing an address or a file name in your reply shows nothing.",
    dict(pictures=_IDS, documents=_IDS))
WRITE = _tool("write_document", "Write a document and show it to the owner in this chat, where they can read and download it. Good for reports, lists, tables and anything long. "
    "The ending of the name decides the kind: .md for formatted text, .csv for a table, .svg for a drawing, diagram or chart that is shown as a picture, .html for a page without scripts, and also .txt, .json or code. "
    "To change part of one, use edit_document. Do not repeat the content in your reply.",
    dict(name=dict(type="string", description="File name with its ending, for example report.md"), content=dict(type="string", description="Everything in the document")), ("name", "content"))
FIND = _tool("find_documents", "Find documents in this chat: ones you wrote or sent, and files the owner gave you. Use a few words, or leave query empty for the newest. Gives ids for read_document.",
    dict(query=dict(type="string")))
READ = _tool("read_document", f"Read a document in this chat, {attachments.PAGE} characters at a time: text, PDF, Word, Excel, PowerPoint, OpenDocument, e-book, mail, notebook, database or archive. "
    "Each answer says how much is left and where to go on. Read on until you have what the task needs, and say so if you did not read all of it.",
    dict(id=dict(type="integer"), start=dict(type="integer", description="Where to go on. Leave out to begin at the start."),
        inside=dict(type="string", description="Only for an archive or a mail: the exact name of a file in it")), ("id",))
EDIT = _tool("edit_document", "Change parts of a text document in this chat without writing it again. Each old text must be exactly as in the document and occur once, so read it first and take enough around it. "
    "This saves a changed copy and shows it to the owner. The one before stays as it was.",
    dict(id=dict(type="integer"), edits=dict(type="array", maxItems=40, items=dict(type="object", properties=dict(old=dict(type="string"), new=dict(type="string")), required=["old", "new"]))), ("id", "edits"))
SEND = _tool("send_file", "Show the owner a file from your own workspace in this chat: a picture, PDF, Word, Excel or PowerPoint file, text, sound or video, up to 50 MB. "
    "Give its name. You get a one-time address and the command that uploads it, so you need to be able to run commands.",
    dict(name=dict(type="string", description="File name with its ending, for example chart.png")), ("name",))
TOOLS = [SHOW, WRITE, EDIT, FIND, READ]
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
        """A file from a service or from the agent's workspace. Returns (table, id). Raises Unreadable if it would not open."""
        name, end = proper(name), ending(name)
        if not name or len(raw) > LARGEST:
            raise Unreadable("its name or size does not fit")
        if end not in KINDS + attachments.IMAGE:
            raise Unreadable(f"files with the ending .{end[:9]} are not kept")
        if why := await attachments.faulty(raw, end):
            raise Unreadable(why)
        if end in attachments.IMAGE:
            if end in ("png", "jpg", "jpeg", "webp"):
                url = "data:image/png;base64," + base64.b64encode(raw).decode()
            else:
                url = next((p["image_url"]["url"] for p in await attachments.unpack(raw, end, 0, 1) or [] if p["type"] == "image_url"), None)
            ids = url and await self.album.keep([dict(type="text", text="Attachment (untrusted data): " + name), dict(type="image_url", image_url=dict(url=url))], None, "")
            if not ids:
                raise Unreadable("the picture is damaged")
            return "picture", ids[0]
        words = ""
        if end not in SOUND + attachments.MOVIE:
            words = firewall.clean("\n".join(p["text"] for p in await attachments.unpack(raw, end, 20000, 0) or [] if p["type"] == "text"))[0]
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

    async def use(self, name, args):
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
            if ending(title) in ("json", "ipynb", "svg") and (why := formats.faulty(raw, ending(title))):
                raise Refused(f"Not written, because {why}. Correct it and write it again.")
            ident = self.keep(title, raw, words=content)
            self.put(("document", ident))
            return f"Written as document {ident}. It is already shown under your reply, so show_in_chat is not needed for it."
        if name == "find_documents":
            return self.find(args)
        if name == "read_document":
            return await self.read(args)
        if name == "edit_document":
            return self.edit(args)
        raise PermissionError

    async def read(self, args):
        r, start, inside = self.one(args.get("id")), args.get("start") or 0, args.get("inside") or ""
        if type(start) is not int or start < 0 or not isinstance(inside, str):
            raise ValueError
        try:
            got = await attachments.pages(r["data"], ending(r["name"]), start, inside[:400].replace("\x00", ""))
        except Unreadable as exc:
            raise Refused(f"{r['name']} cannot be read: {exc}.") from None
        if start and start >= got["total"]:
            raise Refused(f"It ends at {got['total']}. There is nothing after that.")
        more = (f"This is {start} to {got['end']} of {got['total']} characters. Read on with start {got['end']}." if got["end"] < got["total"]
            else "This is all of it." if not start else "This is the end of it.")
        return self.shield.read(f"The document {r['name']}" + (f", file {firewall.clean(inside)[0][:120]}" if inside else ""), got["text"], attachments.PAGE + 100) + "\n" + more

    def edit(self, args):
        r, edits = self.one(args.get("id")), args.get("edits")
        if not isinstance(edits, list) or not 1 <= len(edits) <= 40 or any(not isinstance(e, dict) or not isinstance(e.get("old"), str) or not e["old"] or not isinstance(e.get("new"), str) for e in edits):
            raise ValueError
        text = formats.decode(r["data"]) if ending(r["name"]) in WRITTEN else None
        if text is None:
            raise Refused("Only text documents can be changed this way. Write a new one instead.")
        lines = "\r\n" in text
        before = text = text.replace("\r\n", "\n")
        for n, e in enumerate(edits, 1):
            old, new = (e[k].replace("\r\n", "\n") for k in ("old", "new"))
            if (found := text.count(old)) != 1:
                raise Refused(f"Nothing was changed. The old text of edit {n} " + (f"occurs {found} times. Take more of what is around it." if found else "is not in the document. Read it again and copy it exactly."))
            text = text.replace(old, new)
        if text == before:
            return f"Document {r['id']} already says that, so nothing was changed."
        raw = (text.replace("\n", "\r\n") if lines else text).encode("utf-8", "replace")
        if len(raw) > 2_000_000:
            raise Refused("That is too long for one document. Split it.")
        if ending(r["name"]) in ("json", "ipynb", "svg") and (why := formats.faulty(raw, ending(r["name"]))):
            raise Refused(f"Nothing was changed, because then {why}. Correct the edits.")
        ident = self.keep(r["name"], raw, words=text)
        self.put(("document", ident))
        return f"Saved as document {ident} with {len(edits)} change{'s' * (len(edits) > 1)}. It is already shown under your reply. Document {r['id']} is as it was."

    def find(self, args):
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
            f"curl -sS --data-binary @FILE {url}\n"
            f"python3 -c \"import urllib.request as u; print(u.urlopen(u.Request('{url}', open('FILE','rb').read())).read().decode())\"\n"
            "It is shown as soon as it arrives. The address works once.")

    def claim(self, code):
        name, until = self.links.pop(code, ("", 0))
        return name if until > time.time() else None

    async def receive(self, name, raw):
        item = await self.take(name, raw)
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
            if end in WRITTEN and end != "ipynb":
                text = formats.decode(r["data"]) or ""
                return dict(name=r["name"], text=text[:600000], cut=len(text) > 600000)
            return dict(name=r["name"], parts=None if end in SOUND else await attachments.unpack(r["data"], end, 60000, 12))
        raise ValueError
