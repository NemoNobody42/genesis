"""The owner talking to agents from Telegram.

Off until the owner picks, on the connection, the one account that is theirs. Messages from any other account, and from
groups, are dropped unread. Resonance asks Telegram for new messages, so nothing at home is opened to the internet.
What the owner writes goes to the agent they name, else to the one whose message they reply to, else to the one they
last spoke with. The answer goes back to the same chat. Approvals are only announced there. They are given in Resonance.
"""

import asyncio
import contextlib
import json
import re
import secrets
import time

import httpx

import channels
from updater import load, save

HOLD = 25  # seconds Telegram keeps a question for new messages open
STALE, KEEP = 3600, 86400  # seconds: after which a message is not acted on, and an answer no longer waited for
PART = 4000
PHONE = ("\nThe owner wrote this in Telegram, on another device. Your answer goes back there by itself, as plain text. Do not also send it with a tool. "
         "Keep it short. Pictures, files and choices you show stay in Resonance, so say when something is there.")
HELLO = r"(?:(?:hey|hi|hello|ok|okay|yo|dear|ask|tell)[\s,]+)?@?"


def plain(text):
    """Telegram shows the signs of Markdown as they are, so the usual ones go."""
    text = re.sub(r"(?m)^#{1,6} +", "", text)
    text = re.sub(r"(?m)^(\s*)[-*] +", r"\1• ", text)
    return re.sub(r"\*\*(.+?)\*\*|`([^`\n]+)`", lambda m: m[1] or m[2], text).strip()


def parts(text):
    """In pieces that Telegram takes, cut at a line or a word where there is one."""
    while len(text) > PART:
        cut = max(text.rfind("\n", PART // 2, PART), text.rfind(" ", PART // 2, PART))
        cut = cut if cut > 0 else PART
        yield text[:cut].rstrip()
        text = text[cut:].lstrip()
    if text:
        yield text


def named(text, agents):
    """Which agent this is for, when it starts with a name, or ends with one after a comma."""
    for slot, name in sorted(agents.items(), key=lambda a: -len(a[1])):
        word = re.escape(name)
        if re.match(HELLO + word + r"(?=$|[\s,:;.!?])", text, re.I) or re.search(r",\s*" + word + r"[?!.\s]*$", text, re.I):
            return slot
    return None


class Replies:
    def __init__(self, path, library, forward, bots, team, steps=lambda slot: 0):
        self.path, self.library, self.forward, self.bots, self.team, self.steps = path, library, forward, bots, team, steps
        kept = load(path)
        self.rooms, self.jobs = kept.get("rooms", {}), kept.get("jobs", [])  # by connection: how far it has read, who was met, who spoke last
        self.ears, self.faults, self.tasks = {}, {}, []

    def store(self):
        save(self.path, dict(rooms=self.rooms, jobs=self.jobs))
        with contextlib.suppress(OSError):
            self.path.chmod(0o600)

    def room(self, item):
        bot = item["token"].split(":")[0]
        here = self.rooms.get(item["id"])
        if not here or here["bot"] != bot:
            here = self.rooms[item["id"]] = dict(bot=bot, at=None, met={}, last=None, wrote={})
        return here

    def listening(self, item):
        return item["kind"] == "telegram" and bool(item.get("listen"))

    def about(self, item):
        return self.faults.get(item["id"], "") if self.listening(item) else ""

    def people(self, item):
        """Who has written to this bot. Only one program may ask Telegram at a time, and here that is this one."""
        return list(self.room(item)["met"].values())

    def wrote(self, slot, item, chat, message):
        """An agent sent something by itself. A reply to it is for that agent."""
        if self.listening(item) and str(chat) == channels.address(item["listen"]):
            self.remember(self.room(item), slot, message)
            self.store()

    @staticmethod
    def remember(room, slot, message):
        room["last"] = slot
        if type(message) is int:
            room["wrote"][str(message)] = slot
            room["wrote"] = dict(list(room["wrote"].items())[-200:])

    # Telegram

    async def call(self, item, method, wait=20, **body):
        async with httpx.AsyncClient(timeout=wait, trust_env=False) as client:
            r = await client.post(f"{item['url']}/bot{item['token']}/{method}", json=body)
            r.raise_for_status()
            return r.json()["result"]

    async def say(self, item, text, slot=None):
        """To the owner, and to nobody else."""
        text = re.sub(r"\[([^\]\n]{1,80})\]\(#[^)\n]{1,90}\)", r"\1", text)  # pages of Resonance open only there
        for part in parts(text):
            sent = await self.call(item, "sendMessage", chat_id=channels.address(item["listen"]), text=part)
            if slot is not None:
                self.remember(self.room(item), slot, sent.get("message_id") if isinstance(sent, dict) else None)
        self.store()

    async def listen(self, key):
        """One bot, until the owner changes or removes it."""
        while True:
            item = next((i for i in self.library.items if i["id"] == key), None)
            if not item or not self.listening(item):
                return
            room = self.room(item)
            try:
                if room["at"] is None:
                    # What was written before listening was switched on is not for the agents.
                    old = await self.call(item, "getUpdates", offset=-1)
                    room["at"] = old[-1]["update_id"] + 1 if old else 0
                    self.store()
                news = await self.call(item, "getUpdates", HOLD + 15, offset=room["at"], timeout=HOLD, allowed_updates=["message"])
                self.faults.pop(key, None)
                for update in news:
                    # Counted as read first: a message that makes trouble must not come again and again.
                    room["at"] = update["update_id"] + 1
                    self.store()
                    try:
                        await self.take(item, update)
                    except httpx.HTTPError:
                        raise
                    except Exception as exc:
                        print("A Telegram message was not handled:", type(exc).__name__, flush=True)
            except httpx.HTTPStatusError as error:
                code = error.response.status_code
                self.faults[key] = ("Telegram refused this bot's token." if code in (401, 404) else
                                    "Another program reads this bot's messages. Make a separate bot for Resonance." if code == 409 else "Telegram is not answering right now.")
                await asyncio.sleep(30)
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                self.faults[key] = "Telegram cannot be reached right now."
                await asyncio.sleep(15)

    async def take(self, item, update):
        m, room = update.get("message"), self.room(item)
        if not isinstance(m, dict) or not isinstance(m.get("chat"), dict) or not isinstance(m.get("from"), dict):
            return
        for face in channels.faces([update]):
            room["met"][face["id"]] = face
        room["met"] = dict(list(room["met"].items())[-50:])
        chat = m["chat"].get("id")
        if m["chat"].get("type") != "private" or m["from"].get("id") != chat or m["from"].get("is_bot") or str(chat) != channels.address(item["listen"]):
            return
        text = m.get("text") or m.get("caption") or ""
        if not isinstance(text, str) or not text.strip():
            return await self.say(item, "I can only read text here for now.")
        text = text.strip()
        if m.get("date", 0) < time.time() - STALE:
            return await self.say(item, "Resonance was off when you wrote “" + text[:60] + "”. Send it again if you still need it.")
        agents = {b["id"]: b["name"] for b in await self.bots() if b.get("name")}
        if not agents:
            return await self.say(item, "There is no agent yet. Set one up in Resonance.")
        if re.fullmatch(r"/(start|help|agents)(@\w+)?", text):
            return await self.say(item, "Your agents: " + ", ".join(agents.values()) + ".\nStart a message with a name to choose who gets it. Without a name it goes to the one you last spoke with.")
        slot = named(text, agents)
        if slot is None:
            answered = (m.get("reply_to_message") or {}).get("message_id")
            slot = next((s for s in (room["wrote"].get(str(answered)), room["last"], self.team.overseer, next(iter(agents))) if s in agents), None)
        elif re.fullmatch(HELLO + re.escape(agents[slot]) + r"[\s,:;.!?]*", text, re.I):
            self.remember(room, slot, None)
            return await self.say(item, f"You are talking to {agents[slot]} now.")
        # Words the owner passes on from someone else are not the owner's own.
        passed = bool(m.get("forward_origin") or m.get("forward_from") or m.get("forward_date"))
        tag = secrets.token_hex(8)
        body = dict(text="I forwarded this to you from Telegram. Tell me what it says and what I might do." if passed else text, about=PHONE, tag=tag,
                    **(dict(outside=["A message forwarded in Telegram", text]) if passed else {}))
        r = await self.forward(slot, "chat", body)
        if r.status_code != 200:
            detail = json.loads(r.body).get("detail")
            return await self.say(item, f"{agents[slot]} could not take this. " + ("It is paused. Continue it in Resonance." if "paused" in str(detail) else str(detail)[:200]))
        self.remember(room, slot, None)
        self.jobs.append(dict(ref=item["id"], slot=slot, name=agents[slot], tag=tag, seen=0, t=int(time.time()), told=0))
        self.jobs = self.jobs[-40:]
        self.store()

    # Answers

    async def follow(self, job):
        """Pass on what the agent has said since the last look. True when there is nothing more to wait for."""
        item = next((i for i in self.library.items if i["id"] == job["ref"]), None)
        if not item or not self.listening(item) or job["t"] < time.time() - KEEP:
            return True
        r = await self.forward(job["slot"], "heard", dict(tag=job["tag"]))
        if r.status_code != 200:
            return False  # restarting. Ask again
        now = json.loads(r.body)
        for text in now["said"][job["seen"]:]:
            await self.say(item, job["name"] + ":\n" + plain(text), job["slot"])
            job["seen"] += 1
            self.store()
        now["pending"] += self.steps(job["slot"])
        if now["pending"] > job["told"]:
            await self.say(item, f"{job['name']} needs your approval. Open Approvals in Resonance.")
        job["told"] = now["pending"]
        if now["open"]:
            job["quiet"] = 0
            if now["busy"] and not now["pending"]:
                with contextlib.suppress(httpx.HTTPError):
                    await self.call(item, "sendChatAction", chat_id=channels.address(item["listen"]), action="typing")
            return False
        job["quiet"] = job.get("quiet", 0) + 1  # twice, as an approved step begins a moment after the approval
        if job["quiet"] >= 2 and not job["seen"]:
            await self.say(item, f"{job['name']} did not answer. Look in Resonance, or try again.")
        return job["quiet"] >= 2

    async def answers(self):
        while True:
            await asyncio.sleep(3)
            for job in list(self.jobs):
                try:
                    over = await self.follow(job)
                except Exception as exc:
                    print("An answer for Telegram is waiting:", type(exc).__name__, flush=True)
                    continue
                if over and job in self.jobs:
                    self.jobs.remove(job)
                    self.store()

    async def watch(self):
        """Start listening where the owner switched it on, and stop where not."""
        while True:
            want = {(i["id"], i["token"], i["listen"]) for i in self.library.items if self.listening(i)}
            for key in [k for k, t in self.ears.items() if k not in want or t.done()]:
                self.ears.pop(key).cancel()
                self.faults.pop(key[0], None)
            for key in want - set(self.ears):
                self.ears[key] = asyncio.create_task(self.listen(key[0]))
            await asyncio.sleep(2)

    def wake(self):
        self.tasks = [asyncio.create_task(self.watch()), asyncio.create_task(self.answers())]
