"""Host side of adopting an OpenClaw or Hermes agent that already runs on this computer.

Reads only. The original is never changed, stopped or moved, and only notes,
memory and skills are copied. Settings files, sign-ins, keys and chat history
stay behind. The console picks an agent by its id and can never name a path.
"""

import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

from engines import names

LIMIT = 20 * 2**20  # everything copied for one agent
FILE = 2**20
FILES = 1000
INSTRUCTIONS = 12000
MOST = 8
SKIP = re.compile(r"(^|[/.])(\.env[^/]*|\.git|node_modules|__pycache__|\.venv|id_rsa[^/]*|credentials?(\.\w+)?|secrets?(\.\w+)?|tokens?(\.\w+)?|auth\.json|[^/]*\.(pem|key|p12|pfx|db|sqlite))(/|$)", re.I)
# What is copied, by engine. SOUL.md is the role, so it becomes the instructions the owner reviews.
NOTES = {
    "openclaw": ("IDENTITY.md", "AGENTS.md", "USER.md", "TOOLS.md", "MEMORY.md", "memory", "skills"),
    "hermes": ("memories/MEMORY.md", "memories/USER.md", "skills"),
}
TARGET = {"openclaw": "/home/node/.openclaw/workspace", "hermes": "/opt/data"}
HOMES = {"openclaw": ".openclaw", "hermes": ".hermes"}


class Folder:
    def __init__(self, root):
        self.root = Path(root)
        self.label = str(root)

    def get(self, name):
        """{relative name: bytes} for one file or folder. Links are never followed."""
        base, out, size = self.root / name, {}, 0
        if base.is_symlink():
            return out
        if base.is_file():
            found = [base]
        elif base.is_dir():
            found = []
            for top, dirs, files in os.walk(base):
                dirs[:] = [d for d in dirs if not (Path(top) / d).is_symlink() and not SKIP.search(d)]
                found += [Path(top) / f for f in files]
                if len(found) > FILES * 4:
                    break
        else:
            return out
        for file in sorted(found):
            rel = file.relative_to(self.root).as_posix()
            if SKIP.search(rel) or file.is_symlink() or not file.is_file():
                continue
            length = file.stat().st_size
            if length > FILE or size + length > LIMIT or len(out) >= FILES:
                continue
            size += length
            out[rel] = file.read_bytes()
        return out

    def at(self, path):
        """Another folder it names, such as an OpenClaw workspace."""
        path = Path(os.path.expanduser(path))
        return Folder(path if path.is_absolute() else self.root / path)


class Container:
    """A container of the owner's own. `docker cp` reads it, running or not."""

    def __init__(self, name, root, hidden):
        self.name, self.root, self.hidden = name, PurePosixPath(root), hidden
        self.label = f"Docker container {name}"

    def get(self, name):
        path = self.root / name
        run = subprocess.run(["docker", "cp", f"{self.name}:{path}", "-"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60, **self.hidden)
        out, size = {}, 0
        if run.returncode:
            return out
        with tarfile.open(fileobj=io.BytesIO(run.stdout)) as tar:
            for member in tar:
                rel = (PurePosixPath(name).parent / member.name).as_posix()
                if (not member.isfile() or ".." in rel.split("/") or rel.startswith("/") or SKIP.search(rel)
                        or member.size > FILE or size + member.size > LIMIT or len(out) >= FILES):
                    continue
                size += member.size
                out[rel] = tar.extractfile(member).read()
        return out

    def at(self, path):
        path = path.replace("~", str(self.root.parent), 1) if path.startswith("~") else path
        return Container(self.name, self.root / path, self.hidden)


def loose(text):
    """OpenClaw's settings may have comments and trailing commas."""
    strings = r'"(?:\\.|[^"\\])*"'
    text = re.sub(strings + r"|//[^\n]*|/\*.*?\*/", lambda m: m[0] if m[0][0] == '"' else " ", text, flags=re.S)
    text = re.sub(strings + r"|,(?=\s*[}\]])", lambda m: m[0] if m[0][0] == '"' else "", text)
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def openclaw(place):
    """Each agent in one OpenClaw installation: (key, name, folder with its notes)."""
    config = place.get("openclaw.json")
    if not config and not place.get("workspace/SOUL.md"):
        return []
    agents = loose(next(iter(config.values()), b"").decode("utf8", "replace")).get("agents")
    agents = agents if isinstance(agents, dict) else {}
    defaults = agents.get("defaults") if isinstance(agents.get("defaults"), dict) else {}
    rows = agents.get("list")
    if not isinstance(rows, list):
        entries = agents.get("entries")
        rows = [{"id": k, **(v if isinstance(v, dict) else {})} for k, v in entries.items()] if isinstance(entries, dict) else []
    rows = [r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)] or [{"id": "main"}]
    first = next((r for r in rows if r.get("default") is True), rows[0])
    out = []
    for row in rows:
        space = row.get("workspace") or (defaults.get("workspace") or "workspace" if row is first else f"workspace-{row['id']}")
        identity = row.get("identity") if isinstance(row.get("identity"), dict) else {}
        name = identity.get("name") or row.get("name")
        if isinstance(space, str):
            out.append((row["id"], name if isinstance(name, str) else "", place.at(space)))
    return out


def hermes(place):
    if not (place.get("SOUL.md") or place.get("config.yaml") or place.get("memories/MEMORY.md")):
        return []
    out = [("main", "", place)]
    if isinstance(place, Folder) and (place.root / "profiles").is_dir():
        out += [(p.name, p.name, Folder(p)) for p in sorted((place.root / "profiles").iterdir()) if p.is_dir() and not p.is_symlink()]
    return out


def homes():
    """Home folders to look in. On Windows this includes Linux systems under WSL."""
    out = [Path.home()]
    if os.name == "nt":
        try:
            listed = subprocess.run(["wsl.exe", "-l", "-q"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
            for distro in listed.stdout.decode("utf-16-le", "ignore").split():
                if distro.startswith("docker-desktop") or not re.fullmatch(r"[\w.-]+", distro):
                    continue
                root = Path(rf"\\wsl.localhost\{distro}")
                out += [root / "root", *(root / "home").iterdir()]
        except (OSError, subprocess.SubprocessError):
            pass  # WSL is not installed or not answering
    return out


def containers(hidden):
    try:
        ids = subprocess.run(["docker", "ps", "-aq"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True,
                             timeout=30, check=True, **hidden).stdout.split()
        if not ids:
            return
        rows = json.loads(subprocess.run(["docker", "inspect", *ids], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, timeout=30, **hidden).stdout or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return
    for row in rows:
        env = dict(e.split("=", 1) for e in row["Config"].get("Env") or [] if "=" in e)
        if any(k.startswith("GENESIS_") for k in env):
            continue  # Resonance runs this one already
        text = f"{row['Name']} {row['Config'].get('Image')}".lower()
        name = row["Name"].lstrip("/")
        if "openclaw" in text or "OPENCLAW_CONFIG_PATH" in env or "OPENCLAW_STATE_DIR" in env:
            config = env.get("OPENCLAW_CONFIG_PATH")
            yield "openclaw", Container(name, env.get("OPENCLAW_STATE_DIR") or (str(PurePosixPath(config).parent) if config else "/home/node/.openclaw"), hidden)
        elif "hermes" in text or "HERMES_HOME" in env:
            yield "hermes", Container(name, env.get("HERMES_HOME") or "/opt/data", hidden)


def places(hidden):
    for home in homes():
        for engine, folder in HOMES.items():
            try:
                if (home / folder).is_dir():
                    yield engine, Folder(home / folder)
            except OSError:
                continue
    yield from containers(hidden)


def candidates(hidden):
    """(public description, engine, folder with its notes) for each agent found."""
    count = 0
    for engine, place in places(hidden):
        try:
            rows = (openclaw if engine == "openclaw" else hermes)(place)
        except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError):
            continue
        for key, name, space in rows:
            if count == MOST:
                return
            try:
                info = describe(engine, place, key, name, space)
            except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError):
                continue
            count += 1
            yield info, engine, space


def describe(engine, place, key, name, space):
    def text(file):
        return next(iter(space.get(file).values()), b"").decode("utf8", "replace").replace("\0", "").strip()

    if not name and engine == "openclaw":
        found = re.search(r"^\W*name\W*:\W*(.+)$", text("IDENTITY.md"), re.I | re.M)
        name = found[1] if found else ""
    name = "".join(c for c in re.sub(r"[*_`]", "", name) if c.isprintable()).strip()[:48]
    files = gather(engine, space)
    return dict(
        id=hashlib.sha256(json.dumps([engine, place.label, key]).encode()).hexdigest()[:32],
        engine=engine,
        name=name or ("Hermes" if engine == "hermes" else "OpenClaw"),
        where=place.label[:200],
        instructions=text("SOUL.md")[:INSTRUCTIONS],
        memory=sum(not f.startswith("skills/") for f in files),
        skills=len({f.split("/SKILL.md")[0] for f in files if f.endswith("/SKILL.md")}),
        bytes=sum(map(len, files.values())),
    )


def bundled(space):
    """Skills that came with Hermes. The new agent has its own copy."""
    text = next(iter(space.get("skills/.bundled_manifest").values()), b"").decode("utf8", "replace")
    return {line.split(":")[0].strip() for line in text.splitlines() if line.strip()}


def gather(engine, space):
    out, size = {}, 0
    ours = bundled(space) if engine == "hermes" else set()
    for part in NOTES[engine]:
        for name, data in space.get(part).items():
            steps = name.split("/")
            if steps[0] == "skills" and (steps[1].startswith(".") or ours & set(steps[1:-1])):
                continue
            if size + len(data) <= LIMIT and len(out) < FILES:
                size += len(data)
                out[name] = data
    return out


def find(hidden):
    return [info for info, _, _ in candidates(hidden)]


def copy(compose, data, hidden, slot, engine, ident):
    """Put one found agent's notes into the new agent. Anything already there is kept as a backup."""
    space = next((s for info, e, s in candidates(hidden) if info["id"] == ident and e == engine), None)
    if not space:
        raise ValueError("That agent is no longer there")
    files = gather(engine, space)
    if not files:
        return
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as tar:
        for name, content in files.items():
            item = tarfile.TarInfo(name)
            item.size, item.mode = len(content), 0o600
            tar.addfile(item, io.BytesIO(content))
    subprocess.run(
        [*compose, "exec", "-T", names(slot, engine), "sh", "-c",
         'umask 077; mkdir -p "$0" && tar -x -f - -C "$0" --no-same-owner --backup=numbered', TARGET[engine]],
        cwd=data, input=packed.getvalue(), stdout=subprocess.DEVNULL, timeout=120, check=True, **hidden)
