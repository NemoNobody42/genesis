"""How Resonance talks to agents that are not its own: chat addresses, A2A, and ACP programs.

Only the standard library is used, because the connector carries this file to other machines.
Everything blocks. A Stop ends whatever is going on from another thread.
"""

import contextlib
import hashlib
import http.client
import json
import os
import queue
import select
import signal
import ssl
import subprocess
import threading
import time
import uuid
from urllib.parse import quote, urljoin, urlsplit

MOST = 8_000_000  # bytes in one answer
SAID = 200_000  # characters kept of one reply
LIMIT = 1700  # seconds for one task, including the time an approval waits
SILENT = "It finished without saying anything."


class Trouble(Exception):
    """Something the owner can act on. The text is safe to show."""


class Locked(Trouble):
    """The program needs the owner to sign in."""


class Ending(Trouble):
    """This program was stopped. The next message needs a new one."""


class Stopped(Exception):
    pass


class Stop:
    """Set once. Runs what was registered, such as closing a connection."""

    def __init__(self):
        self.lock, self.on, self.undo = threading.Lock(), False, []

    def set(self):
        with self.lock:
            self.on, undo, self.undo = True, self.undo, []
        for do in undo:
            with contextlib.suppress(Exception):
                do()

    def then(self, do):
        with self.lock:
            if not self.on:
                self.undo.append(do)
                return
        do()

    def check(self):
        if self.on:
            raise Stopped


# Addresses

_TLS = None


def _tls():
    global _TLS
    _TLS = _TLS or ssl.create_default_context()
    return _TLS


@contextlib.contextmanager
def request(method, url, body=None, headers=None, stop=None, timeout=30):
    """One request. Redirects are not followed, so a key never travels further than the address it is for."""
    at = urlsplit(url)
    if at.scheme not in ("http", "https") or not at.hostname or at.username is not None:
        raise Trouble("The address is not valid.")
    kind = http.client.HTTPSConnection if at.scheme == "https" else http.client.HTTPConnection
    extra = dict(context=_tls()) if at.scheme == "https" else {}
    link = kind(at.hostname, at.port, timeout=timeout, **extra)
    try:
        link.connect()
        if stop:
            sock = link.sock
            stop.then(lambda: sock.shutdown(2))
        data = json.dumps(body).encode() if body is not None else None
        link.request(method, (at.path or "/") + ("?" + at.query if at.query else ""), data,
                     {"Accept": "application/json", "User-Agent": "Resonance", **({"Content-Type": "application/json"} if data else {}), **(headers or {})})
        # Waiting in short turns, because Windows does not wake a reader when its connection is shut down.
        end = time.monotonic() + timeout
        while stop and not select.select([link.sock], [], [], 0.5)[0]:
            stop.check()
            if time.monotonic() > end:
                raise TimeoutError
        yield link.getresponse()
    except (OSError, http.client.HTTPException) as exc:
        if stop:
            stop.check()
        raise Trouble("It took too long to answer." if isinstance(exc, TimeoutError) else "It did not answer. Check that it is running and that its address is right.") from exc
    finally:
        link.close()


def fetch(method, url, body=None, headers=None, stop=None, timeout=30):
    """The JSON at an address."""
    with request(method, url, body, headers, stop, timeout) as r:
        data = r.read(MOST + 1)
        if stop:
            stop.check()
        if r.status in (401, 403):
            raise Trouble("It refused the key.")
        if r.status >= 300:
            raise Trouble(f"It answered with error {r.status}.")
        if len(data) > MOST:
            raise Trouble("Its answer was too long.")
    try:
        return json.loads(data)
    except ValueError:
        raise Trouble("Its answer was not in a form Resonance understands.") from None


def bearer(token):
    return {"Authorization": "Bearer " + token} if token else {}


# OpenAI-style chat

def proof(at):
    """The key, in the header this program wants it in."""
    return {at["header"]: at["token"]} if at.get("header") and at.get("token") else bearer(at.get("token"))


SENDERS = ("owner", "agent", "automation")


def speaker(sender):
    """Who a message is from, for an agent that treats people differently. The console sets it, never the message."""
    if not isinstance(sender, dict) or sender.get("kind") not in SENDERS:
        return {}
    name = sender.get("name")
    name = quote(name.strip()[:100], safe="", errors="replace") if isinstance(name, str) else ""
    return {"X-Agent-Sender": sender["kind"], **({"X-Agent-Sender-Name": name} if name else {})}


def chat(at, ask, stop, **_):
    """Most of these remember nothing, so the recent conversation goes along."""
    told = [m for m in ask.get("history", []) if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
    answer = fetch("POST", at["url"].rstrip("/") + "/chat/completions", dict(
        model=at.get("model") or "default", user=ask["session"], stream=False,
        messages=[dict(role="system", content=ask["system"]), *told, dict(role="user", content=ask["text"])],
        # Noesis keeps its conversations apart by this. Others could refuse a field they do not know.
        **(dict(chat_id=ask["session"]) if str(at.get("header", "")).lower().startswith("x-noesis-") else {})),
        {**proof(at), **speaker(ask.get("sender"))}, stop, LIMIT)
    use = answer.get("usage") if isinstance(answer, dict) else None
    ask["used"] = [use.get("prompt_tokens"), use.get("completion_tokens")] if isinstance(use, dict) else None
    try:
        return str(answer["choices"][0]["message"]["content"] or "").strip()[:SAID] or SILENT
    except (KeyError, IndexError, TypeError):
        raise Trouble("Its answer was not in a form Resonance understands.") from None


def chat_card(at, stop=None):
    """What is at a chat address."""
    found = fetch("GET", at["url"].rstrip("/") + "/models", None, proof(at), stop, 10)
    try:
        return dict(models=[str(m["id"])[:200] for m in found["data"]][:50])
    except (KeyError, TypeError):
        raise Trouble("There is no OpenAI-style chat at this address.") from None


# A2A, versions 0.3 and 1.0

def a2a_card(at, stop=None):
    base = at["url"].rstrip("/") + "/"
    card = None
    for name in (".well-known/agent-card.json", ".well-known/agent.json"):
        try:
            card = fetch("GET", urljoin(base, name), None, bearer(at.get("token")), stop, 10)
            break
        except Trouble as why:
            if "error 404" not in str(why):
                raise
    if not isinstance(card, dict):
        raise Trouble("There is no A2A agent at this address.")
    offers = [(i.get("url"), str(i.get("protocolVersion") or "1.0")) for i in card.get("supportedInterfaces") or []
              if isinstance(i, dict) and str(i.get("protocolBinding", "")).upper() == "JSONRPC"]
    if card.get("url") and str(card.get("preferredTransport") or "JSONRPC").upper() == "JSONRPC":
        offers.append((card["url"], "0.3"))
    for url, version in offers:
        if not isinstance(url, str) or version.split(".")[0] not in ("0", "1"):
            continue
        # A card must not send the key, or the conversation, to somewhere else.
        if urlsplit(url)[:2] != urlsplit(at["url"])[:2]:
            raise Trouble("This agent asks to be called at another address. Enter that address instead.")
        return dict(name=str(card.get("name") or "")[:80], about=str(card.get("description") or "")[:300], call=url, version=version)
    raise Trouble("This A2A agent does not offer JSON-RPC, the form Resonance uses.")


def _words(parts):
    return "\n".join(p["text"] for p in parts or [] if isinstance(p, dict) and isinstance(p.get("text"), str))


def told(ask):
    """A fingerprint of the standing instructions, without the note that differs with every message."""
    return hashlib.sha256(ask["system"].replace(ask.get("note", "").strip() or "\0", "").encode("utf8", "replace")).hexdigest()


def renewed(ask, memory):
    """A running conversation keeps the instructions it began with. When the owner changed them, they go along once more."""
    if memory.get("told " + ask["session"]) == told(ask):
        return ""
    return "Your standing instructions, as they are now. They replace any from before:\n" + ask["system"] + "\n\nThe message now:\n"


def a2a(at, ask, stop, memory, **_):
    """One message, then asking how the task goes until it ends or needs the owner."""
    card = a2a_card(at, stop)
    new = not card["version"].startswith("0")
    kept = memory.get(ask["session"]) or {}
    text = renewed(ask, memory) + ask["text"] if kept else ask["system"] + "\n\n" + ask["text"]
    note = dict(messageId=uuid.uuid4().hex, role="ROLE_USER" if new else "user", parts=[dict(text=text) if new else dict(kind="text", text=text)], **kept)
    if not new:
        note["kind"] = "message"

    def call(method, params, seconds=60):
        answer = fetch("POST", card["call"], dict(jsonrpc="2.0", id=uuid.uuid4().hex, method=method, params=params),
                       {**bearer(at.get("token")), "A2A-Version": "1.0" if new else "0.3"}, stop, seconds)
        if not isinstance(answer, dict) or not isinstance(answer.get("result"), dict):
            raise Trouble("The agent could not do this.")
        return answer["result"]

    result = call("SendMessage" if new else "message/send", dict(message=note, configuration={"returnImmediately" if new else "blocking": new}), LIMIT)
    memory["told " + ask["session"]] = told(ask)
    if "message" in result and new or result.get("kind") == "message":
        said = result["message"] if new else result
        memory[ask["session"]] = {k: said[k] for k in ("contextId",) if isinstance(said.get(k), str)}
        return _words(said.get("parts"))[:SAID] or SILENT
    task = result.get("task") if new else result
    wait, end = 1, time.monotonic() + LIMIT
    while True:
        try:
            ident, state = task["id"], str(task["status"]["state"]).upper().removeprefix("TASK_STATE_").replace("-", "_")
        except (KeyError, TypeError):
            raise Trouble("Its answer was not in a form Resonance understands.") from None
        if state not in ("SUBMITTED", "WORKING"):
            break
        if time.monotonic() > end:
            raise Trouble("It took too long.")
        try:
            for _ in range(wait * 4):
                stop.check()
                time.sleep(0.25)
            wait = min(wait + 1, 5)
            task = call("GetTask" if new else "tasks/get", dict(id=ident))
        except Stopped:
            with contextlib.suppress(Exception):
                fetch("POST", card["call"], dict(jsonrpc="2.0", id="stop", method="CancelTask" if new else "tasks/cancel", params=dict(id=ident)),
                      {**bearer(at.get("token")), "A2A-Version": "1.0" if new else "0.3"}, None, 10)
            raise
    status = _words((task["status"].get("message") or {}).get("parts"))
    made = "\n\n".join(filter(None, (_words(a.get("parts")) for a in task.get("artifacts") or [] if isinstance(a, dict))))
    follow = {"contextId": task["contextId"]} if isinstance(task.get("contextId"), str) else {}
    if state in ("INPUT_REQUIRED", "AUTH_REQUIRED"):
        follow["taskId"] = ident  # the next message answers this
    memory[ask["session"]] = follow
    if state in ("FAILED", "REJECTED", "CANCELED"):
        raise Trouble("The agent could not do this. " + status[:300])
    return ("\n\n".join(filter(None, (made, status))) or SILENT)[:SAID]


# ACP, a program on the same machine that is spoken to over its input and output

def kill(proc):
    """The program and what it started."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(Exception):
        proc.wait(5)


class Program:
    """One running ACP agent. It stays up between messages, and so does its conversation."""

    def __init__(self, command, folder, tools=None):
        os.makedirs(folder, exist_ok=True)
        options = dict(creationflags=subprocess.CREATE_NO_WINDOW) if os.name == "nt" else dict(start_new_session=True)
        try:
            self.proc = subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **options)
        except OSError:
            raise Trouble("Its program could not be started on that machine.") from None
        self.folder, self.tools = str(folder), tools
        self.lock, self.turn, self.number, self.waiting = threading.Lock(), threading.Lock(), 0, {}
        self.session = self.owner = None
        self.ending = False
        self.hear = self.permit = None
        self.opened = lambda got: None  # called with what the program said about a conversation it opened
        threading.Thread(target=self.read, daemon=True).start()
        try:
            got = self.call("initialize", dict(protocolVersion=1, clientCapabilities=dict(fs=dict(readTextFile=False, writeTextFile=False), terminal=False),
                                               clientInfo=dict(name="genesis", title="Resonance", version="1")), 90)
        except BaseException:
            self.close()
            raise
        can = got.get("agentCapabilities") or {}
        self.loads, self.http = can.get("loadSession") is True, (can.get("mcpCapabilities") or {}).get("http") is True

    def alive(self):
        return not self.ending and self.proc.poll() is None

    def close(self):
        kill(self.proc)

    def send(self, data):
        with self.lock:
            try:
                self.proc.stdin.write(json.dumps(dict(data, jsonrpc="2.0")).encode() + b"\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                raise Trouble("The agent's program stopped.") from None

    def read(self):
        for line in iter(lambda: self.proc.stdout.readline(MOST), b""):
            try:
                item = json.loads(line)
            except ValueError:
                continue  # some programs print other things too
            if not isinstance(item, dict):
                continue
            try:
                if "method" not in item:
                    box = self.waiting.pop(item.get("id"), None)
                    if box:
                        box.put(item)
                elif item["method"] == "session/update":
                    if self.hear:
                        self.hear((item.get("params") or {}).get("update") or {})
                elif item["method"] == "session/request_permission":
                    threading.Thread(target=self.ask, args=(item,), daemon=True).start()
                elif "id" in item:
                    self.send(dict(id=item["id"], error=dict(code=-32601, message="Not supported")))
            except Exception:
                continue  # one odd message must not end the conversation
        for box in list(self.waiting.values()):
            box.put(None)

    def ask(self, item):
        """Pass its question on. Without a clear yes, for this one time, the answer is no."""
        params, allowed = item.get("params") or {}, False
        options = [o for o in params.get("options") or [] if isinstance(o, dict)]
        once = next((o["optionId"] for o in options if o.get("kind") == "allow_once"), None)
        no = next((o["optionId"] for o in options if o.get("kind") == "reject_once"), None)
        with contextlib.suppress(Exception):
            allowed = once is not None and self.permit is not None and self.permit(params.get("toolCall") or {}) is True
        pick = once if allowed else no
        with contextlib.suppress(Trouble):
            self.send(dict(id=item["id"], result=dict(outcome=dict(outcome="selected", optionId=pick) if pick is not None else dict(outcome="cancelled"))))

    def ask_first(self, got=None):
        """Antigravity may start in a mode that runs some commands without asking. If this is refused, the conversation does not go on."""
        self.call("session/set_mode", dict(sessionId=self.session, modeId="default"), 60)

    def call(self, method, params, seconds, stop=None):
        with self.lock:
            self.number += 1
            ident = self.number
        box = self.waiting[ident] = queue.Queue()
        self.send(dict(id=ident, method=method, params=params))
        end = time.monotonic() + seconds
        while True:
            try:
                answer = box.get(timeout=0.25)
                break
            except queue.Empty:
                if not self.alive() and box.empty():
                    answer = None
                    break
                if stop:
                    stop.check()
                if time.monotonic() > end:
                    self.waiting.pop(ident, None)
                    raise Trouble("It took too long.") from None
        if answer is None:
            raise Trouble("The agent's program stopped. Start it once by hand on that machine to see why.")
        if "error" in answer:
            wrong = answer["error"] if isinstance(answer["error"], dict) else {}
            if wrong.get("code") == -32000:
                raise Locked("It is not signed in. Open it once by hand on that machine and sign in.")
            raise Trouble("The agent reported a problem: " + str(wrong.get("message") or "unknown")[:200])
        return answer.get("result") or {}

    def open(self, ask, memory):
        """This chat's conversation: the running one, a saved one, or a new one."""
        if self.owner == ask["session"]:
            return False
        servers = [dict(type="http", name="genesis", url=self.tools["url"], headers=[dict(name="Authorization", value="Bearer " + self.tools["token"])])] if self.tools and self.http else []
        place = dict(cwd=self.folder, mcpServers=servers)
        saved = memory.get(ask["session"])
        if saved and self.loads:
            try:
                got = self.call("session/load", dict(place, sessionId=saved), 120)
                self.session = saved
                self.opened(got)
                self.owner = ask["session"]
                return False
            except Trouble:
                if not self.alive():
                    raise
        got = self.call("session/new", place, 120)
        self.session = got.get("sessionId")
        if not isinstance(self.session, str):
            raise Trouble("The agent could not start a conversation.")
        self.opened(got)
        self.owner = ask["session"]
        memory[ask["session"]] = self.session
        return True

    def say(self, ask, stop, memory, permit=None, step=None):
        said, steps = [], {}

        def hear(update):
            kind = update.get("sessionUpdate")
            if kind == "agent_message_chunk":
                text = (update.get("content") or {}).get("text")
                if isinstance(text, str) and sum(map(len, said)) < SAID:
                    said.append(text)
            elif kind in ("tool_call", "tool_call_update"):
                ident = str(update.get("toolCallId"))
                row = steps.setdefault(ident, dict(title="A step", ok=True, told=False))
                if update.get("title"):
                    row["title"] = str(update["title"])[:160]
                if kind == "tool_call" and "".join(said).strip():
                    said.append("\n\n")
                if update.get("status") in ("completed", "failed") and not row["told"]:
                    row.update(ok=update["status"] == "completed", told=True)
                    if step:
                        step(row["title"], row["ok"])

        with self.turn:
            if self.ending:
                raise Ending("The agent's program stopped.")
            self.hear = None  # a loaded conversation repeats itself, and that is not an answer
            fresh = self.open(ask, memory)
            self.hear, self.permit = hear, permit
            text = ask.get("note", "") + ask["text"]
            if fresh:
                past = "\n".join(f"{m['role']}: {m['content']}" for m in ask.get("history", []) if isinstance(m.get("content"), str))[-12000:]
                text = ask["system"] + ("\n\nThe conversation so far, for reference:\n" + past if past else "") + "\n\nThe message now:\n" + text
            else:
                text = renewed(ask, memory) + text
            try:
                done = self.call("session/prompt", dict(sessionId=self.session, prompt=[dict(type="text", text=text)]), LIMIT, stop)
            except Stopped:
                self.ending = True  # the next message gets a new program
                with contextlib.suppress(Trouble):
                    self.send(dict(method="session/cancel", params=dict(sessionId=self.session)))
                time.sleep(2)
                self.close()  # a step that ignores the request must not go on
                raise
            finally:
                self.hear = self.permit = None
            memory["told " + ask["session"]] = told(ask)
        text = "".join(said).strip()
        if done.get("stopReason") == "refusal":
            raise Trouble("The agent refused this request.")
        if done.get("stopReason") in ("max_tokens", "max_turn_requests"):
            text += "\n\n(It reached its own limit before finishing. Ask it to continue.)"
        return text or SILENT


KINDS = dict(chat=(chat, chat_card), a2a=(a2a, a2a_card))
