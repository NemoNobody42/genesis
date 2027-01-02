"""Runs inside one agent's Antigravity container, between its worker and Google's program.

    GET  /account   whether it is signed in, and which models the account has
    POST /account   sign in, sign out, or choose a model
    POST /turn      one message. The answer is a line of JSON for every step, question and the reply.
    POST /permit    the owner's answer to a question

The program runs as the same user as this file, so a question's number is random and is
only ever sent to the worker: the program cannot answer its own questions.
"""

import base64
import contextlib
import ctypes
import hashlib
import http.server
import json
import os
import platform
import re
import secrets
import select
import shlex
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from pathlib import Path

import speak
from connector import details

# Google's build for each kind of computer, from the public ACP registry
# (agentclientprotocol/registry, antigravity-acp). Change the version and both sums together.
VERSION = "1.6.2"
_AT = "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.6.2-5702762789470208/"
BUILDS = {
    "x86_64": (_AT + "linux-x64/cli_linux_x64.tar.gz", "5d27b2b25f8a142815bf412d9a0bbde5e0cba4839f04616e6032f142b190736a"),
    "aarch64": (_AT + "linux-arm/cli_linux_arm64.tar.gz", "857296f25ea145a2f435690a67bb9b5ffabcf1d6d9841be3d03a3a0cd0b25a69"),
}
LINK = re.compile(r"https://accounts\.google\.com/o/oauth2/[!-~]{20,3000}")
SIGNING = 900  # seconds to finish signing in
WAIT = 930  # a little longer than Resonance waits for the owner


LOOKS = {"ls", "cat", "head", "tail", "wc", "pwd", "grep", "stat", "du", "nl", "cut", "cmp"}  # none can write, run or send anything


def looks(call, work):
    """Whether a step only reads or lists files in the agent's own folder. Anything unclear is a no.

    Resonance lets these go by themselves if the owner chose that. The sign-in lies next to the
    folder, so a path that leaves it counts as more than looking.
    """
    def inside(path):
        try:
            return Path(os.path.realpath(Path(work) / path)).is_relative_to(os.path.realpath(work))
        except (OSError, ValueError):
            return False

    raw = call.get("rawInput")
    if not isinstance(raw, dict) or not all(isinstance(raw[k], str) and inside(raw[k]) for k in raw if k.lower() in ("cwd", "workdir", "working_directory")):
        return False
    if call.get("kind") == "read" and isinstance(call.get("locations"), list) and call["locations"]:
        return all(isinstance(p, dict) and isinstance(p.get("path"), str) and inside(p["path"]) for p in call["locations"])
    command = raw.get("command")
    if call.get("kind") != "execute" or not isinstance(command, str) or re.search(r"[^\w ./,:=+@%*?\"'|&;^\[\]-]", command, re.A):
        return False
    try:
        parts = shlex.shlex(command, posix=True, punctuation_chars="|&;")
        parts.whitespace_split = True
        words = list(parts)
    except ValueError:
        return False
    first = True
    for word in words:
        if set(word) <= set("|&;"):
            if first or word not in ("|", "||", "&&", ";"):
                return False
            first = True
        elif first:
            if word not in LOOKS:
                return False
            first = False
        elif ".." in word or word.startswith("-") and "/" in word or not word.startswith("-") and not inside(word):
            return False
    return bool(words) and not first


SHOW, LARGE = 5, 10_000_000  # files shown with one answer, and how large each may be


def mentioned(text, work):
    """The files in the agent's folder that its answer names, so that the owner gets them and not only their place.

    Nothing outside the folder is ever sent, also not through a link in it.
    """
    root, found = Path(os.path.realpath(work)), []
    names = re.findall(r"`([^`\n]{1,300})`|\]\(([^)\n]{1,300})\)|((?:[\w./-]*/)?[\w.-]+\.[A-Za-z0-9]{1,5})\b", text)
    for name in (next(filter(None, n)).strip().removeprefix("file://") for n in names):
        try:
            file = Path(os.path.realpath(root / name))
            inner = file.relative_to(root)
            if file.is_file() and file not in found and 0 < file.stat().st_size <= LARGE and not any(p.startswith(".") for p in inner.parts):
                found.append(file)
        except (OSError, ValueError):
            continue
    return found[:SHOW]


def protect():
    """Keep the program from reading this process, and with it the key to this container."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE


def fetch(home, tell=lambda part: None, name="antigravity", version=VERSION, builds=BUILDS, member="antigravity"):
    """The maker's program, downloaded once and checked against a fixed sum. Returns its path."""
    place = home / "bin" / version
    file = place / name
    if (place / "checked").exists() and file.exists():
        return file
    url, good = builds[platform.machine()]
    shutil.rmtree(home / "bin", ignore_errors=True)
    place.mkdir(parents=True)
    packed, sum_, got = place / "packed", hashlib.sha256(), 0
    with urllib.request.urlopen(url, timeout=60) as r, packed.open("wb") as out:
        size = int(r.headers.get("Content-Length") or 0)
        while part := r.read(1 << 20):
            out.write(part)
            sum_.update(part)
            got += len(part)
            tell(round(100 * got / size) if size else 0)
    if sum_.hexdigest() != good:
        packed.unlink()
        raise ValueError("The download does not match the published sum")
    if member:
        with tarfile.open(packed) as tar:
            if member == "*":
                tar.extractall(place, filter="data")
            else:
                with file.open("wb") as out:
                    shutil.copyfileobj(tar.extractfile(member), out)
        packed.unlink()
    else:
        packed.replace(file)  # it comes unpacked
    file.chmod(0o500)
    (place / "checked").touch()
    return file


class Box:
    maker, account, product, version = "Google", "Google", "Antigravity", VERSION
    login, logout = ["acp", "--login"], ["logout"]

    def __init__(self, home, tools, token, command=None):
        self.home, self.tools, self.token, self.command = Path(home), tools, token, command
        self.work = self.home / "work"
        self.file = self.home / "genesis.json"
        try:
            self.kept = json.loads(self.file.read_text())
        except (OSError, ValueError):
            self.kept = {}
        self.kept.setdefault("sessions", {})
        self.lock = threading.RLock()  # one change to the program or the sign-in at a time
        self.state, self.why, self.part, self.link, self.code = "preparing", "", 0, "", ""
        self.turning = threading.Lock()  # one message at a time, also while a stopped one is ending
        self.program = self.door = None
        self.options, self.permits = [], {}

    def save(self):
        self.kept["sessions"] = dict(list(self.kept["sessions"].items())[-50:])
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps(self.kept))
        temp.replace(self.file)

    # The program

    def rules(self):
        """Resonance's own tools ask by themselves, and its own folder is its to use. Everything else asks the owner."""
        file = self.home / ".gemini/antigravity-cli/settings.json"
        try:
            now = json.loads(file.read_text())
        except (OSError, ValueError):
            now = {}
        now = now if isinstance(now, dict) else {}
        now["permissions"] = dict(allow=["mcp(genesis/*)", f"read_file({self.work})", f"write_file({self.work})"])
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(now))

    def get(self, tell):
        return fetch(self.home, tell)

    def prepare(self):
        try:
            self.work.mkdir(parents=True, exist_ok=True)
            if not self.command:
                self.command = [str(self.get(lambda part: setattr(self, "part", part)))]
        except KeyError:
            self.state, self.why = "failed", f"{self.maker} has no {self.product} for this kind of computer."
            return
        except Exception as exc:
            print("Download failed:", type(exc).__name__, exc, flush=True)
            self.state, self.why = "failed", f"{self.product} could not be downloaded from {self.maker}. Check the internet connection, then try again."
            return
        self.look()

    def start(self):
        """The running program. Only with the lock."""
        if not self.program or not self.program.alive():
            if self.program:
                self.program.close()
            self.rules()
            self.program = speak.Program([*self.command, "acp", "--disable-telemetry"], self.work, dict(url=self.tools, token=self.token))
            self.program.opened = self.choose
        return self.program

    def end(self):
        if self.program:
            self.program.close()
            self.program = None

    def choose(self, got):
        """A conversation has opened. Make it ask first, note what the account offers, and use the chosen model."""
        self.program.ask_first()
        self.options = [o for o in got.get("configOptions") or [] if isinstance(o, dict)]
        want = self.kept.get("model")
        if want and want in [m["id"] for m in self.models()] and want != self.model():
            with contextlib.suppress(speak.Trouble):
                got = self.program.call("session/set_config_option", dict(sessionId=self.program.session, configId="model", value=want), 60)
                self.options = [o for o in got.get("configOptions") or [] if isinstance(o, dict)] or self.options

    def option(self):
        return next((o for o in self.options if o.get("id") == "model"), {})

    def model(self):
        now = self.option().get("currentValue")
        return now if isinstance(now, str) else ""

    def models(self):
        rows = []
        for o in self.option().get("options") or []:
            # The protocol allows a plain list or named groups.
            for x in (o.get("options") or [o]) if isinstance(o, dict) else []:
                if isinstance(x, dict) and isinstance(x.get("value"), str):
                    rows.append(dict(id=x["value"][:200], name=str(x.get("name") or x["value"])[:120]))
        return rows[:60]

    def look(self):
        """Opening a conversation is how to see whether it is signed in. It sends nothing to a model."""
        with self.lock:
            self.state, self.why = "checking", ""
            try:
                program = self.start()
                program.owner = None
                program.open(dict(session="check"), {})
                program.owner = None
                self.state = "in"
            except speak.Locked:
                self.state = "out"
            except Exception as exc:
                self.end()
                print("Could not start:", type(exc).__name__, exc, flush=True)
                self.state, self.why = "failed", str(exc) if isinstance(exc, speak.Trouble) else "Google's program did not start."

    # Signing in. The program makes the link and takes the code. This only carries them.

    def find(self, said):
        """The link to sign in at, and a code to enter there if it gave one. Only once the line is complete."""
        found = LINK.search(said)
        return (found[0], "") if found and said[found.end():found.end() + 1] in ("\r", "\n") else None

    def refused(self, said):
        return f"{self.maker} did not accept this. Start again and paste the new code."

    def begin(self):
        import fcntl
        import pty
        import struct
        import termios

        with self.lock:
            self.stop_signing()
            self.end()
            ours, theirs = pty.openpty()
            fcntl.ioctl(theirs, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 4000, 0, 0))  # so that no link is broken over lines
            proc = subprocess.Popen([*self.command, *self.login], cwd=self.work, env=self.env(), stdin=theirs, stdout=theirs, stderr=theirs, start_new_session=True, close_fds=True)
            os.close(theirs)
            self.door, self.state, self.why, self.link, self.code = (proc, ours), "opening", "", "", ""
            threading.Thread(target=self.follow, args=(proc, ours), daemon=True).start()

    def follow(self, proc, ours):
        said, end = "", time.monotonic() + SIGNING
        while time.monotonic() < end and proc.poll() is None:
            if not select.select([ours], [], [], 0.5)[0]:
                continue
            try:
                part = os.read(ours, 65536)
            except OSError:
                break
            said = (said + part.decode("utf8", "replace"))[-20000:]
            if not self.link and (found := self.find(said)):
                with self.lock:
                    if self.door and self.door[0] is proc:
                        (self.link, self.code), self.state = found, "waiting"
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(5)
        late = proc.poll() is None
        speak.kill(proc)
        with self.lock:
            if not self.door or self.door[0] is not proc:
                return  # cancelled, or started again
            self.stop_signing()
            if proc.returncode:
                self.state, self.why = "out", "Signing in took too long. Start again." if late else self.refused(said)
            else:
                self.look()

    def env(self):
        return dict(os.environ)

    def stop_signing(self):
        if self.door:
            (proc, ours), self.door, self.link, self.code = self.door, None, "", ""
            speak.kill(proc)
            with contextlib.suppress(OSError):
                os.close(ours)

    def act(self, body):
        action = body.get("action")
        if self.state in ("preparing", "checking") and action != "cancel":
            raise ValueError("It is still getting ready")
        if action == "start" and self.state in ("out", "waiting", "opening"):
            self.begin()
        elif action == "code" and self.state == "waiting" and not self.code:
            code = body.get("code")
            if not isinstance(code, str) or not re.fullmatch(r"[!-~]{4,3500}", code.strip()):
                raise ValueError(f"Paste the whole code from {self.maker}'s page")
            os.write(self.door[1], code.strip().encode() + b"\n")
            self.state = "finishing"
        elif action == "cancel":
            with self.lock:
                if self.door:
                    self.stop_signing()
                    self.state = "out"
        elif action == "retry" and self.state == "failed":
            self.state = "preparing"
            threading.Thread(target=self.prepare, daemon=True).start()
        elif action == "out" and self.state == "in":
            with self.lock:
                self.end()
                subprocess.run([*self.command, *self.logout], cwd=self.work, env=self.env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=True)
                self.options = []
                self.kept.pop("model", None)
                self.signed_out()
                self.save()
                self.look()
        elif action == "model" and self.state == "in":
            if body.get("model") not in [m["id"] for m in self.models()]:
                raise ValueError("Choose a model from the list")
            with self.lock:
                self.kept["model"] = body["model"]
                self.save()
                self.look()
        else:
            raise ValueError("That is not possible right now")

    def signed_out(self):
        pass

    def view(self):
        return dict(state=self.state, why=self.why, part=self.part, link=self.link, code=self.code, version=self.version, model=self.model(), models=self.models())

    # Chat

    def turn(self, ask, say, stop):
        """One message. `say` passes an event on."""
        if self.state != "in":
            say(dict(failed=f"It is not signed in to {self.account}. Open this agent and select Sign in.", locked=True))
            return

        def permit(call):
            ident, answer = secrets.token_hex(16), threading.Event()
            self.permits[ident] = row = dict(event=answer, allow=False)
            stop.then(answer.set)
            say(dict(permit=dict(id=ident, title=str(call.get("title") or "A step")[:300], kind=str(call.get("kind") or "")[:40], details=details(call), looks=looks(call, self.work))))
            answer.wait(WAIT)
            self.permits.pop(ident, None)
            return row["allow"]

        try:
            with self.turning:
                stop.check()
                with self.lock:
                    program = self.start()
                text = program.say(ask, stop, self.kept["sessions"], permit, lambda title, ok: say(dict(step=dict(title=title, ok=ok))))
            for file in mentioned(text, self.work):
                with contextlib.suppress(OSError):
                    say(dict(file=file.name, data=base64.b64encode(file.read_bytes()).decode()))
            say(dict(done=text, used=ask.get("used")))
        except speak.Stopped:
            return
        except speak.Locked:
            self.state = "out"
            say(dict(failed=f"Its {self.account} sign-in ended. Open this agent and select Sign in.", locked=True))
        except speak.Trouble as why:
            say(dict(failed=str(why)[:400]))
        finally:
            with self.lock:
                self.save()


def serve(box, port=8000):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *_):
            pass

        def reply(self, data, status=200):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def known(self):
            given = self.headers.get("Authorization", "")
            ok = given.isascii() and secrets.compare_digest(given, "Bearer " + box.token)
            if not ok:
                with contextlib.suppress(ValueError):  # unread text would cut the connection before the answer
                    self.rfile.read(max(0, min(int(self.headers.get("Content-Length") or 0), 65536)))
                self.reply(dict(detail="Not allowed"), 401)
            return ok

        def do_GET(self):
            if self.path == "/health":
                return self.reply(True)
            if self.known():
                self.reply(box.view() if self.path == "/account" else dict(detail="Not found"), 200 if self.path == "/account" else 404)

        def do_POST(self):
            if not self.known():
                return
            try:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size)) if 0 < size <= speak.MOST else None
                if not isinstance(body, dict):
                    raise ValueError("Check the request")
                if self.path == "/account":
                    box.act(body)
                    return self.reply(box.view())
                if self.path == "/permit":
                    row = box.permits.get(body.get("id"))
                    if not row:
                        return self.reply(dict(detail="No longer waiting"), 404)
                    row["allow"] = body.get("allow") is True
                    row["event"].set()
                    return self.reply(True)
                if self.path == "/ask" and hasattr(box, "asked"):
                    return box.asked(self, body)
                if self.path != "/turn":
                    return self.reply(dict(detail="Not found"), 404)
                if not all(isinstance(body.get(k), str) for k in ("system", "text", "session")) or not isinstance(body.get("history", []), list):
                    raise ValueError("Check the request")
            except (ValueError, TypeError, subprocess.SubprocessError) as why:
                return self.reply(dict(detail=str(why) if type(why) is ValueError else "Check the request"), 400)
            self.turn(body)

        def turn(self, body):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            stop, lock, over = speak.Stop(), threading.Lock(), threading.Event()

            def say(event):
                with lock:
                    try:
                        self.wfile.write(json.dumps(event).encode() + b"\n")
                        self.wfile.flush()
                    except OSError:
                        stop.set()  # the worker hung up, which is how Stop arrives

            def beat():
                while not over.wait(1):
                    say(dict(beat=1))

            threading.Thread(target=beat, daemon=True).start()
            try:
                box.turn(body, say, stop)
            finally:
                over.set()

    return http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)


def run(kind):
    protect()
    os.umask(0o077)
    main = kind(os.environ["HOME"], os.environ["GENESIS_TOOLS"], os.environ.pop("BOX_TOKEN"))
    threading.Thread(target=main.prepare, daemon=True).start()
    print(main.product, "box is ready", flush=True)
    try:
        serve(main).serve_forever()
    except KeyboardInterrupt:
        sys.exit()


if __name__ == "__main__":
    run(Box)
