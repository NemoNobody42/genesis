"""Resonance connector: lets agents on this machine work in a Resonance on another one.

It calls out to your Resonance and opens no port. Resonance can only use what is listed by
`status`: engines it installs in Docker, known agent programs found here, and what you add
yourself with `add`. It cannot name a program, an image or a file.

    pair ADDRESS CODE [--name NAME]   connect this machine, with a code from Resonance
    status                            what is connected and what Resonance may use here
    add NAME -- COMMAND [ARGS]        offer another agent program that speaks ACP
    add NAME --chat URL [--model M]   offer an OpenAI-style chat on this machine
    add NAME --a2a URL                offer an A2A agent on this machine
    folder AGENT PATH                 where a program works (the default is its own empty folder)
    remove NAME                       stop offering one you added
    update                            get the version your Resonance has
    leave                             disconnect this machine and remove the connector
    run                               run in this window, for troubleshooting
"""

import contextlib
import ipaddress
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import host_usage
import speak
from engines import CATALOG, access

WINDOWS = os.name == "nt"
HOME = Path(os.getenv("GENESIS_CONNECTOR_HOME") or Path.home() / ".genesis-connector")
# The commands below write settings.json. The running connector writes only the other two.
SETTINGS, AGENTS, MEMORY, FILE = (HOME / n for n in ("settings.json", "agents.json", "sessions.json", "genesis-connector.pyz"))
HIDDEN = dict(creationflags=subprocess.CREATE_NO_WINDOW) if WINDOWS else {}
# Engines this connector installs in Docker. Antigravity runs on Resonance's own image, so here it is the program below.
BOXED = {k: v for k, v in CATALOG.items() if not v.get("ours")}
# Agents with an ACP mode, and how each is started. Resonance picks by the first word only.
PROGRAMS = {
    "grok": ("Grok Build", ["grok", "agent", "stdio"]),
    "claude": ("Claude Code", ["claude-agent-acp"]),
    "codex": ("Codex", ["codex-acp"]),
    "gemini": ("Gemini CLI", ["gemini", "--acp"]),
    "antigravity": ("Antigravity", ["agy", "acp"]),
    "opencode": ("OpenCode", ["opencode", "acp"]),
    "goose": ("Goose", ["goose", "acp"]),
    "qwen": ("Qwen Code", ["qwen", "--acp"]),
    "copilot": ("GitHub Copilot", ["copilot", "--acp"]),
    "cursor": ("Cursor", ["cursor-agent", "acp"]),
    "kimi": ("Kimi Code", ["kimi", "acp"]),
    "vibe": ("Mistral Vibe", ["vibe-acp"]),
}


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return default


def save(path, data):
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = path.with_suffix(".new")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf8") as f:
        json.dump(data, f)
    temp.replace(path)


def address(text):
    """Resonance's address. Keys travel here, so anything but this machine itself must be encrypted."""
    at = urlsplit(text.strip().rstrip("/"))
    if at.scheme not in ("http", "https") or not at.hostname or at.path or at.query or at.username is not None:
        sys.exit("Give the address like https://genesis.example.ts.net:8443")
    if at.scheme == "http" and not inside(at.hostname):
        sys.exit("This address is not encrypted. Share Resonance over https first, for example with Tailscale.")
    return f"{at.scheme}://{at.netloc}"


def inside(host):
    with contextlib.suppress(ValueError):
        return ipaddress.ip_address(host).is_loopback
    return host == "localhost"


def version():
    import hashlib

    with contextlib.suppress(OSError):
        return hashlib.sha256(FILE.read_bytes()).hexdigest()
    return ""


def details(call):
    """All of what a program says about a step it wants to take, one thing per line."""
    plain = lambda v: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    raw = call.get("rawInput")
    rows = [f"{k}: {plain(v)}" for k, v in raw.items()] if isinstance(raw, dict) else [plain(raw)] if raw else []
    rows += [f"{k}: {plain(call[k])}" for k in ("locations", "content") if call.get(k)]
    return "\n".join(rows)[:20000]


class Gone(Exception):
    """Resonance no longer knows this machine."""


class Engine:
    """OpenClaw or Hermes in Docker, reached only from this machine."""

    def __init__(self, main, key, kept):
        self.main, self.key, self.kept = main, key, kept
        self.folder = HOME / "engines" / key
        self.compose = ["docker", "compose", "-p", "genesis-agent-" + key, "-f", str(self.folder / "compose.yaml")]

    def run(self, *args, timeout=600):
        try:
            subprocess.run([*self.compose, *args], check=True, timeout=timeout, stdin=subprocess.DEVNULL, capture_output=True, **HIDDEN)
        except (OSError, subprocess.SubprocessError) as exc:
            print("Docker:", (getattr(exc, "stderr", b"") or b"").decode("utf8", "replace")[-800:] or exc, flush=True)
            raise speak.Trouble("Docker could not do this on that machine. Run the connector there by hand to see why.") from None

    def install(self, say):
        import importlib

        engine, token = self.kept["agent"], self.kept["token"]
        base, at = self.main.base, urlsplit(self.main.base)
        hosts = []
        if inside(at.hostname):
            base = f"{at.scheme}://host.docker.internal:{at.port or 80}"
        else:
            with contextlib.suppress(ValueError, OSError):
                try:
                    ipaddress.ip_address(at.hostname)
                except ValueError:
                    # A container may not know names that only this machine's VPN resolves.
                    hosts = [f"{at.hostname}:{socket.gethostbyname(at.hostname)}"]
        link = f"{base}/agent-link/{self.kept['slot']}"
        module = importlib.import_module(CATALOG[engine]["module"])
        service = module.service("agent", token, link + "/v1", "genesis", token, tools=link + "/mcp")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = self.kept.setdefault("port", s.getsockname()[1])
        service.update(ports=[f"127.0.0.1:{port}:{CATALOG[engine]['port']}"], extra_hosts=service["extra_hosts"] + hosts)
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        save(self.folder / "compose.yaml", dict(services={engine: service}, volumes={engine: {}}, networks={"agent": {}}))
        if subprocess.run(["docker", "image", "inspect", module.IMAGE], capture_output=True, **HIDDEN).returncode:
            say(f"Downloading {CATALOG[engine]['title']}, about {CATALOG[engine]['size']}")
            self.run("pull", "--quiet", timeout=7200)
        say(f"Starting {CATALOG[engine]['title']}")
        self.run("up", "-d", "--wait", "--wait-timeout", "300")

    def remove(self, wipe):
        if self.folder.exists():
            self.run("down", *(["-v"] if wipe else []))
            if wipe:
                shutil.rmtree(self.folder, ignore_errors=True)

    def say(self, ask, stop, memory, **_):
        engine = self.kept["agent"]
        body = dict(model=CATALOG[engine]["model"], user=ask["session"], stream=engine == "hermes",
                    messages=[dict(role="system", content=ask["system"]), dict(role="user", content=ask["text"])])
        head = access(engine, self.kept["token"])
        url = f"http://127.0.0.1:{self.kept['port']}/v1/chat/completions"
        if engine != "hermes":
            answer = speak.fetch("POST", url, body, head, stop, speak.LIMIT)
            try:
                return str(answer["choices"][0]["message"]["content"] or "").strip()[:speak.SAID] or speak.SILENT
            except (KeyError, IndexError, TypeError):
                raise speak.Trouble("The engine could not finish this reply.") from None
        head["X-Hermes-Session-Key"] = ask["session"]
        if memory.get(ask["session"]):
            head["X-Hermes-Session-Id"] = memory[ask["session"]]
        said, ended = [], None
        with speak.request("POST", url, body, head, stop, speak.LIMIT) as r:
            if r.status >= 300:
                raise speak.Trouble(f"Hermes answered with error {r.status}.")
            if r.headers.get("X-Hermes-Session-Id"):
                memory[ask["session"]] = r.headers["X-Hermes-Session-Id"]
            for line in iter(lambda: r.readline(speak.MOST), b""):
                line = line.decode("utf8", "replace").strip()
                if line == "event: hermes.tool.progress":
                    said.clear()  # only what it says after its last tool is the reply
                if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                    continue
                with contextlib.suppress(ValueError, AttributeError, TypeError):
                    for choice in json.loads(line[5:]).get("choices") or []:
                        said.append((choice.get("delta") or {}).get("content") or "")
                        ended = choice.get("finish_reason") or ended
        stop.check()
        if not ended or ended == "error":
            raise speak.Trouble("Hermes could not finish this reply.")
        return "".join(said).strip()[:speak.SAID] or speak.SILENT


class Connector:
    def __init__(self, paired=True):
        self.data = load(SETTINGS, {})
        if paired and not self.data.get("token"):
            sys.exit("This machine is not paired yet. Use the command that Resonance shows under Settings, Machines.")
        self.base, self.token = self.data.get("address", ""), self.data.get("token", "")
        self.bound, self.memory = load(AGENTS, {}), load(MEMORY, {})
        self.lock = threading.RLock()
        self.jobs, self.seen, self.got = {}, {}, []
        self.programs, self.permits = {}, {}
        self.docker, self.looked, self.cpu = False, 0, None

    # What is here

    def keep(self):
        with self.lock:
            save(AGENTS, self.bound)
            save(MEMORY, dict(list(self.memory.items())[-200:]))

    def agents(self):
        """What Resonance may use. It sees these names, never the commands."""
        if time.time() > self.looked + 60:
            self.looked = time.time()
            try:
                self.docker = subprocess.run(["docker", "info", "--format", "{{.OSType}}"], capture_output=True, text=True, timeout=10, **HIDDEN).stdout.strip() == "linux"
            except (OSError, subprocess.SubprocessError):
                self.docker = False
        added = load(SETTINGS, {}).get("added", {})
        rows = [dict(id=k, title=v["title"], kind="engine", boxed=True, size=v["size"]) for k, v in BOXED.items()] if self.docker else []
        rows += [dict(id=k, title=title, kind="acp", boxed=False) for k, (title, command) in PROGRAMS.items() if shutil.which(command[0])]
        return rows + [dict(id="own-" + k, title=k, kind=v["kind"], boxed=False) for k, v in added.items()]

    def usage(self):
        try:
            now, before = host_usage.cpu_times(), self.cpu
            self.cpu = now
            used, full = host_usage.memory()
            load_ = round(100 * (1 - (now[0] - before[0]) / max(1, now[1] - before[1])), 1) if before else None
            return dict(cpu=load_, cores=os.cpu_count() or 1, memory=dict(used=used, total=full), disks=host_usage.disks()[:6])
        except (OSError, ValueError, KeyError, AttributeError):
            return None  # not every system can be read this way

    # Talking to Resonance

    def post(self, path, body, timeout=40, stop=None):
        with speak.request("POST", self.base + "/machine/" + path, body, {"x-genesis": "1", **speak.bearer(self.token)}, stop, timeout) as r:
            data = r.read(speak.MOST)
            if r.status == 401:
                raise Gone
            if r.status == 404 and path == "event":
                return False  # nobody waits for this any more
            if r.status != 200:
                raise speak.Trouble(f"Resonance answered with error {r.status}")
        return json.loads(data)

    def tell(self, job, **event):
        """An event that must arrive, even if Resonance is away for a moment."""
        for wait in (1, 2, 4, 8, 15, 30, 30, 30):
            try:
                if self.post("event", dict(job=job, **event)) is False and job in self.jobs:
                    self.jobs[job].set()
                return
            except speak.Trouble:
                time.sleep(wait)
            except Gone:
                return

    def work(self):
        print("Connected to", self.base, flush=True)
        wait, fine = 1, True
        while True:
            try:
                answer = self.post("poll", dict(got=self.got[-200:], agents=self.agents(), usage=self.usage(), version=version(),
                                                system=f"{platform.system()} {platform.release()}"[:80], running=list(self.jobs)))
                if not fine:
                    print("Connected again", flush=True)
                wait, fine = 1, True
                self.got = []
                for job in answer["jobs"]:
                    self.take(job)
            except Gone:
                print("Resonance disconnected this machine. Its agents are stopped.", flush=True)
                self.finish(wipe=False)
                save(SETTINGS, {k: v for k, v in load(SETTINGS, {}).items() if k != "token"})
                return
            except (speak.Trouble, ValueError, KeyError, TypeError) as exc:
                if fine:
                    print("Waiting for Resonance:", exc, flush=True)
                fine = False
                time.sleep(wait)
                wait = min(wait * 2, 30)

    def take(self, job):
        ident = job["id"]
        self.got.append(ident)
        if ident in self.seen:
            return
        self.seen[ident] = time.time()
        if len(self.seen) > 2000:
            self.seen = dict(list(self.seen.items())[-1000:])
        kind = job.get("kind")
        if kind == "stop":
            if job.get("job") in self.jobs:
                self.jobs[job["job"]].set()
        elif kind == "permit":
            box = self.permits.get(job.get("permit"))
            if box:
                box["allow"] = job.get("allow") is True
                box["event"].set()
        elif kind in ("ask", "setup", "drop"):
            self.jobs[ident] = speak.Stop()
            threading.Thread(target=self.do, args=(kind, job), daemon=True).start()

    def do(self, kind, job):
        ident = job["id"]
        try:
            result = getattr(self, "do_" + kind)(job, self.jobs[ident])
            self.tell(ident, done=True, text=result)
        except speak.Stopped:
            self.tell(ident, failed="Stopped")
        except speak.Trouble as why:
            self.tell(ident, failed=str(why))
        except Exception as exc:
            print("Problem:", type(exc).__name__, exc, flush=True)
            self.tell(ident, failed="Something went wrong on that machine. Its connector log says more.")
        finally:
            self.jobs.pop(ident, None)
            if kind == "drop":
                self.seen.pop(ident, None)  # asked again until it has worked
            self.keep()

    # Jobs

    def do_setup(self, job, stop):
        key, agent, slot, token = (job.get(k) for k in ("key", "agent", "slot", "token"))
        if (not isinstance(key, str) or not re.fullmatch("[a-f0-9]{12}", key) or not re.fullmatch(r"\d{1,2}", str(slot))
                or not re.fullmatch("[a-f0-9]{64}", str(token)) or agent not in [a["id"] for a in self.agents()]):
            raise speak.Trouble("That agent is not offered by this machine.")
        kept = dict(agent=agent, slot=str(slot), token=token)
        with self.lock:
            self.bound[key] = kept
        self.keep()
        if agent in BOXED:
            try:
                Engine(self, key, kept).install(lambda text: self.tell(job["id"], note=text))
            except Exception:
                with contextlib.suppress(Exception):
                    Engine(self, key, kept).remove(True)
                with self.lock:
                    self.bound.pop(key, None)
                raise
        elif agent in PROGRAMS or self.added(agent)["kind"] == "acp":
            self.program(key, kept)  # shows now whether it can start
        else:
            entry = self.added(agent)
            speak.KINDS[entry["kind"]][1](entry, stop)
        return "Ready"

    def do_drop(self, job, stop):
        key = job.get("key")
        kept = self.bound.get(key)
        if kept:
            program = self.programs.pop(key, None)
            if program:
                program.close()
            if kept["agent"] in BOXED:
                Engine(self, key, kept).remove(job.get("wipe") is True)
            if job.get("wipe") is True:
                with self.lock:
                    self.bound.pop(key, None)
        return "Removed"

    def added(self, agent):
        entry = load(SETTINGS, {}).get("added", {}).get(agent.removeprefix("own-"))
        if not entry:
            raise speak.Trouble("This machine no longer offers that agent.")
        return entry

    def program(self, key, kept):
        with self.lock:
            now = self.programs.get(key)
            if now and now.alive():
                return now
            agent = kept["agent"]
            command = PROGRAMS[agent][1] if agent in PROGRAMS else self.added(agent)["command"]
            found = shutil.which(command[0])
            if not found:
                raise speak.Trouble("Its program is no longer installed on that machine.")
            folder = load(SETTINGS, {}).get("folders", {}).get(agent) or str(Path.home() / "genesis-agents" / f"{agent}-{key[:4]}")
            link = f"{self.base}/agent-link/{kept['slot']}/mcp"
            self.programs[key] = speak.Program([found, *command[1:]], folder, dict(url=link, token=kept["token"]))
            if agent == "antigravity":
                self.programs[key].opened = self.programs[key].ask_first
            return self.programs[key]

    def do_ask(self, job, stop):
        kept = self.bound.get(job.get("key"))
        if not kept or not all(isinstance(job.get(k), str) for k in ("text", "system", "session")):
            raise speak.Trouble("This machine does not know that agent any more. Choose it again in Resonance.")
        agent, ident = kept["agent"], job["id"]

        def permit(call):
            number = secrets.token_hex(8)
            box = self.permits[number] = dict(event=threading.Event(), allow=False)
            stop.then(box["event"].set)
            try:
                self.tell(ident, permit=dict(id=number, title=str(call.get("title") or "Use a tool")[:300], kind=str(call.get("kind") or "")[:40],
                                             details=details(call)))
                box["event"].wait(speak.LIMIT)
                return box["allow"] and not stop.on
            finally:
                self.permits.pop(number, None)

        steps = []

        def step(title, ok):
            steps.append(threading.Thread(target=self.tell, args=(ident,), kwargs=dict(step=dict(title=title, ok=ok)), daemon=True))
            steps[-1].start()

        if agent in BOXED:
            return Engine(self, job["key"], kept).say(job, stop, self.memory)
        if agent in PROGRAMS or self.added(agent)["kind"] == "acp":
            try:
                try:
                    return self.program(job["key"], kept).say(job, stop, self.memory, permit, step)
                except speak.Ending:  # this message came while a stopped one was still ending
                    return self.program(job["key"], kept).say(job, stop, self.memory, permit, step)
            finally:
                for thread in steps:
                    thread.join(5)  # before the end, or nobody listens any more
        entry = self.added(agent)
        return speak.KINDS[entry["kind"]][0](entry, job, stop, memory=self.memory)

    def finish(self, wipe):
        """Stop every agent. Without wipe their notes stay, until this machine pairs again or leaves."""
        for program in self.programs.values():
            program.close()
        for key, kept in self.bound.items():
            if kept["agent"] in BOXED:
                with contextlib.suppress(Exception):
                    Engine(self, key, kept).remove(wipe)
        if wipe:
            self.bound = {}
            self.keep()


# Starting with the machine

UNIT = Path.home() / ".config/systemd/user/genesis-connector.service"
PLIST = Path.home() / "Library/LaunchAgents/genesis.connector.plist"


def startup():
    return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/Genesis connector.vbs"


def quiet(*args):
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        return subprocess.run(args, capture_output=True, timeout=30, **HIDDEN).returncode == 0
    return False


def background():
    """Start now and with the machine. Says how to do it by hand where that is not possible."""
    python, log = sys.executable, HOME / "connector.log"
    if WINDOWS:
        windowless = Path(python).with_name("pythonw.exe")
        python = str(windowless if windowless.exists() else python)
        startup().write_text(f'CreateObject("WScript.Shell").Run """{python}"" ""{FILE}"" run --log", 0, False\n', encoding="utf-16")
        subprocess.Popen([python, str(FILE), "run", "--log"], stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        return True
    if sys.platform == "darwin":
        from xml.sax.saxutils import escape

        PLIST.parent.mkdir(parents=True, exist_ok=True)
        args = "".join(f"<string>{escape(a)}</string>" for a in (python, str(FILE), "run"))
        PLIST.write_text(f'<?xml version="1.0"?><plist version="1.0"><dict><key>Label</key><string>genesis.connector</string><key>ProgramArguments</key><array>{args}</array>'
                         f'<key>EnvironmentVariables</key><dict><key>PATH</key><string>{escape(os.environ.get("PATH", ""))}</string></dict><key>RunAtLoad</key><true/><key>KeepAlive</key>'
                         f'<dict><key>SuccessfulExit</key><false/></dict><key>StandardOutPath</key><string>{escape(str(log))}</string><key>StandardErrorPath</key><string>{escape(str(log))}</string></dict></plist>')
        quiet("launchctl", "unload", str(PLIST))
        return quiet("launchctl", "load", str(PLIST))
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    path = os.environ.get("PATH", "").replace("%", "%%").replace('"', "")
    UNIT.write_text(f'[Unit]\nDescription=Resonance connector\nAfter=network-online.target\n\n[Service]\nExecStart="{python}" "{FILE}" run\nEnvironment="PATH={path}"\nRestart=on-failure\nRestartSec=10\n\n[Install]\nWantedBy=default.target\n')
    if quiet("systemctl", "--user", "daemon-reload") and quiet("systemctl", "--user", "enable", "genesis-connector") and quiet("systemctl", "--user", "restart", "genesis-connector"):
        # Without this a server would stop it when you sign out.
        if not quiet("loginctl", "enable-linger", str(os.getuid())):
            print("To keep it running while you are signed out: sudo loginctl enable-linger $USER")
        return True
    return False


def halt():
    """Stop the background copy."""
    if WINDOWS:
        with contextlib.suppress(OSError, KeyError):
            startup().unlink(missing_ok=True)
        ident = load(HOME / "running.json", {}).get("pid")
        if ident and not lock(0):
            quiet("taskkill", "/T", "/F", "/PID", str(ident))
    elif sys.platform == "darwin":
        quiet("launchctl", "unload", str(PLIST))
        PLIST.unlink(missing_ok=True)
    else:
        quiet("systemctl", "--user", "disable", "--now", "genesis-connector")
        UNIT.unlink(missing_ok=True)


def lock(seconds):
    """One connector at a time. Ends with the process."""
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, end = open(HOME / "lock", "a+"), time.monotonic() + seconds
    while True:
        try:
            if WINDOWS:
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except OSError:
            if time.monotonic() >= end:
                handle.close()
                return None
            time.sleep(0.5)


def option(args, name):
    if name not in args:
        return None
    at = args.index(name)
    if at + 1 >= len(args):
        sys.exit(f"{name} needs a value")
    value = args[at + 1]
    del args[at:at + 2]
    return value


def pair(args):
    name = option(args, "--name") or platform.node() or "Machine"
    here = "--here" in args
    args = [a for a in args if a != "--here"]
    if len(args) != 2:
        sys.exit(__doc__)
    base = address(args[0])
    old = load(SETTINGS, {})
    if old.get("token"):
        sys.exit("This machine is already paired with " + old["address"] + ". Use leave first.")
    try:
        with speak.request("POST", base + "/machine/pair", dict(code=args[1], name=name[:48], system=f"{platform.system()} {platform.release()}"[:80]), {"x-genesis": "1"}, None, 20) as r:
            answer = json.loads(r.read(100000) or b"{}")
            if r.status != 200:
                sys.exit(answer.get("detail") or "Resonance did not accept the code. Make a new one and try again.")
    except (speak.Trouble, ValueError) as why:
        sys.exit(f"Could not reach Resonance at {base}. {why}")
    save(SETTINGS, {**{k: v for k, v in old.items() if k in ("added", "folders")}, "address": base, "token": answer["token"], "name": name})
    Connector().finish(wipe=True)  # what an earlier pairing left can no longer be used
    source = Path(sys.argv[0]).resolve()
    if source != FILE and source.suffix == ".pyz":
        shutil.copyfile(source, FILE)
    print(f"Paired as {name}.")
    if here:
        return print("Start it with: run")
    if background():
        print("The connector is running, and starts with this machine.")
    else:
        print(f"It could not be set to start by itself here. Keep this running instead:\n  {sys.executable} {FILE} run")


def main(args):
    action, args = (args[0] if args else ""), args[1:]
    if action == "pair":
        return pair(args)
    data = load(SETTINGS, {})
    if action == "run":
        if "--log" in args:
            sys.stdout = sys.stderr = open(HOME / "connector.log", "w", encoding="utf8")
        held = lock(15)
        if not held:
            sys.exit("The connector is already running.")
        save(HOME / "running.json", dict(pid=os.getpid()))
        connector = Connector()
        try:
            connector.work()
        finally:
            for program in connector.programs.values():
                program.close()
    elif action == "status":
        print("Paired with", data["address"], "as", data["name"]) if data.get("token") else print("Not paired.")
        print("Resonance may use here:")
        for a in Connector().agents() if data.get("token") else []:
            print("  " + a["title"] + (" (in Docker, sealed off)" if a["boxed"] else " (runs directly on this machine)"))
    elif action == "add" and args:
        name, args = args[0], args[1:]
        if not re.fullmatch(r"[\w][\w .-]{0,39}", name):
            sys.exit("Use a short name of letters and digits.")
        if args[:1] == ["--"] and len(args) > 1:
            if not shutil.which(args[1]):
                sys.exit(f"{args[1]} was not found on this machine.")
            entry = dict(kind="acp", command=args[1:])
        else:
            kind = next((k for k in ("chat", "a2a") if "--" + k in args), None) or sys.exit(__doc__)
            model, url = option(args, "--model"), option(args, "--" + kind)
            token = os.getenv("AGENT_KEY", "")
            entry = dict(kind=kind, url=url, model=model, token=token)
            try:
                found = speak.KINDS[kind][1](entry)
            except speak.Trouble as why:
                sys.exit(str(why))
            if kind == "chat" and not model:
                entry["model"] = (found["models"] or ["default"])[0]
        save(SETTINGS, {**data, "added": {**data.get("added", {}), name: entry}})
        print("Resonance can use it within a minute.")
    elif action == "remove" and len(args) == 1:
        if data.get("added", {}).pop(args[0], None) is None:
            sys.exit("Nothing with that name was added.")
        save(SETTINGS, data)
        print("Removed.")
    elif action == "folder" and len(args) == 2:
        path = Path(args[1]).expanduser().resolve()
        if not path.is_dir():
            sys.exit("That folder does not exist.")
        save(SETTINGS, {**data, "folders": {**data.get("folders", {}), args[0]: str(path)}})
        print("It works there the next time it starts.")
    elif action == "update" and data.get("token"):
        with speak.request("GET", data["address"] + "/connector.pyz", None, None, None, 60) as r:
            new = r.read(speak.MOST)
            if r.status != 200 or not new.startswith(b"PK"):
                sys.exit("Resonance did not send the connector.")
        if new == (FILE.read_bytes() if FILE.exists() else b""):
            return print("Already up to date.")
        halt()
        temp = FILE.with_suffix(".new")
        temp.write_bytes(new)
        temp.replace(FILE)
        print("Updated." if subprocess.run([sys.executable, str(FILE), "start"]).returncode == 0 else "Updated. Start it again with run.")
    elif action == "start" and data.get("token"):
        sys.exit(0 if background() else 1)
    elif action == "leave":
        halt()
        held = lock(20) or sys.exit("The connector is still running. Close it first.")
        connector = Connector(paired=False)
        if data.get("token"):
            try:
                connector.post("leave", {})
            except speak.Trouble:
                print("Resonance could not be reached. Disconnect this machine there too, under Settings, Machines.")
            except Gone:
                pass
        connector.finish(wipe=True)
        held.close()
        shutil.rmtree(HOME, ignore_errors=True)
        print("This machine is disconnected, and its engines and their notes are removed.")
        if (Path.home() / "genesis-agents").exists():
            print("What agent programs made is still in", Path.home() / "genesis-agents")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    if sys.version_info < (3, 10):
        sys.exit("The connector needs Python 3.10 or newer.")
    os.umask(0o077)
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        pass
