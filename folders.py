"""Looks at the folders the owner has watched. Runs in the host helper, beside Docker, with nothing but Python.

Agents see only the new files this hands over, never the folder itself. What the console asks for is checked again here,
because these files leave the host.
"""

import base64
import json
import os
import re
import stat
from pathlib import Path

from backups import folder_ok

FILES = 2000
LARGEST, LOAD = 10_000_000, 20_000_000  # bytes of one file, and of everything handed over at once
ID = re.compile("[a-f0-9]{16}")
# Folders that programs keep for themselves, with keys and settings in them.
CLOSED = {"appdata", "windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "etc", "proc", "sys", "dev", "boot", "root", "run", "lib", "usr"}


def watchable(text):
    """A folder the owner may have watched. The helper asks again, because what it reads leaves the host."""
    if not isinstance(text, str) or not folder_ok(text):
        return False
    parts = [p.strip().rstrip(".").lower() for p in re.split(r"[\\/]", text) if p]
    return not any(p in CLOSED or p.startswith(".") for p in parts) and "~" not in text


def readable():
    import attachments
    import documents

    return set(documents.KINDS + attachments.IMAGE) - {"env", "pem", "key"}


class Watcher:
    """The helper's side. It remembers what each folder held, so only what is new or changed is handed over."""

    def __init__(self, file, own):
        self.file, self.own, self.moving = file, Path(own).resolve(), {}
        try:
            self.known = json.loads(file.read_text(encoding="utf8"))
        except (OSError, ValueError):
            self.known = {}
        self.next = self.known

    def look(self, asked):
        """What to hand over now: (reports, news). Call `done` once it arrived."""
        reports, news, size, self.next = {}, [], 0, {}
        for w in asked if isinstance(asked, list) else []:
            if not isinstance(w, dict) or not isinstance(w.get("id"), str) or not ID.fullmatch(w["id"]) or not watchable(w.get("folder")):
                continue
            ident, was = w["id"], self.known.get(w["id"])
            try:
                now = self.listing(w["folder"])
            except ValueError as exc:
                reports[ident] = str(exc)
                if was:
                    self.next[ident] = was  # a drive that is away for a while is not news when it is back
                continue
            reports[ident] = ""
            if not was or was["folder"] != w["folder"]:
                self.next[ident] = dict(folder=w["folder"], files=now)  # what is already there is not news
                continue
            files, moving = dict((n, v) for n, v in was["files"].items() if n in now), {}
            for name, mark in now.items():
                if files.get(name) == mark:
                    continue
                # Still being copied or written: it counts once it is the same twice.
                if self.moving.get(ident, {}).get(name) != mark:
                    moving[name] = mark
                    continue
                item = dict(id=ident, name=name, size=mark[0], new=name not in files)
                if mark[0] <= LARGEST:
                    if news and size + mark[0] > LOAD:
                        moving[name] = mark
                        continue
                    try:
                        item["data"] = base64.b64encode(self.read(w["folder"], name)).decode()
                        size += mark[0]
                    except (OSError, ValueError):
                        moving[name] = mark  # open in another program
                        continue
                news.append(item)
                files[name] = mark
            self.moving[ident] = moving
            self.next[ident] = dict(folder=w["folder"], files=files)
        return reports, news

    def done(self):
        if self.next != self.known:
            self.known = self.next
            self.file.write_text(json.dumps(self.known), encoding="utf8")

    def listing(self, folder):
        place = Path(folder)
        try:
            real = place.resolve(strict=True)
            if not watchable(str(real)) or real == self.own or self.own in real.parents or real in self.own.parents:
                raise ValueError("This folder cannot be watched. Choose one that holds only files for the agent.")
            found = {}
            with os.scandir(real) as entries:
                for e in entries:
                    end = e.name.rsplit(".", 1)[-1].lower() if "." in e.name else ""
                    if e.name.startswith((".", "~$")) or end not in readable():
                        continue
                    info = e.stat(follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_reparse_tag", 0):
                        continue
                    found[e.name] = [info.st_size, info.st_mtime_ns]
                    if len(found) > FILES:
                        raise ValueError(f"There are more than {FILES} files in this folder. Choose a smaller one.")
            return found
        except OSError:
            raise ValueError("This folder cannot be opened. Is it still there?") from None

    @staticmethod
    def read(folder, name):
        fd = os.open(Path(folder).resolve() / name, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError
            raw = f.read(LARGEST + 1)
        if len(raw) > LARGEST:
            raise ValueError
        return raw


# Choosing a folder on the settings pages. The helper shows names of folders, never files, and only while the owner looks.
SHOWN = 300
TAKEN = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.I)


def starts():
    """Where looking begins: this computer's drives, and the folder of whoever runs Resonance."""
    home = [str(Path.home())] if watchable(str(Path.home())) else []
    if os.name != "nt":
        return home + [p for p in ("/mnt", "/media", "/srv") if os.path.isdir(p)]
    import ctypes

    kernel = ctypes.windll.kernel32
    # Removable, built in, and network drives with a letter. Asking for the kind does not wake a drive.
    return [d for d in (f"{chr(65 + i)}:\\" for i in range(26) if kernel.GetLogicalDrives() >> i & 1) if kernel.GetDriveTypeW(d) in (2, 3, 4)] + home


def top(text):
    return isinstance(text, str) and (re.fullmatch(r"[A-Za-z]:[\\/]?", text) is not None if os.name == "nt" else text == "/")


def leads_away(info):
    """A link or junction. Synced folders, such as OneDrive's, are marked differently and count as ordinary ones."""
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_reparse_tag", 0) & 0x20000000)


def browse(text, make=""):
    """What is in one folder: (its path, the one above, the folders inside). `make` creates one there and goes into it."""
    if text == "" and not make:
        return dict(path="", parent="", folders=[dict(name=p, path=p) for p in starts()], more=False, usable=False)
    if not top(text) and not watchable(text):
        raise ValueError("This folder belongs to the system or to a program. Choose another one.")
    place = Path(text + "\\" if re.fullmatch("[A-Za-z]:", text) else text)
    try:
        if any(leads_away(os.lstat(p)) for p in (place, *place.parents)):
            raise ValueError("This folder is a link to somewhere else. Open the real one.")
        if make:
            name = make.strip()
            new = str(place / name)
            if not name or len(name) > 80 or re.search(r'[<>:"|?*\\/]', name) or name[0] == "." or name[-1] == "." or TAKEN.fullmatch(name) or not watchable(new):
                raise ValueError("Use another name, without any of < > : \" | ? * \\ / in it.")
            os.mkdir(new)
            place = Path(new)
        found = []
        with os.scandir(place) as entries:
            for e in entries:
                try:
                    if not e.is_dir(follow_symlinks=False) or leads_away(info := e.stat(follow_symlinks=False)):
                        continue
                except OSError:
                    continue
                # Hidden or system: programs keep those for themselves.
                if getattr(info, "st_file_attributes", 0) & 6 or not watchable(str(place / e.name)):
                    continue
                found.append(e.name)
    except FileExistsError:
        raise ValueError("There is already a folder or file with this name.") from None
    except PermissionError:
        raise ValueError("This computer does not allow that here. Choose another folder." if make else "This computer does not allow opening this folder.") from None
    except OSError:
        raise ValueError("This folder cannot be opened. Is the drive connected?") from None
    found.sort(key=str.casefold)
    up = str(place.parent) if place.parent != place else ""
    if up and not top(up) and not watchable(up):
        up = ""
    return dict(path=str(place), parent=up, folders=[dict(name=n, path=str(place / n)) for n in found[:SHOWN]], more=len(found) > SHOWN, usable=not top(str(place)))


def wanted(ask, now):
    return (
        isinstance(ask, dict) and set(ask) == {"id", "path", "make", "expires"} and isinstance(ask["id"], str) and re.fullmatch("[a-f0-9]{32}", ask["id"]) is not None
        and isinstance(ask["path"], str) and isinstance(ask["make"], str) and len(ask["path"]) <= 240 and len(ask["make"]) <= 80
        and type(ask["expires"]) is int and now < ask["expires"] <= now + 60
    )


def shown(ask, patience=8):
    """Answers one request. A network drive that is gone can take long to say so, and the helper has other work."""
    import threading

    out = dict(id=ask["id"])

    def look():
        try:
            out.update(browse(ask["path"], ask["make"]))
        except ValueError as exc:
            out["problem"] = str(exc)

    work = threading.Thread(target=look, daemon=True)
    work.start()
    work.join(patience)
    return dict(out) if len(out) > 1 else dict(id=ask["id"], problem="This folder takes too long to open. Is the drive connected?")


def install(app, path, patience=20):
    """The console side: asks the helper and waits for its answer."""
    import asyncio
    import time
    import uuid

    from fastapi import HTTPException
    from updater import load, save

    @app.post("/api/folders")
    async def look(body: dict):
        place, make = body.get("path", ""), body.get("make", "")
        if not isinstance(place, str) or not isinstance(make, str) or len(place) > 240 or len(make) > 80 or make and not make.strip():
            raise HTTPException(400, "Choose a folder, and give a new one a name of up to 80 characters.")
        status = path.with_name("engines-status.json")
        host = load(status)
        if host.get("seen", 0) < time.time() - 90 or "can_browse" not in host:
            raise HTTPException(409, "The Resonance helper is not running, so folders cannot be shown. You can still type one.")
        ask = dict(id=uuid.uuid4().hex, path=place, make=make, expires=int(time.time()) + patience)
        save(path, ask)
        for _ in range(patience * 5):
            await asyncio.sleep(0.2)
            got = load(status).get("browse") or {}
            if got.get("id") == ask["id"]:
                if got.get("problem"):
                    raise HTTPException(400, got["problem"])
                return {k: got[k] for k in ("path", "parent", "folders", "more", "usable")}
        raise HTTPException(504, "The Resonance helper is busy, such as with a backup. Try again in a minute, or type the folder.")
