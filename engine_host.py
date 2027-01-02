"""Installs agent engines and Resonance updates, and measures usage, on the Docker host.

Runs beside Docker, never in the app. It reads one small request from the console
and accepts only an engine listed in engines.py, an existing slot number, or a newer
signed release.

    python engine_host.py start   run in the background
    python engine_host.py stop    stop after the current step
    python engine_host.py run     run here, for troubleshooting
"""

import importlib
import json
import os
import platform
import secrets
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

import backups
import folders
import host_usage
import adopt
import update_host
import vitals
from engines import CATALOG, KOKORO, names, valid_browser, valid_find, valid_job, valid_slots

ROOT = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
DATA = Path(os.environ["LOCALAPPDATA"]) / "Genesis" if WINDOWS else ROOT
COMPOSE = (
    ["docker", "compose", "-p", os.getenv("GENESIS_PROJECT", "genesis-win"), "-f", "compose.yaml"]
    if WINDOWS
    else ["./genesis"]
)
TOKEN = DATA / ".helper"
CHOICES = DATA / ".engines"
BROWSER = DATA / ".browser"
VOICE = DATA / ".kokoro"
RECEIPT = DATA / ".helper-last"
UPDATED = DATA / ".update-last"
IMAGE = os.getenv("GENESIS_IMAGE", "genesis-windows:local") if WINDOWS else "genesis:local"
HIDDEN = dict(creationflags=subprocess.CREATE_NO_WINDOW) if WINDOWS else {}
# Fixed program. The status goes in on stdin and the request comes back as JSON.
EXCHANGE = """
from pathlib import Path
import json,sys,time
s=Path('/state')
t=s/'engines-status.tmp'
d=json.load(sys.stdin)
n=d.pop('dropped',None)
if n:
 (s/'dropped').mkdir(exist_ok=True)
 f=s/'dropped'/(str(time.time_ns())+'.tmp')
 f.write_text(json.dumps(n))
 f.replace(f.with_suffix('.json'))
u=s/'updater-status.tmp'
u.write_text(json.dumps(dict(d.pop('updates'),seen=d['seen'])))
u.replace(s/'updater-status.json')
t.write_text(json.dumps(d))
t.replace(s/'engines-status.json')
r=s/'updates.json'
b=s/'backups.json'
p=s/'engines.json'
w=s/'usage-watch'
a=s/'watch.json'
l=s/'browse.json'
print(json.dumps(dict(
 scans=[json.loads(q.read_text()) for q in s.glob('scan-*.json') if q.is_file()],
 job=json.loads(p.read_text()) if p.exists() else {},
 update=json.loads(r.read_text()).get('job') if r.exists() else None,
 backup=json.loads(b.read_text()) if b.exists() else None,
 folders=json.loads(a.read_text()) if a.exists() else [],
 browse=json.loads(l.read_text()) if l.exists() else None,
 watched=w.exists() and w.stat().st_mtime>time.time()-20)))
"""


def run(*args, timeout=600):
    subprocess.run(
        args, cwd=DATA, check=True, timeout=timeout, stdin=subprocess.DEVNULL, **HIDDEN
    )


def exchange(status):
    result = subprocess.run(
        [*COMPOSE, "exec", "-T", "console", "python", "-c", EXCHANGE],
        cwd=DATA,
        input=json.dumps({**status, "can_sync": True, "can_control": True, "can_adopt": True, "can_wipe": True, "can_configure": True, "can_browse": True, "seen": int(time.time())}),
        text=True,
        stdout=subprocess.PIPE,
        timeout=30,
        check=True,
        **HIDDEN,
    )
    return json.loads(result.stdout)


def project():
    if WINDOWS:
        return os.getenv("GENESIS_PROJECT", "genesis-win")
    return "orbit" if (ROOT / ".orbit-upgrade").exists() else "genesis"


def shared_address():
    """The https address this Resonance has on the owner's Tailscale network, if it is shared there."""
    found = shutil.which("tailscale") or (r"C:\Program Files\Tailscale\tailscale.exe" if WINDOWS else "")
    try:
        port = next((r.split("=", 1)[1].strip() for r in (DATA / ".env").read_text().splitlines() if r.startswith("PORT=")), "") or "8787"
        web = json.loads(subprocess.run([found, "serve", "status", "--json"], capture_output=True, text=True, timeout=10, **HIDDEN).stdout).get("Web") or {}
        for name, site in web.items():
            if any(h.get("Proxy", "").rstrip("/") in (f"http://127.0.0.1:{port}", f"http://localhost:{port}") for h in site["Handlers"].values()):
                return "https://" + name.removesuffix(":443")
    except (OSError, ValueError, KeyError, AttributeError, subprocess.SubprocessError):
        pass
    return ""


def services():
    return list(json.loads((DATA / "compose.yaml").read_text())["services"])


def slots():
    return sum(name[:3] == "bot" and name[3:].isdigit() for name in services())


def choices():
    return json.loads(CHOICES.read_text()) if CHOICES.exists() else {}


def store(value):
    temp = CHOICES.with_name(".engines.tmp")
    temp.write_text(json.dumps(value))
    temp.replace(CHOICES)


def apply():
    if WINDOWS:
        run(sys.executable, str(ROOT / "windows_launcher.py"), "apply")
    else:
        run(sys.executable, "deploy.py")
        run(*COMPOSE, "up", "-d", "--remove-orphans")


def set_slots(count):
    env = DATA / ".env"
    before = env.read_text()
    lines = [r for r in before.splitlines() if not r.startswith("SLOTS=")]
    temp = DATA / ".env.tmp"
    temp.write_text("\n".join([*lines, f"SLOTS={count}"]) + "\n")
    temp.chmod(0o600)
    temp.replace(env)
    try:
        apply()
    except (OSError, ValueError, subprocess.SubprocessError):
        env.write_text(before)
        apply()
        raise


def output(*args):
    return subprocess.run(
        args, cwd=DATA, check=True, timeout=60, text=True, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, **HIDDEN,
    ).stdout.split()


def wipe(slot, say):
    """Remove a deleted agent's engine, and the notes of every engine it ever used."""
    before, mine = choices(), [names(slot, engine) for engine in CATALOG]
    if set(mine) & set(services()):
        say("Removing the engine")
        try:
            store({**before, slot: ""})
            apply()
        except (OSError, ValueError, subprocess.SubprocessError):
            store(before)
            apply()
            raise
    say("Removing its notes")
    console = output(*COMPOSE, "ps", "-q", "console")[0]
    project = output("docker", "inspect", "--format", '{{index .Config.Labels "com.docker.compose.project"}}', console)[0]
    for name in mine:
        # Matched by the labels Compose wrote, so only this installation's own volume can be hit.
        for volume in output("docker", "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}",
                             "--filter", f"label=com.docker.compose.volume={name}"):
            run("docker", "volume", "rm", volume, timeout=60)


def browser(wanted, say):
    """Add the agents' browser, or build it anew with the latest security updates. Or take it away."""
    had = BROWSER.exists()
    try:
        if wanted:
            BROWSER.write_text("1")
            say("Downloading the browser, about 200 MB")
            run("docker", "build", "--pull", "--no-cache", "-t", "genesis-browser:local", str(ROOT / "chromium"), timeout=3600)
            say("Starting the browser")
        else:
            BROWSER.unlink(missing_ok=True)
            say("Removing the browser")
        apply()
    except (OSError, ValueError, subprocess.SubprocessError):
        if had:
            BROWSER.write_text("1")
        else:
            BROWSER.unlink(missing_ok=True)
        apply()
        raise


def kokoro(wanted, say):
    """Add the Kokoro voices, or take them away. The large download comes first, while everything still runs."""
    had = VOICE.exists()
    if wanted:
        say("Downloading the voices, about 1.6 GB")
        run("docker", "pull", KOKORO, timeout=3600)
    try:
        if wanted:
            VOICE.write_text("1")
            say("Starting the voices")
        else:
            VOICE.unlink(missing_ok=True)
            say("Removing the voices")
        apply()
    except (OSError, ValueError, subprocess.SubprocessError):
        if had:
            VOICE.write_text("1")
        else:
            VOICE.unlink(missing_ok=True)
        apply()
        raise
    if not wanted:
        try:
            run("docker", "image", "rm", KOKORO, timeout=120)
        except (OSError, subprocess.SubprocessError):
            pass  # something else on this computer uses it


def perform(job, say):
    if "kokoro" in job:
        return kokoro(job["kokoro"], say)
    if "browser" in job:
        return browser(job["browser"], say)
    if "slots" in job:
        say("Making room for more agents")
        return set_slots(job["slots"])
    if "find" in job:
        say("Looking for agents on this computer")
        return adopt.find(HIDDEN)
    slot, engine = job["slot"], job["engine"]
    if "settings" in job:
        import engine_config

        if engine not in CATALOG or names(slot, engine) not in services():
            raise ValueError("Engine not installed")

        def restart():
            name = names(slot, engine)
            say("Restarting " + CATALOG[engine]["title"])
            run(*COMPOSE, "restart", name)
            run(*COMPOSE, "up", "-d", "--no-recreate", "--no-deps", "--wait", "--wait-timeout", "180", name)

        return engine_config.work(COMPOSE, DATA, HIDDEN, slot, engine, job["settings"], job["changes"], say, restart)
    if "wipe" in job:
        return wipe(slot, say)
    if "adopt" in job:
        if names(slot, engine) not in services():
            raise ValueError("Engine not installed")
        say("Copying memory and skills")
        return adopt.copy(COMPOSE, DATA, HIDDEN, slot, engine, job["adopt"])
    if "controls" in job:
        from native_controls import read, apply as change
        from engines import valid_controls
        if (engine not in CATALOG or names(slot,engine) not in services()
                or not valid_controls(job["controls"],job["changes"],engine)):
            raise ValueError("Invalid engine settings")
        args = (COMPOSE, DATA, HIDDEN, slot, engine)
        if job["controls"] == "read":
            say("Reading engine settings")
            return read(*args)
        say("Saving engine settings")
        result = change(*args,job["changes"])
        name = names(slot,engine)
        say("Restarting " + CATALOG[engine]["title"])
        run(*COMPOSE,"restart",name)
        run(*COMPOSE,"up","-d","--no-recreate","--no-deps","--wait","--wait-timeout","240",name)
        return result
    if job.get("sync") is True:
        if engine not in CATALOG or names(slot, engine) not in services():
            raise ValueError("Engine no longer installed")
        name = names(slot, engine)
        module = importlib.import_module(CATALOG[engine]["module"])
        say("Syncing the model route and Resonance tools")
        run(*COMPOSE, "exec", "-T", name, *module.SYNC, timeout=45)
        say("Restarting " + CATALOG[engine]["title"])
        run(*COMPOSE, "restart", name)
        run(*COMPOSE, "up", "-d", "--no-recreate", "--no-deps", "--wait", "--wait-timeout", "240", name)
        return
    before = choices()
    title = CATALOG[engine]["title"] if engine else ""
    if engine and not CATALOG[engine].get("ours"):
        image = importlib.import_module(CATALOG[engine]["module"]).IMAGE
        present = subprocess.run(
            ["docker", "image", "inspect", image],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **HIDDEN,
        )
        if present.returncode:
            say(f"Downloading {title}, about {CATALOG[engine]['size']}")
            run("docker", "pull", "--quiet", image, timeout=7200)
    say(f"Starting {title}" if engine else "Removing the engine")
    try:
        store({**before, slot: engine})
        apply()
        if engine:
            run(*COMPOSE, "up", "-d", "--no-deps", "--wait", "--wait-timeout", "240", names(slot, engine))
    except (OSError, ValueError, subprocess.SubprocessError):
        say("Undoing the change")
        store(before)
        apply()
        raise


class Reporter:
    """Keeps the console informed while a long step runs."""

    def __init__(self):
        # A restarted helper must not repeat a request it already took.
        try:
            self.state = json.loads(RECEIPT.read_text())
        except (OSError, ValueError):
            self.state = {"message": ""}
        try:
            self.updates = json.loads(UPDATED.read_text())
        except (OSError, ValueError):
            self.updates = {"message": ""}
        self.lock = threading.Lock()

    def record(self, ident, failed, message):
        result = dict(job=ident, done=ident, failed=failed, message=message)
        RECEIPT.write_text(json.dumps(result))
        return result

    def send(self, **changes):
        with self.lock:
            self.state.update(changes)
            return exchange({**self.state, "updates": {**self.updates, "blocked": update_host.blocked(), "system": f"{platform.system()} {platform.release()}"}})

    def quietly(self, **changes):
        try:
            self.send(**changes)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass  # the console may be restarting

    def updated(self, ident, failed, message):
        self.updates = dict(done=ident, failed=failed, message=message)
        UPDATED.write_text(json.dumps(self.updates))

    def update(self, job):
        """Verify and install a release. The new version starts its own helper, which reports the result."""
        self.updated(job["id"], True, "The update stopped before finishing. Try again.")
        tag = job["tag"]

        def say(text):
            self.updates.update(busy=True, failed=False, message=text)
            self.quietly()

        def work(*_):
            say(f"Downloading and checking {tag}")
            data = update_host.download(update_host.REPO, tag, update_host.Publisher(IMAGE, HIDDEN))
            say(f"Installing {tag}. Resonance will restart.")
            update_host.deploy(data, tag.removeprefix("v"), HIDDEN)

        try:
            self.during(job, work)
            self.updated(job["id"], False, f"Installed {tag}")
        except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as exc:
            print("Update failed:", type(exc).__name__, exc, flush=True)
            self.updated(job["id"], True, "The update did not work, so the earlier version was kept. Check the helper log.")
        self.quietly()

    def during(self, job, work=None):
        stop = threading.Event()

        def beat():
            while not stop.wait(10):
                self.quietly()

        thread = threading.Thread(target=beat, daemon=True)
        thread.start()
        try:
            return (work or perform)(job, lambda text: self.quietly(message=text))
        finally:
            stop.set()
            thread.join()


def current(token):
    try:
        return TOKEN.read_text() == token
    except OSError:
        return False


def lock():
    """One helper per installation. The lock ends with the process."""
    handle = open(DATA / ".helper-lock", "a+")
    for _ in range(60):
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
            time.sleep(1)
    sys.exit("Another Resonance helper is still working. Try again in a minute.")


def watch(token):
    held = lock()
    report = Reporter()
    report.state["address"] = shared_address()

    def backup(folder, say):
        return report.during({}, lambda *_: backups.make(folder, DATA, project(), IMAGE, HIDDEN, update_host.VERSION, say))

    keeper = backups.Keeper(DATA / ".backup-last", backup)
    report.state["backup"] = keeper.status

    def step(text):
        keeper.status["step"] = text
        report.quietly()

    watcher = folders.Watcher(DATA / ".watched", DATA)
    looked = 0  # when the owner last looked for a folder
    forget = 0  # found agents' instructions are not kept around
    print("Resonance helper is running", flush=True)
    while current(token):
        try:
            if report.state.get("vitals", {}).get("t", 0) < time.time() - 60:
                report.state["vitals"] = vitals.measure(DATA)
            report.state["browser"] = BROWSER.exists()
            report.state["kokoro"] = VOICE.exists()
            answer = report.send()
            job = answer["job"]
            kind = job if isinstance(job, dict) else {}
            look = answer.get("browse")
            if folders.wanted(look, time.time()) and look["id"] != report.state.get("browse", {}).get("id"):
                looked = time.time()
                report.state["browse"] = folders.shown(look)
                report.send()
                continue
            if looked < time.time() - 60:
                report.state.pop("browse", None)
            new = answer.get("update")
            if update_host.wanted(new) and new["id"] != report.updates.get("done") and not update_host.blocked():
                print("Update to", new["tag"], flush=True)
                report.update(new)
                continue
            valid = valid_slots if "slots" in kind else valid_find if "find" in kind else valid_browser if "browser" in kind or "kokoro" in kind else valid_job
            if time.time() > forget:
                report.state.pop("found", None)
            if valid(job, slots(), time.time()) and job["id"] != report.state.get("done"):
                report.state.pop("settings", None)
                report.record(job["id"], True, "The helper stopped before finishing. Try again.")
                report.send(job=job["id"], failed=False, message="Preparing")
                print("Request", {k: v for k, v in job.items() if k not in ("id", "changes")}, flush=True)
                failed, text = False, "Ready"
                try:
                    result = report.during(job)
                    if "settings" in job:
                        report.state["settings"] = result
                    elif "find" in job:
                        report.state["found"], forget = result, time.time() + 1800
                    else:
                        report.state["native"] = result
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    print("Failed:", type(exc).__name__, exc, flush=True)
                    failed = True
                    text = ("Sync failed. Check the engine settings and helper log. A copy of the previous config is saved before writing."
                            if job.get("sync") else "That did not work, so nothing was changed. Check the helper log and free disk space.")
                    if "find" in job or "adopt" in job:
                        text = "Could not read that agent. The original was not changed. Check the helper log."
                    if "wipe" in job:
                        text = "The agent was deleted, but its engine or notes could not be removed. Check the helper log."
                    if "controls" in job:
                        text = "Could not read or apply the engine settings. Check the engine panel for custom tool policies and reload before retrying."
                report.state.update(report.record(job["id"], failed, text))
                continue
            for scan in answer.get("scans", []):
                if not valid_job(scan, slots(), time.time()) or scan["engine"] not in CATALOG:
                    continue
                saved = report.state.setdefault("snapshots", {})
                slot = scan["slot"]
                if saved.get(slot, {}).get("id") != scan["id"]:
                    from engine_snapshot import snapshot
                    settings = snapshot(COMPOSE, DATA, HIDDEN, slot, scan["engine"])
                    saved[slot] = dict(id=scan["id"],settings=settings)
                    report.send()
            if keeper.turn(answer.get("backup"), step):
                keeper.status.pop("step", None)
                continue
            report.state["folders"], news = watcher.look(answer.get("folders"))
            if news:
                exchange({**report.state, "updates": {**report.updates, "blocked": update_host.blocked(), "system": f"{platform.system()} {platform.release()}"}, "dropped": news})
            watcher.done()
            if answer["watched"]:
                report.state["usage"] = host_usage.sample(COMPOSE, DATA, services(), HIDDEN)
                report.send()
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            print("Console unavailable:", type(exc).__name__, flush=True)
        # Someone clicking through folders should not wait for every step.
        for _ in range(1 if looked > time.time() - 30 else 5):
            if current(token):
                time.sleep(0.3 if looked > time.time() - 30 else 1)
    held.close()


def new_token():
    token = secrets.token_hex(8)
    TOKEN.write_text(token)
    return token


def main(action):
    if action == "stop":
        TOKEN.unlink(missing_ok=True)
    elif action == "run":
        watch(new_token())
    elif action == "start":
        token = new_token()
        log = open(DATA / ".helper.log", "w")
        options = (
            dict(creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
            if WINDOWS
            else dict(start_new_session=True)
        )
        subprocess.Popen(
            [sys.executable, str(ROOT / "engine_host.py"), "watch", token],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            **options,
        )
    elif action == "watch" and len(sys.argv) == 3:
        watch(sys.argv[2])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main(sys.argv[1] if len(sys.argv) > 1 else "")
    except KeyboardInterrupt:
        pass
