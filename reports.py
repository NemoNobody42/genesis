"""Problem reports. Writes the technical part of a report and sends nothing.

The owner sees and can edit the text, then submits it on GitHub themselves.
Only the kind and place of an error are kept, never its message: that could
hold something from a chat or a connection.
"""

import asyncio
import collections
import json
import re
import time
import traceback
from pathlib import Path

from fastapi import HTTPException

from engines import CATALOG
from update_host import REPO, VERSION

HERE = Path(__file__).resolve().parent
PRIVATE = [
    (r"-----BEGIN.*?(-----END[^-]*-----|$)", "[key]"),
    (r"(?i)\b(bearer|token|key|password|secret)(\s*[=:]\s*|\s+)\S+", r"\1 [hidden]"),
    (r"[\w.+-]+@[\w-]+(\.[\w-]+)+", "[email]"),
    (r"(?i)\b(https?|wss?)://(?!github\.com/NemoNobody42/)[^\s\"'<>)]+", "[address]"),
    (r"(?i)([a-z]:)?[\\/]+(users|home)[\\/]+[^\\/\s:]+", "[home]"),
    (r"\b\d{1,3}(\.\d{1,3}){3}\b", "[address]"),
    (r"(?i)\b(?:[0-9a-f]{0,4}:){3,7}[0-9a-f]{0,4}\b", "[address]"),
    (r"\b[\w-]+\.(local|lan|home|internal)\b", "[address]"),
    (r"\b(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{24,}\b", "[hidden]"),
]


def clean(text, names=()):
    """Take out what could identify the owner or open something."""
    for pattern, instead in PRIVATE:
        text = re.sub(pattern, instead, text, flags=re.S)
    for name in sorted({n.strip() for n in names if n and len(n.strip()) > 1}, key=len, reverse=True):
        text = re.sub(rf"(?i)(?<!\w){re.escape(name)}(?!\w)", "[name]", text)
    return text


class Reports:
    def __init__(self):
        self.recent = collections.deque(maxlen=12)

    def note(self, method, path, problem):
        """Remember a failed request by its route and where in our code it broke."""
        # Everything after the first two parts can be an id or a name.
        route = "/".join(path.split("/")[:4])
        if isinstance(problem, BaseException):
            ours = [f for f in traceback.extract_tb(problem.__traceback__) if Path(f.filename).parent == HERE]
            problem = type(problem).__name__ + (f" at {Path(ours[-1].filename).name}:{ours[-1].lineno}" if ours else "")
        self.recent.append((time.time(), f"{method} {route}: {problem}"))


def install(app, reports, state, keys, forward):
    def read(name):
        try:
            return json.loads((state / name).read_text(encoding="utf8"))
        except (OSError, ValueError):
            return {}

    @app.post("/api/report")
    async def write(body: dict):
        errors, browser, servers = body.get("errors", []), body.get("browser", ""), body.get("servers", [0, 0])
        if (not isinstance(errors, list) or len(errors) > 10 or not all(isinstance(e, str) for e in errors)
                or not isinstance(browser, str) or not isinstance(servers, list) or [type(n) for n in servers] != [int, int]):
            raise HTTPException(400, "Invalid report")
        replies = await asyncio.gather(*(forward(i, "status", {}) for i in keys))
        agents = [d for d in (json.loads(r.body) for r in replies if r.status_code == 200) if d.get("name")]
        engines = collections.Counter(CATALOG.get(a.get("engine"), {}).get("title", "Resonance") for a in agents)
        host = read("updater-status.json")
        online = host.get("seen", 0) > time.time() - 90
        lines = [
            f"Resonance {VERSION}",
            f"Computer: {host.get('system') or 'unknown'}, helper {'running' if online else 'not running'}",
            f"Browser: {browser[:160] or 'unknown'}",
            f"Agents: {', '.join(f'{n} on {e}' for e, n in engines.items()) or 'none'}"
            f"{', ' + str(sum(not a.get('active') for a in agents)) + ' paused' if agents else ''}"
            f"{', ' + str(sum(r.status_code != 200 for r in replies)) + ' not responding' if any(r.status_code != 200 for r in replies) else ''}",
            f"Model servers: {servers[0]} of {servers[1]} connected",
        ]
        problems = [f"- {time.strftime('%H:%M', time.gmtime(t))} UTC {text}" for t, text in reports.recent]
        problems += ["- In the page: " + " ".join(e.split())[:300] for e in errors]
        lines += ["Recent problems:", *problems] if problems else ["Recent problems: none recorded"]
        names = [a["name"] for a in agents] + [read("profile.json").get("name", "")]
        return {"details": "\n".join(clean(line, names) for line in lines), "url": f"https://github.com/{REPO}/issues/new"}
