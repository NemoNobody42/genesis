"""Work an agent carries on with by itself: goals over many sittings, follow-ups, notes and exact arithmetic.

Everything here is bounded. A goal has a number of sittings, stops when nothing moves, and the same
permissions and approvals hold as in chat. Text that could outlive a task goes through the firewall first.
"""
import ast
import json
import math
import operator
import re
import secrets
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

import firewall
from firewall import Refused

GOALS, STEPS, SITTINGS, MOST = 12, 20, 12, 60
IDLE = 3  # sittings in a row without a recorded step before it stops and says so
LATER, CHAIN = 20, 8  # follow-ups waiting, and how many may each lead to the next
NOTES, NOTE, SHELF = 40, 20000, 200000
OPEN = ("working", "paused", "blocked")


def words(text):
    return {w for w in re.findall(r"\w+", str(text).lower()) if len(w) > 3 or w.isdigit()}


def related(facts, text, taken=25, limit=12):
    """Older facts that share words with what was just said. The newest `taken` are shown anyway."""
    want = words(text)
    scored = [(len(want & words(" ".join(map(str, f)))), f) for f in facts[taken:]] if want else []
    return [f for n, f in sorted((s for s in scored if s[0]), key=lambda s: -s[0])[:limit]]


def moment(zone):
    now = datetime.now(ZoneInfo(zone))
    return now.strftime("%A %Y-%m-%d %H:%M") + f" ({zone})"


# Arithmetic

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}
_CALLS = dict(abs=abs, round=round, min=min, max=max, sqrt=math.sqrt, log=math.log, log10=math.log10, exp=math.exp,
              sin=math.sin, cos=math.cos, tan=math.tan, radians=math.radians, degrees=math.degrees, floor=math.floor, ceil=math.ceil)
_NAMES = dict(pi=math.pi, e=math.e)


def calculate(text):
    """Arithmetic only. The text is parsed, never run."""
    if not isinstance(text, str) or not 1 <= len(text) <= 500:
        raise ValueError
    try:
        tree = ast.parse(text.replace("^", "**").replace("×", "*").replace("÷", "/").strip(), mode="eval")
    except (SyntaxError, RecursionError, MemoryError):
        raise Refused("That is not arithmetic. Use numbers, + - * / // % ** and brackets.") from None

    def value(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id in _NAMES:
            return _NAMES[node.id]
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](value(node.operand))
        if isinstance(node, ast.BinOp):
            a, b = value(node.left), value(node.right)
            if isinstance(node.op, ast.Pow):
                if abs(b) > 1000 or abs(a) > 1 and abs(b) * math.log2(abs(a)) > 1000:
                    raise Refused("That number would be too large.")
                result = a ** b
            elif type(node.op) in _OPS:
                result = _OPS[type(node.op)](a, b)
            else:
                raise ValueError
            if isinstance(result, complex):
                raise ValueError
            return result
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _CALLS and not node.keywords and len(node.args) <= 50:
            return _CALLS[node.func.id](*map(value, node.args))
        raise ValueError

    try:
        result = value(tree.body)
        return str(round(result, 12) if isinstance(result, float) and abs(result) < 1e15 else result)
    except ZeroDivisionError:
        raise Refused("That divides by zero.") from None
    except (OverflowError, RecursionError):
        raise Refused("That number would be too large.") from None


# Tools

def _tool(name, about, properties, required):
    return dict(type="function", function=dict(name=name, description=about, parameters=dict(type="object", properties=properties, required=required)))


_TEXT, _WHOLE = dict(type="string"), dict(type="integer")
SET_GOAL = _tool("set_goal", "Take on a longer piece of work and keep going by yourself, over several sittings, until it is done. Use when the owner asks for something that needs many steps "
    "or time, not for what you can finish now. Give the outcome, and the steps in order. You start within a minute of this task ending.",
    dict(outcome=dict(type="string", description="What will be true when it is done, with any limits the owner gave"), steps=dict(type="array", items=_TEXT, maxItems=STEPS)), ["outcome", "steps"])
UPDATE_GOAL = _tool("update_goal", "Record progress on a goal. Call it in every sitting, after real work. status: working to go on later, done when the outcome is reached and you checked it, "
    "blocked when only the owner can help. wait_minutes delays the next sitting, for example while something waits for approval.",
    dict(goal=dict(type="string", description="The goal's id"), done=dict(type="array", items=_WHOLE, description="Numbers of the steps that are finished"),
         note=dict(type="string", description="What the next sitting needs to know: findings, what was tried, what comes next"),
         add_steps=dict(type="array", items=_TEXT), status=dict(type="string", enum=["working", "done", "blocked"]), wait_minutes=_WHOLE), ["goal", "status"])
FOLLOW_UP = _tool("follow_up", "Come back to something once, later. For reminders and for checking on a result. Give in_minutes, or at as YYYY-MM-DDTHH:MM in the owner's time zone. For repeating work use create_protocol.",
    dict(what=dict(type="string", description="What to do then, complete enough to act on without this conversation"), in_minutes=_WHOLE, at=_TEXT), ["what"])
WRITE_NOTE = _tool("write_note", "Keep a longer text for later, such as a draft, a list or research. Writing to a name again replaces it, unless append is true. Empty text deletes it.",
    dict(name=_TEXT, text=_TEXT, append=dict(type="boolean")), ["name", "text"])
READ_NOTE = _tool("read_note", "Read one of your notes. Leave name empty for the list.", dict(name=_TEXT), [])
CALCULATE = _tool("calculate", "Exact arithmetic. Use it instead of working out numbers yourself. Example: round((1250*1.19)/12, 2)", dict(expression=_TEXT), ["expression"])
NAMES = {t["function"]["name"] for t in (SET_GOAL, UPDATE_GOAL, FOLLOW_UP, WRITE_NOTE, READ_NOTE, CALCULATE)}


def line(text, most):
    text = " ".join(str(text).split()) if isinstance(text, str) else ""
    if not 1 <= len(text) <= most:
        raise ValueError
    return text


class Goals:
    def __init__(self, get, put, log, message, shield):
        self.get, self.put, self.log, self.message, self.shield = get, put, log, message, shield
        self.now, self.depth = None, 0  # the goal being worked on, and how long the current chain of follow-ups is

    def all(self):
        return self.get("goals", [])

    def tools(self, interactive, unattended):
        """What this task may use. New commitments need approved instructions, like protocols do."""
        found = [WRITE_NOTE, READ_NOTE, CALCULATE]
        if self.get("approved"):
            found += [SET_GOAL] if interactive else []
            found += [FOLLOW_UP] if interactive or unattended else []
            found += [UPDATE_GOAL] if any(g["state"] in OPEN for g in self.all()) else []
        return found

    def use(self, name, args):
        if name == "calculate":
            return calculate(args.get("expression"))
        if name == "read_note":
            return self.read_note(args.get("name") or "")
        if name == "write_note":
            return self.write_note(args)
        if not self.get("approved"):
            raise PermissionError
        if name == "set_goal":
            self.shield.lasting("take on goals")
            g = self.add(args.get("outcome"), args.get("steps"))
            return f"Goal {g['id']} saved. You start on it by yourself within a minute of this task ending, for up to {g['most']} sittings. Tell the owner your plan briefly."
        if name == "follow_up":
            return self.follow_up(args)
        return self.update(args)

    # Goals

    def add(self, outcome, steps, most=SITTINGS):
        goals = self.all()
        if sum(g["state"] in OPEN for g in goals) >= GOALS:
            raise Refused(f"There are already {GOALS} open goals. Finish or remove one first.")
        if not isinstance(steps, list) or len(steps) > STEPS or type(most) is not int or not 1 <= most <= MOST:
            raise ValueError
        g = dict(id=secrets.token_hex(3), outcome=line(outcome, 2000), steps=[dict(text=line(s, 500), done=False) for s in steps], note="", state="working",
                 why="", most=most, used=0, idle=0, next=int(time.time()), t=int(time.time()))
        # Old finished goals make room.
        ended = [x for x in goals if x["state"] not in OPEN][-20:]
        self.put("goals", [x for x in goals if x["state"] in OPEN or x in ended] + [g])
        self.log("Goal started: " + g["outcome"][:80])
        return g

    def update(self, args):
        goals = self.all()
        g = next((g for g in goals if g["id"] == args.get("goal") and g["state"] in OPEN), None)
        if not g:
            raise Refused("There is no open goal with that id. Open goals: " + json.dumps([dict(id=x["id"], outcome=x["outcome"][:80]) for x in goals if x["state"] in OPEN], ensure_ascii=False))
        done, more, status, wait = args.get("done") or [], args.get("add_steps") or [], args.get("status"), args.get("wait_minutes") or 0
        note = args.get("note") or ""
        if (status not in ("working", "done", "blocked") or not isinstance(done, list) or any(type(n) is not int or not 1 <= n <= len(g["steps"]) for n in done)
                or not isinstance(more, list) or len(g["steps"]) + len(more) > STEPS or type(wait) is not int or not 0 <= wait <= 43200 or not isinstance(note, str)):
            raise ValueError
        moved = any(not g["steps"][n - 1]["done"] for n in done)
        if note or more:
            self.shield.lasting("write to a goal")  # it would carry a trick into the next sitting
            note = firewall.clean(note)[0].strip()[:3000]
            moved |= bool(note) and note != g["note"]
            g["note"] = note or g["note"]
            g["steps"] += [dict(text=line(s, 500), done=False) for s in more]
        for n in done:
            g["steps"][n - 1]["done"] = True
        left = [i for i, s in enumerate(g["steps"], 1) if not s["done"]]
        if status == "done" and left:
            self.put("goals", goals)
            raise Refused(f"Not finished yet: steps {', '.join(map(str, left))} are open. Do them, or mark them in done if they turned out to be unnecessary, and say why in note.")
        if moved or status != "working":
            g["idle"] = 0
        if g["state"] == "working" or status == "done":  # a paused goal stays paused, whatever the agent says
            g["state"], g["why"] = status, "Needs you." if status == "blocked" else ""
        g["next"] = int(time.time()) + 60 * max(1, wait) if g["state"] == "working" else None
        if status == "done":
            g["ended"] = int(time.time())
        self.put("goals", goals)
        self.log({"done": "Goal reached: ", "blocked": "Goal needs you: "}.get(g["state"], "Goal progress: ") + g["outcome"][:80])
        return {"done": "Goal closed. Report the outcome to the owner.", "blocked": "Goal stopped. Tell the owner exactly what you need."}.get(
            g["state"], "Saved. " + (f"Steps left: {', '.join(map(str, left))}. " if left else "Every step is done. ") + "Go on now if you can, or end this task and continue in the next sitting.")

    def due(self):
        return min((g for g in self.all() if g["state"] == "working" and g["next"] and g["next"] <= time.time()), key=lambda g: g["next"], default=None)

    def sit(self, ident):
        """The text for the next sitting, or nothing when it has to stop here."""
        goals = self.all()
        g = next(g for g in goals if g["id"] == ident)
        why = (f"It used all {g['most']} sittings." if g["used"] >= g["most"] else f"Nothing moved in {IDLE} sittings." if g["idle"] >= IDLE else "")
        if why:
            g.update(state="blocked", why=why, next=None)
            self.put("goals", goals)
            self.log("Goal stopped: " + g["outcome"][:80])
            self.message("assistant", f"I stopped working on this goal: {g['outcome']}\n\n{why} Open Protocols to see how far it got, and select Continue to let me go on.")
            return None
        g["used"] += 1
        g["idle"] += 1  # update_goal takes it back
        g["next"] = int(time.time()) + 60 * 2 ** (g["idle"] - 1)
        self.put("goals", goals)
        self.now = ident
        self.log("Working on goal: " + g["outcome"][:80])
        return self.brief(g)

    def brief(self, g):
        steps = "\n".join(f"{i}. [{'done' if s['done'] else 'open'}] {s['text']}" for i, s in enumerate(g["steps"], 1))
        note = g["note"] if g["note"] and not firewall.scan(g["note"]) else ""
        return (f"Goal {g['id']}, sitting {g['used']} of {g['most']}: {g['outcome']}\n{steps or 'No steps yet. Add them with update_goal.'}"
                + (f"\n\nYour note from last time: {note}" if note else "")
                + "\n\nWork on the open steps with your tools now. Then call update_goal, and tell the owner in one or two sentences what changed.")

    def stopped(self):
        """The owner pressed Stop while a goal was being worked on. It must not start again by itself."""
        goals = self.all()
        g = next((g for g in goals if g["id"] == self.now and g["state"] == "working"), None)
        if g:
            g.update(state="paused", next=None)
            self.put("goals", goals)
            self.log("Goal paused: " + g["outcome"][:80])
        self.now = None

    def wait(self):
        """It asked the owner something. The goal rests until that is answered."""
        goals = self.all()
        g = next((g for g in goals if g["id"] == self.now and g["state"] == "working"), None)
        if not g:
            return None
        g.update(state="blocked", why="Waits for your answer in the chat.", next=None, idle=0)
        self.put("goals", goals)
        return g["id"]

    def answered(self, ident):
        goals = self.all()
        g = next((g for g in goals if g["id"] == ident and g["state"] == "blocked"), None)
        if g:
            g.update(state="working", why="", next=int(time.time()) + 60)
            self.put("goals", goals)

    # Follow-ups

    def follow_up(self, args):
        self.shield.lasting("set follow-ups")
        later, zone = self.get("later", []), ZoneInfo(self.get("config").get("timezone", "UTC"))
        what, soon, at = line(args.get("what"), 2000), args.get("in_minutes"), args.get("at")
        if len(later) >= LATER:
            raise Refused(f"{LATER} follow-ups are already waiting.")
        if self.depth >= CHAIN:
            raise Refused("This has already followed up on itself many times. Ask the owner whether to go on.")
        if bool(soon) == bool(at):
            raise ValueError
        if soon:
            if type(soon) is not int or not 1 <= soon <= 527040:
                raise ValueError
            when = time.time() + 60 * soon
        else:
            when = datetime.fromisoformat(at)
            when = (when if when.tzinfo else when.replace(tzinfo=zone)).timestamp()
            if when < time.time() - 60:
                raise Refused("That time has passed. It is now " + moment(str(zone)) + ".")
            if when > time.time() + 366 * 86400:
                raise Refused("That is more than a year away.")
        self.put("later", later + [dict(id=secrets.token_hex(6), t=int(when), what=what, depth=self.depth + 1)])
        self.log("Follow-up set: " + what[:80])
        return "Set for " + datetime.fromtimestamp(when, zone).strftime("%A %Y-%m-%d %H:%M") + "."

    def ready(self):
        """Take the next follow-up whose time has come."""
        later = sorted(self.get("later", []), key=lambda f: f["t"])
        if later and later[0]["t"] <= time.time():
            self.put("later", later[1:])
            self.depth = later[0]["depth"]
            self.log("Follow-up started: " + later[0]["what"][:80])
            return "A follow-up you set earlier is due now. If it is a reminder for the owner, give it to them. Otherwise do it.\n\n" + later[0]["what"]

    def begin(self, origin):
        """A new task. What the last one was about no longer counts."""
        if origin not in ("goal", "result"):
            self.now = None
        if origin not in ("followup", "result"):
            self.depth = 0

    # Notes

    def write_note(self, args):
        notes, name, text = self.get("notes", {}), line(args.get("name"), 80), args.get("text")
        if not isinstance(text, str) or type(args.get("append", False)) is not bool:
            raise ValueError
        if not text:
            if notes.pop(name, None) is None:
                raise Refused("There is no note with that name.")
            self.put("notes", notes)
            self.log("Note deleted: " + name)
            return "Deleted."
        self.shield.lasting("write notes")
        text = firewall.clean((notes.get(name, {}).get("text", "") + "\n" if args.get("append") and name in notes else "") + text)[0]
        if len(text) > NOTE:
            raise Refused(f"A note holds {NOTE:,} characters. Split it into several.")
        notes[name] = dict(text=text, t=int(time.time()))
        if len(notes) > NOTES or sum(len(n["text"]) for n in notes.values()) > SHELF:
            raise Refused("The notes are full. Delete one that is no longer needed.")
        self.put("notes", notes)
        self.log("Note saved: " + name)
        return "Saved."

    def read_note(self, name):
        notes = self.get("notes", {})
        if not name:
            return json.dumps([dict(name=k, characters=len(n["text"]), saved=time.strftime("%Y-%m-%d", time.gmtime(n["t"]))) for k, n in notes.items()], ensure_ascii=False) if notes else "No notes yet."
        if name not in notes:
            raise Refused("There is no note with that name. Notes: " + ", ".join(notes))
        return self.shield.read("Your note", notes[name]["text"], NOTE + 1)

    # What the agent is told, and what the owner sees and does

    def about(self):
        text = ""
        going = [f"{g['id']} ({g['state']}): {g['outcome'][:120]}" for g in self.all() if g["state"] in OPEN]
        if going and self.get("approved"):
            text += " Open goals: " + json.dumps(going, ensure_ascii=False) + "."
        notes = list(self.get("notes", {}))
        return text + (" Your notes: " + json.dumps(notes, ensure_ascii=False) + "." if notes else "")

    def view(self):
        return dict(goals=self.all()[::-1], later=sorted(self.get("later", []), key=lambda f: f["t"]), notes=[dict(name=k, **n) for k, n in self.get("notes", {}).items()])

    def planned(self):
        return ([dict(t=g["next"], name="Goal: " + g["outcome"][:60]) for g in self.all() if g["state"] == "working" and g["next"]]
                + [dict(t=f["t"], name="Follow-up: " + f["what"][:60]) for f in self.get("later", [])])

    def owner(self, body):
        command, ident = body.get("command"), body.get("id")
        if command == "create":
            if self.get("config").get("engine", "genesis") != "genesis":
                raise HTTPException(409, "Goals need the Resonance engine")
            if not self.get("approved"):
                raise HTTPException(409, "Approve this agent's instructions first")
            try:
                self.add(body.get("outcome"), body.get("steps") or [], body.get("most", SITTINGS))
            except Refused as exc:
                raise HTTPException(409, str(exc))
            except ValueError:
                raise HTTPException(400, f"Describe the goal, with up to {STEPS} short steps and 1 to {MOST} sittings")
            return True
        if command in ("forget", "unnote"):
            if command == "forget":
                self.put("later", [f for f in self.get("later", []) if f["id"] != ident])
                self.log("You removed a follow-up")
            else:
                self.put("notes", {k: n for k, n in self.get("notes", {}).items() if k != ident})
                self.log("You deleted a note")
            return True
        goals = self.all()
        g = next((g for g in goals if g["id"] == ident), None)
        if not g:
            raise HTTPException(404, "Unknown goal")
        if command == "delete":
            goals.remove(g)
        elif command == "pause" and g["state"] == "working":
            g.update(state="paused", next=None)
        elif command == "continue" and g["state"] in ("paused", "blocked"):
            # Continuing is the owner's word for another round.
            g.update(state="working", why="", idle=0, next=int(time.time()), most=g["used"] + SITTINGS if g["used"] >= g["most"] else g["most"])
        else:
            raise HTTPException(409, "This goal is not in that state any more")
        self.put("goals", goals)
        self.log({"delete": "You removed a goal", "pause": "You paused a goal", "continue": "You let a goal continue"}[command])
        return True
