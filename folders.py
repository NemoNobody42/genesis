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
