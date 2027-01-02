"""The Resonance handbook. The owner reads it in the app, and agents look things up in the same text."""

import re
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).with_name("handbook.md")
SMALL = set("a an and are as at be by can do does for from get how i if in is it its make me my of on or set that the this to up use want what when which will with you your".split())
# Words owners use for things the handbook calls something else.
SAME = {
    "bot": "agent", "bots": "agent", "assistant": "agent", "web": "internet", "online": "internet", "browse": "internet",
    "google": "search", "plugin": "tool", "plugins": "tool", "skill": "tool", "light": "device", "lights": "device",
    "smart": "device", "ha": "assistant", "cron": "schedule", "daily": "schedule", "timer": "schedule", "repeat": "schedule",
    "llm": "model", "ollama": "model", "import": "adopt", "existing": "adopt", "broken": "troubleshooting", "error": "troubleshooting",
    "cancel": "stop", "permission": "approval", "talk": "message", "team": "overseer", "genesis": "resonance", "prompt": "instructions", "role": "instructions",
}

# Pages an agent can link to in chat, and how the owner gets there by hand.
PAGES = {
    "overview": ("Overview", "the logo or Overview in the sidebar"), "approvals": ("Approvals", "sidebar"), "comms": ("Communications", "sidebar"),
    "insights": ("Insights", "sidebar"), "guided": ("Set up an agent", "Deploy agent in the sidebar"), "templates": ("Templates", "sidebar"),
    "handbook": ("Handbook", "sidebar"), "settings": ("Settings", "sidebar"), "connections": ("Connections", "Settings, Connections, Choose who uses them"),
    "machines": ("Machines", "Settings, Machines, Manage machines"), "endpoints": ("Endpoints", "Settings, Inference, Manage endpoints"),
    "control": ("Overseer access", "Settings, Overseer, Manage access"), "updates": ("Updates", "Settings, Updates"), "backups": ("Backups", "Settings, Backups"),
}

# Every agent is told this, so it never has to guess where a button is.
MAP = (
    "\nThe app you run in is called Resonance. It was called Genesis before, so older messages and instructions that say Genesis mean Resonance."
    " When you tell the owner where to click in Resonance, use only real names. The pages, with the way there: "
    + "; ".join(f"[{name}](#{at}): {way}" for at, (name, way) in PAGES.items())
    + ". You can link to a page: write it exactly like that, such as [Machines](#machines), and the owner can select it. An agent's own page is [its name](#agent/its name/Tools), and Tools can also be Chat, Memory, Protocols or Activity."
    " Whenever you send the owner to a page, give the link and the way there. An agent's page has Chat, Tools, Memory, Protocols"
    " and Activity, with Settings beside its name. To delete an agent: select it in the sidebar, then Settings, then Delete agent, and type its name."
    " Look up any other path with the handbook tool first. If you cannot find it, say so. Never invent a path."
    " If two agents share a name, say which one you mean by its slot and engine."
)


@lru_cache(1)
def pages():
    """[{title, summary, sections: [{title, text}]}] in book order."""
    out = []
    for part in re.split(r"^# ", FILE.read_text(encoding="utf8"), flags=re.M)[1:]:
        title, _, body = part.partition("\n")
        first, *rest = re.split(r"^## ", body, flags=re.M)
        summary, _, intro = first.strip().partition("\n")
        sections = [dict(title="", text=intro.strip())] if intro.strip() else []
        for piece in rest:
            head, _, text = piece.partition("\n")
            sections.append(dict(title=head.strip(), text=text.strip()))
        out.append(dict(title=title.strip(), summary=summary.strip(), sections=sections))
    return out


def stems(text):
    found = []
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word in SMALL:
            continue
        found += [stem(word)] + ([stem(SAME[word])] if word in SAME else [])
    return found


def stem(word):
    for end in ("ing", "ies", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 3:
            return word[: -len(end)] + ("y" if end == "ies" else "")
    return word


def look_up(query="", limit=3, size=5000):
    """Plain text for an agent: the best sections for a topic, or the contents without one."""
    if not isinstance(query, str):
        raise ValueError
    contents = "\n".join(f"- {p['title']}: {p['summary']}" for p in pages())
    wanted = set(stems(query[:300]))
    if not wanted:
        return "Handbook pages. Ask again with a topic to read one.\n" + contents
    ranked = []
    for p in pages():
        name, about = set(stems(p["title"])), set(stems(p["summary"]))
        for s in p["sections"]:
            body = stems(s["text"])
            score = sum(
                6 * (w in name) + 5 * (w in stems(s["title"])) + 2 * (w in about) + min(3, body.count(w)) for w in wanted)
            if score:
                ranked.append((score, p, s))
    if not ranked:
        return "Nothing in the handbook matches. These are its pages:\n" + contents
    ranked.sort(key=lambda r: -r[0])
    out = "From the Resonance handbook. Answer from this in your own words and name the page for more detail.\n"
    for _, p, s in ranked[:limit]:
        piece = f"\n## {p['title']}{': ' + s['title'] if s['title'] else ''}\n{s['text']}\n"
        if len(out) + len(piece) > size:
            break
        out += piece
    return out


def install(app):
    @app.get("/api/handbook")
    async def read():
        return pages()
