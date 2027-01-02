"""Backups of everything Resonance keeps: chats, memory, settings, keys and what the engines remember.

Modeled on Noesis. The host helper makes them, beside Docker, so no agent can reach or change a copy. The console
only stores where and when. Databases are copied with SQLite's own backup, so a copy made during work is whole.
Every file is read back before it gets its name, and only complete ones push out older ones.

    python backups.py check FILE      read a backup and say whether it is whole
    python backups.py restore FILE    put it back. What is there now is backed up first.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
import zlib
from datetime import datetime, timedelta
from pathlib import Path

NAME = re.compile(r"genesis-backup-\d{8}-\d{6}\.zip")
SETTINGS = (".env", ".keys", ".password", ".engines", ".browser", ".kokoro", "compose.yaml")
DEFAULT = dict(on=False, folder="", at="03:30", keep=7, asked="")
RETRY = 3600
SPARE = 2_000_000_000  # bytes that stay free on the drive


def valid(s):
    """Whether these are settings as the console writes them. The helper asks again before it uses them."""
    return (
        isinstance(s, dict) and set(s) == set(DEFAULT) and type(s["on"]) is bool and type(s["keep"]) is int and 1 <= s["keep"] <= 60
        and isinstance(s["at"], str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", s["at"]) is not None
        and isinstance(s["asked"], str) and re.fullmatch(r"([a-f0-9]{32})?", s["asked"]) is not None
        and isinstance(s["folder"], str) and (s["folder"] == "" and not s["on"] and not s["asked"] or folder_ok(s["folder"]))
    )


def folder_ok(text):
    """A folder on a drive of this computer. Network addresses are refused: opening one signs this computer in there."""
    if len(text) > 240 or not text.isprintable() or ".." in re.split(r"[\\/]", text):
        return False
    return re.fullmatch(r'[A-Za-z]:[\\/][^<>:"|?*\\/][^<>:"|?*]*', text) is not None or re.fullmatch(r"/[^/].*", text) is not None


def due(s, status, now):
    """Whether to make one now: the owner asked, or the latest time of day passed without one."""
    if not valid(s) or not s["folder"]:
        return False
    if s["asked"] and s["asked"] != status.get("asked"):
        return True
    if not s["on"] or status.get("tried", 0) > now - RETRY and status.get("failed"):
        return False
    moment = datetime.fromtimestamp(now)
    latest = moment.replace(hour=int(s["at"][:2]), minute=int(s["at"][3:]), second=0, microsecond=0)
    if latest > moment:
        latest -= timedelta(days=1)
    return status.get("good", 0) < latest.timestamp()


# Inside a container without a network, with one volume at the folder it is given. A tar goes out, and a report on stderr.
PACK = r"""
import json,os,sqlite3,sys,tarfile,tempfile
top=sys.argv[1]; skip=sys.argv[2:]; out=tarfile.open(fileobj=sys.stdout.buffer,mode='w|'); bad=[]; files=dbs=0
def whole(path,info,to):
    "A database, as its owner sees it, including what is still in its log."
    root=hasattr(os,'seteuid') and os.geteuid()==0
    if root:
        os.chown(to,info.uid,info.gid); os.setegid(info.gid); os.seteuid(info.uid)
    try:
        a=sqlite3.connect('file:'+path.replace('%','%25').replace('?','%3f').replace('#','%23')+'?mode=rw',uri=True,timeout=20); b=sqlite3.connect(to)
        try:
            a.backup(b)
            if b.execute('PRAGMA quick_check').fetchone()[0]!='ok': raise sqlite3.Error('damaged')
        finally:
            a.close(); b.close()
    finally:
        if root:
            os.seteuid(0); os.setegid(0)
for folder,dirs,names in os.walk(top):
    dirs[:]=sorted(d for d in dirs if folder!=top or d not in skip)
    for name in dirs+sorted(names):
        path=os.path.join(folder,name); rel=os.path.relpath(path,top).replace(os.sep,'/')
        try:
            out.inodes={}; info=out.gettarinfo(path,rel)
            if info is None: continue
            if not info.isreg(): out.addfile(info); continue
            base=next((name[:-len(e)] for e in ('-wal','-shm','-journal') if name.endswith(e)),None)
            if base and base in names: continue
            fd,temp=tempfile.mkstemp(); os.close(fd)
            try:
                with open(path,'rb') as f: head=f.read(16)
                copied=False
                if head==b'SQLite format 3\0':
                    try: whole(path,info,temp); copied=True; dbs+=1
                    except sqlite3.Error as e: bad.append(rel+': '+str(e))
                with open(temp if copied else path,'rb') as f, tempfile.TemporaryFile() as g:
                    while block:=f.read(1<<20): g.write(block)
                    info.size=g.tell(); g.seek(0); out.addfile(info,g); files+=1
            finally: os.unlink(temp)
        except FileNotFoundError: continue
        except OSError as e: bad.append(rel+': '+type(e).__name__)
out.close(); print(json.dumps(dict(files=files,databases=dbs,problems=bad[:20])),file=sys.stderr)
"""
UNPACK = r"""
import os,shutil,sys,tarfile
top=sys.argv[1]
for name in os.listdir(top):
    path=os.path.join(top,name)
    shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.unlink(path)
with tarfile.open(fileobj=sys.stdin.buffer,mode='r|') as t: t.extractall(top,filter='tar',numeric_owner=True)
"""


class Failed(ValueError):
    """Why there is no backup, in words for the owner."""


def boxed(image, volume, script, *more, **options):
    return subprocess.Popen(["docker", "run", "--rm", "-i", "--network", "none", "-u", "0", "--memory", "700m", "--security-opt", "no-new-privileges",
        "-v", volume + ":/v", "--entrypoint", "python", image, "-c", script, "/v", *more], **options)


def volumes(project, hidden):
    """This installation's volumes by the name Compose knows them by."""
    found = subprocess.run(["docker", "volume", "ls", "--filter", "label=com.docker.compose.project=" + project, "--format", '{{.Label "com.docker.compose.volume"}}\t{{.Name}}'],
        check=True, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, **hidden).stdout
    return dict(line.split("\t") for line in found.splitlines() if "\t" in line)


def make(folder, data, project, image, hidden, version="", say=lambda text: None, pack=None, tail=""):
    """One new backup. Returns what is known about it. Raises Failed."""
    folder, data = Path(folder), Path(data).resolve()
    place = folder.resolve()
    for own in {data, Path(__file__).resolve().parent}:
        if place == own or own in place.parents:
            raise Failed("Choose a folder outside Resonance itself.")
    try:
        folder.mkdir(exist_ok=True)
    except OSError:
        raise Failed("This folder cannot be opened. Is the drive connected?") from None
    last = max((p.stat().st_size for p in listed(folder)), default=0)
    if shutil.disk_usage(folder).free < SPARE + last * 3 // 2:
        raise Failed("There is too little room on that drive.")
    for left in folder.glob("genesis-backup-*.partial"):
        left.unlink(missing_ok=True)
    began = datetime.now()
    final = folder / f"genesis-backup-{began:%Y%m%d-%H%M%S}{tail}.zip"
    part, manifest, problems = final.with_suffix(".partial"), {}, []
    pack = pack or (lambda volume, *skip: boxed(image, volume, PACK, *skip, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **hidden))
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as box:
            os.chmod(part, 0o600)
            for name in SETTINGS:
                if (data / name).is_file():
                    raw = (data / name).read_bytes()
                    box.writestr("settings/" + name, raw)
                    manifest["settings/" + name] = hashlib.sha256(raw).hexdigest()
            found = volumes(project, hidden)
            if "console" not in found:
                raise Failed("Resonance's data was not found in Docker.")
            for name, volume in sorted(found.items()):
                say("Copying " + name)
                # These fetch their own program again when it is missing, hundreds of MB each.
                proc, seen = pack(volume, *(["bin"] if name.startswith("antigravity-") else [])), hashlib.sha256()
                with proc, box.open(f"volumes/{name}.tar", "w", force_zip64=True) as to:
                    while block := proc.stdout.read(1 << 20):
                        seen.update(block)
                        to.write(block)
                    report = proc.stderr.read().decode("utf-8", "replace").strip().splitlines()
                if proc.wait():
                    raise Failed(f"The data of {name} could not be read.")
                problems += [f"{name}/{p}" for p in json.loads(report[-1])["problems"]]
                manifest[f"volumes/{name}.tar"] = seen.hexdigest()
            box.writestr("manifest.json", json.dumps(dict(made=int(began.timestamp()), version=version, files=manifest, problems=problems), indent=1))
        say("Reading it back")
        check(part)
        part.replace(final)
    except (OSError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        raise Failed(f"Writing the backup did not work ({type(exc).__name__}). Is there enough room?") from exc
    finally:
        part.unlink(missing_ok=True)
    return dict(name=final.name, size=final.stat().st_size, problems=problems)


def check(path):
    """Read all of it and compare. Returns the manifest."""
    try:
        with zipfile.ZipFile(path) as box:
            manifest = json.loads(box.read("manifest.json"))
            names = set(box.namelist()) - {"manifest.json"}
            if names != set(manifest["files"]) or any(not re.fullmatch(r"(settings|volumes)/[\w.-]+", n) for n in names):
                raise Failed("This backup is not complete.")
            for name, expected in manifest["files"].items():
                seen = hashlib.sha256()
                with box.open(name) as f:
                    while block := f.read(1 << 20):
                        seen.update(block)
                if seen.hexdigest() != expected:
                    raise Failed(f"This backup is damaged: {name}")
            return manifest
    except (OSError, EOFError, KeyError, TypeError, ValueError, zipfile.BadZipFile, zlib.error) as exc:
        raise exc if isinstance(exc, Failed) else Failed("This is not a Resonance backup, or it is damaged.") from None


def listed(folder):
    """Backups made on schedule, newest first. Nothing else in the folder is ever touched."""
    try:
        return sorted((p for p in Path(folder).iterdir() if NAME.fullmatch(p.name) and p.is_file()), key=lambda p: p.name, reverse=True)
    except OSError:
        return []


def prune(folder, keep):
    for old in listed(folder)[keep:]:
        old.unlink(missing_ok=True)


class Keeper:
    """The helper's side: makes one when it is time, and remembers how it went."""

    def __init__(self, file, work):
        self.file, self.work = file, work
        try:
            self.status = json.loads(file.read_text())
            self.status.pop("step", None)
        except (OSError, ValueError):
            self.status = {}

    def turn(self, s, say):
        """Make a backup if one is due. `say` takes what is happening now, for the settings page."""
        now = time.time()
        if not due(s, self.status, now):
            return False
        # Written first, so a helper that dies halfway does not start over at once.
        self.save(tried=int(now), asked=s["asked"], failed=True, message="The backup stopped before finishing.")
        try:
            made = self.work(s["folder"], say)
            if made["problems"]:
                message = f"Saved, but {len(made['problems'])} files could not be copied whole: {', '.join(made['problems'][:3])}. Older backups were kept."
            else:
                prune(s["folder"], s["keep"])
                message = ""
            self.save(failed=bool(made["problems"]), message=message, good=self.status.get("good", 0) if made["problems"] else int(now))
        except (Failed, OSError, ValueError, subprocess.SubprocessError) as exc:
            print("Backup failed:", type(exc).__name__, exc, flush=True)
            self.save(message=str(exc) if isinstance(exc, Failed) else "The backup did not work. Check the helper log.")
        self.save(files=[dict(name=p.name, size=p.stat().st_size) for p in listed(s["folder"])[:60]])
        return True

    def save(self, **changes):
        self.status.update(changes)
        self.file.write_text(json.dumps(self.status))


def restore(path, say=print):
    """Put a backup back. Runs on the host, by the owner, with Docker running."""
    import engine_host as host

    path = Path(path).resolve()
    manifest = check(path)
    say(f"This backup is whole. It was made on {datetime.fromtimestamp(manifest['made']):%Y-%m-%d %H:%M} by Resonance {manifest['version']}.")
    host.main("stop")
    held = host.lock()
    options = dict(cwd=host.DATA, check=True, stdin=subprocess.DEVNULL, **host.HIDDEN)
    kept = None
    try:
        if (host.DATA / "compose.yaml").exists() and volumes(host.project(), host.HIDDEN):
            subprocess.run([*host.COMPOSE, "stop"], **options)
            say("Backing up what is there now")
            kept = make(path.parent, host.DATA, host.project(), host.IMAGE, host.HIDDEN, manifest["version"], tail="-before-restore")["name"]
            say("Saved as " + kept)
        with zipfile.ZipFile(path) as box:
            for name in manifest["files"]:
                if name.startswith("settings/"):
                    to = host.DATA / name.removeprefix("settings/")
                    if to.name not in SETTINGS:
                        raise Failed("Unexpected settings file in this backup.")
                    temp = to.with_name(to.name + ".new")
                    temp.write_bytes(box.read(name))
                    os.chmod(temp, 0o600)
                    temp.replace(to)
            subprocess.run([*host.COMPOSE, "up", "--no-start"], **options)
            name, there = host.project(), volumes(host.project(), host.HIDDEN)
            for entry in manifest["files"]:
                if not entry.startswith("volumes/"):
                    continue
                short = entry[8:-4]
                say("Restoring " + short)
                if short not in there:
                    there[short] = f"{name}_{short}"
                    subprocess.run(["docker", "volume", "create", "--label", "com.docker.compose.project=" + name, "--label", "com.docker.compose.volume=" + short, there[short]],
                        stdout=subprocess.DEVNULL, **options)
                proc = boxed(host.IMAGE, there[short], UNPACK, stdin=subprocess.PIPE, **host.HIDDEN)
                with box.open(entry) as f:
                    shutil.copyfileobj(f, proc.stdin, 1 << 20)
                proc.stdin.close()
                if proc.wait():
                    raise Failed(f"The data of {short} could not be written." + (f" Restore {kept} to go back." if kept else ""))
    finally:
        held.close()
    say("Everything is back. Start Resonance now." + (f" What was there before is in {kept}." if kept else ""))


def install(app, path):
    """The console side: where, when and how many."""
    import uuid

    from fastapi import HTTPException
    from updater import load, save

    def state():
        host = load(path.with_name("engines-status.json"))
        status = host.get("backup") or {}
        s = {**DEFAULT, **load(path)}
        online = host.get("seen", 0) > time.time() - 90 and "backup" in host
        return dict(on=s["on"], folder=s["folder"], at=s["at"], keep=s["keep"], online=online, good=status.get("good", 0), failed=bool(status.get("failed")) and bool(s["folder"]),
            message=status.get("message", ""), files=status.get("files", []), step=status.get("step", "") if online else "",
            waiting=bool(s["asked"]) and s["asked"] != status.get("asked"))

    @app.get("/api/backups")
    async def read():
        return state()

    @app.post("/api/backups")
    async def change(body: dict):
        s = {**DEFAULT, **load(path)}
        if body.get("action") == "now":
            if not state()["online"]:
                raise HTTPException(409, "The Resonance helper is not running. Run Start Resonance, or python3 engine_host.py start on Linux.")
            s["asked"] = uuid.uuid4().hex
        elif body.get("action") == "save":
            s.update({k: body.get(k) for k in ("on", "folder", "at", "keep")})
            s["folder"] = s["folder"].strip() if isinstance(s["folder"], str) else s["folder"]
        else:
            raise HTTPException(400, "Unknown action.")
        if not valid(s):
            raise HTTPException(400, "Give a folder on a drive of this computer, such as D:\\Resonance backups. To use a network folder, give it a drive letter first."
                if not isinstance(s["folder"], str) or not folder_ok(s["folder"]) else "Check the time and how many to keep.")
        save(path, s)
        return state()

    return state


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("check", "restore"):
        sys.exit(__doc__)
    try:
        if sys.argv[1] == "check":
            about = check(sys.argv[2])
            print(f"Whole. Made on {datetime.fromtimestamp(about['made']):%Y-%m-%d %H:%M} by Resonance {about['version']}, {len(about['files'])} parts." + "".join("\nNot copied whole: " + p for p in about["problems"]))
        elif input("This replaces all chats, memory and settings with the backup. What is there now is backed up first. Type RESTORE to go on: ") == "RESTORE":
            restore(sys.argv[2])
    except (Failed, OSError, subprocess.SubprocessError) as err:
        sys.exit(str(err))
