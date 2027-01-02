"""Emoji reactions in the chat, in both directions.

Modeled on Noesis. The owner reacts to an agent's messages, an agent reacts to the message it is answering or to an earlier
one of the owner. One for each person and message: a new one replaces it, the same one again takes it back.
A reaction never starts any work. The agent reads about it with its next message, so it costs nothing by itself.
"""

from firewall import Refused

KINDS = {"like": "\U0001f44d", "heart": "\u2764\ufe0f", "care": "\U0001fac2", "laugh": "\U0001f602", "cry": "\U0001f622", "mad": "\U0001f620"}
OWNER, ME = "owner", "me"
WHO = ("chat", "manage", "agent", "reply")  # tasks that answer somebody's message

REACT = dict(type="function", function=dict(
    name="react",
    description="Put an emoji reaction on the message you are answering, the way a friend would: only when it stands out. Most messages get none, and a reaction never replaces an answer the owner needs. "
    "like: seen and agreed, good when another agent's message needs no reply. heart: something personal or a milestone. care: they are tired, stressed or hurting. laugh: it is really funny. "
    "cry: moving or sad news. mad: something unfair happened to them, never at them. none takes yours back. For an earlier message of the owner, give a few exact words of it as quote.",
    parameters=dict(type="object", required=["reaction"], properties=dict(
        reaction=dict(type="string", enum=[*KINDS, "none"]),
        quote=dict(type="string", description="A few exact words from an earlier message of the owner")))))


def known(kind):
    """The kind, or None to take a reaction back."""
    if kind in (None, "none"):
        return None
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError
    return kind


def snippet(text, limit=120):
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + "\u2026"


class Reactions:
    def __init__(self, db, get, put):
        self.db, self.get, self.put = db, get, put
        self.asked = None  # the message being answered
        db.execute("CREATE TABLE IF NOT EXISTS reactions(message INTEGER, who TEXT, kind TEXT, seen INTEGER DEFAULT 0, PRIMARY KEY(message,who)) WITHOUT ROWID")

    def set(self, message, who, kind, seen=0):
        if kind:
            self.db.execute("INSERT OR REPLACE INTO reactions VALUES (?,?,?,?)", (message, who, kind, seen))
        else:
            self.db.execute("DELETE FROM reactions WHERE message=? AND who=?", (message, who))

    def of(self, message):
        return {r[0]: KINDS[r[1]] for r in self.db.execute("SELECT who,kind FROM reactions WHERE message=? ORDER BY who", (message,)) if r[1] in KINDS}

    def clear(self):
        self.db.execute("DELETE FROM reactions")

    def owner(self, body):
        """The owner's choice under one of the agent's messages."""
        ident, kind = body.get("id"), known(body.get("kind"))
        if type(ident) is not int or not self.db.execute("SELECT 1 FROM history WHERE id=? AND role='assistant'", (ident,)).fetchone():
            raise ValueError
        self.set(ident, OWNER, kind)
        return dict(reactions=self.of(ident))

    def use(self, args):
        """The agent's own. Returns what to tell it, and the kind if the message came from another agent."""
        kind, quote = known(args.get("reaction")), args.get("quote")
        row = self.db.execute("SELECT id,text,origin FROM history WHERE id=?", (self.asked or 0,)).fetchone()
        if quote is not None and str(quote).strip():
            if row and row["origin"] in ("agent", "reply"):
                raise Refused("While you answer another agent, react only to its message. Leave quote out.")
            row = self.db.execute("SELECT id,text,origin FROM history WHERE role='user' AND origin='chat' AND instr(lower(text),lower(?))>0 ORDER BY id DESC LIMIT 1", (str(quote).strip()[:300],)).fetchone()
            if not row:
                raise Refused("No message of the owner has these words. Leave quote out to react to the one you are answering.")
        if not row or row["origin"] not in WHO:
            raise Refused("There is no message to react to here.")
        self.set(row["id"], ME, kind, 1)
        return (f'{KINDS[kind]} is on "{snippet(row["text"][-400:], 80)}".' if kind else "Your reaction is gone."), row["origin"] in ("agent", "reply"), kind

    def heard(self, name, kind, text):
        """Another agent reacted to what this one wrote."""
        kind = known(kind)
        row = self.db.execute("SELECT id FROM history WHERE role='assistant' AND text=? ORDER BY id DESC LIMIT 1", (text,)).fetchone()
        if row:
            self.set(row["id"], name, kind, 1)
        felt = [f for f in self.get("felt", []) if (f[0], f[2]) != (name, snippet(text))]
        self.put("felt", (felt + [[name, kind, snippet(text)]] if kind else felt)[-10:])

    def note(self, origin, name=""):
        """What is new since the last turn, for the agent alone. Told once."""
        said = []
        if origin in ("chat", "manage"):
            rows = self.db.execute("SELECT r.message,r.kind,h.text FROM reactions r JOIN history h ON h.id=r.message WHERE r.who=? AND r.seen=0 ORDER BY r.message DESC LIMIT 6", (OWNER,)).fetchall()
            said += [f'the owner put {KINDS[r["kind"]]} on "{snippet(r["text"])}"' for r in reversed(rows)]
            self.db.execute("UPDATE reactions SET seen=1 WHERE who=?", (OWNER,))
        felt = self.get("felt", [])
        mine = [f for f in felt if origin in ("chat", "manage") or f[0] == name]
        said += [f'{f[0]}, another agent, put {KINDS[f[1]]} on "{f[2]}"' for f in mine]
        if mine:
            self.put("felt", [f for f in felt if f not in mine])
        return "[Resonance: since your last turn " + "; ".join(said) + ". A reaction is not a question. Mention it only if you want to.]" if said else ""
