"""Ways for an agent to reach people outside Resonance.

Each one is a connection like any other: the owner sets it up, picks who can be
written to and which agents may use it, and every message asks first unless the
owner allowed that agent. An agent can only write to the listed people, and
never sees the bot token, webhook address or password.
"""

import asyncio
import contextlib
import os
import re
import smtplib
import ssl
import time
from collections import defaultdict, deque
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from urllib.parse import unquote, urlsplit

# What people call it, the only address its key is sent to, and the longest message.
CHANNELS = {
    "telegram": ("Telegram", "https://api.telegram.org", 4000),
    "discord": ("Discord", "https://discord.com", 2000),
    "slack": ("Slack", "https://hooks.slack.com", 4000),
    "ntfy": ("Phone notifications", "", 1200),
    "email": ("Email", "", 20000),
}
PEOPLE = ("telegram", "email")  # the rest have one fixed destination
SINGLE = ("api", *(k for k in CHANNELS if k not in PEOPLE))
KEYS = {
    "telegram": r"\d{5,20}:[\w-]{30,80}",
    "discord": r"https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+",
    "slack": r"https://hooks\.slack\.com/(?:services|workflows|triggers)/[\w/-]+",
}
HOURLY = 30
_sent = defaultdict(deque)
author = lambda: ""  # the agent's name, set by its worker. Several may share one bot


def tidy(item):
    """What the owner typed, in the one form that is stored."""
    kind = item["kind"]
    item["url"] = CHANNELS[kind][1] or item["url"]
    item["token"] = item["token"].strip()
    if kind == "email" and re.fullmatch(r"[a-z]{4}( [a-z]{4}){3}", item["token"]):
        item["token"] = item["token"].replace(" ", "")  # Google shows app passwords in groups of four
    if kind not in PEOPLE:
        item["allow"] = []


def address(person):
    """The part of "Ann <12345>" or "ann@example.com" that a message is sent to."""
    return person.rsplit("<", 1)[1][:-1] if person.endswith(">") and "<" in person else person


def validate(c):
    kind, url, token = c["kind"], urlsplit(c["url"]), c.get("token") or ""
    if kind in KEYS and not re.fullmatch(KEYS[kind], token):
        raise ValueError("Invalid credential")
    if CHANNELS[kind][1] and c["url"] != CHANNELS[kind][1]:
        raise ValueError("Invalid service URL")
    if kind == "ntfy" and (url.scheme not in ("http", "https") or not url.hostname or url.username is not None or url.fragment
                           or url.query or not re.fullmatch(r"/[\w-]{1,64}", url.path) or not re.fullmatch("[!-~]*", token)):
        raise ValueError("Invalid topic")
    if kind == "email" and (url.scheme != "smtp" or not url.hostname or not url.port or url.path or url.query or url.fragment
                            or not mailbox(unquote(url.username or "")) or not token or not token.isprintable()):
        raise ValueError("Invalid mail account")
    to = [address(p) for p in c["allow"]]
    if len(to) != len(set(to)) or any(not p.isprintable() or len(p) > 200 for p in c["allow"]):
        raise ValueError("Invalid recipient")
    if any(not (mailbox(p) if kind == "email" else re.fullmatch(r"-?\d{1,20}", p)) for p in to):
        raise ValueError("Invalid recipient")


def mailbox(text):
    return bool(re.fullmatch(r"[\w.+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", text, re.A)) and parseaddr(text)[1] == text


def spec(c):
    title, _, most = CHANNELS[c["kind"]]
    props = {"text": dict(type="string", maxLength=most, description="Plain text, as the reader should see it")}
    if c["kind"] in PEOPLE:
        props = {"to": dict(type="string", enum=c["allow"]), **props}
    if c["kind"] == "email":
        props["subject"] = dict(type="string", maxLength=150)
    back = ("If the owner has allowed it, their reply arrives in your chat as a new message. Your name is put above the text."
            if c["kind"] == "telegram" else "Answers do not come back to you.")
    where = "one of these people" if c["kind"] in PEOPLE else "the owner's chosen place"
    return dict(type="function", function=dict(
        name="send_message",
        description=f"Send a {title} message to {where}, outside Resonance. It cannot be taken back. {back}",
        parameters=dict(type="object", properties=props, required=list(props)),
    ))


def problem(c, args):
    """Why this message cannot be sent, told to the agent before anyone is asked to approve it."""
    most = CHANNELS[c["kind"]][2]
    if not isinstance(args, dict) or not isinstance(args.get("text"), str) or not args["text"].strip():
        return "Not sent. Give the message as text."
    if len(args["text"]) > most:
        return f"Not sent. The message is {len(args['text'])} characters and this channel takes {most}. Shorten it."
    if c["kind"] in PEOPLE and args.get("to") not in c["allow"]:
        return "Not sent. You can only write to: " + ", ".join(c["allow"])
    if c["kind"] == "email" and (not isinstance(args.get("subject"), str) or not args["subject"].strip()):
        return "Not sent. Add a subject."
    recent = _sent[c.get("ref") or c["url"]]
    while recent and recent[0] < time.monotonic() - 3600:
        recent.popleft()
    if len(recent) >= HOURLY:
        return f"Not sent. This channel already carried {HOURLY} messages from you in the last hour. Try again later."
    return ""


async def send(client, c, args):
    fault = problem(c, args)
    if fault:
        return fault
    _sent[c.get("ref") or c["url"]].append(time.monotonic())
    kind, text = c["kind"], args["text"].strip()
    if kind == "email":
        await asyncio.to_thread(mail, c, address(args["to"]), " ".join(args["subject"].split())[:150], text)
        return "Sent"
    if kind == "telegram":
        r = await client.post(f"{c['url']}/bot{c['token']}/sendMessage", json=dict(chat_id=address(args["to"]), text=f"{author()}:\n{text}" if author() else text))
        if r.is_success and author():
            await wrote(client, c, address(args["to"]), r)
    elif kind == "discord":
        # Nobody gets pinged by a name an agent happens to write.
        r = await client.post(c["token"], json=dict(content=text, allowed_mentions=dict(parse=[])))
    elif kind == "slack":
        for a, b in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;")):
            text = text.replace(a, b)
        r = await client.post(c["token"], json=dict(text=text))
    else:
        headers = {"Authorization": "Bearer " + c["token"]} if c.get("token") else {}
        r = await client.post(c["url"], content=text.encode(), headers=headers)
    r.raise_for_status()
    return "Sent"


async def wrote(client, c, chat, answer):
    """Tell the console which message this was, so that a reply to it finds this agent. See replies.py."""
    with contextlib.suppress(Exception):
        await client.post(f"http://console:8000/cloud/{os.environ['SLOT']}/{c['ref']}", headers={"x-key": os.environ["KEY"], "x-genesis": "1"},
                          json=dict(wrote=dict(chat=chat, message=answer.json()["result"]["message_id"])))


def mail(c, to, subject, text):
    url = urlsplit(c["url"])
    me = unquote(url.username)
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"], m["Message-ID"] = me, to, subject, formatdate(), make_msgid(domain=me.split("@")[1])
    m.set_content(text)
    # The password is only ever sent over a checked, encrypted line.
    safe = ssl.create_default_context()
    if url.port == 465:
        server = smtplib.SMTP_SSL(url.hostname, url.port, timeout=18, context=safe, local_hostname="localhost")
    else:
        server = smtplib.SMTP(url.hostname, url.port, timeout=18, local_hostname="localhost")
    with server:
        if url.port != 465:
            server.starttls(context=safe)
        server.login(me, c["token"])
        server.send_message(m)


async def people(client, c):
    """Everyone who has written to the owner's Telegram bot lately. A bot cannot write to anyone else."""
    r = await client.get(f"{c['url']}/bot{c['token']}/getUpdates")
    r.raise_for_status()
    return faces(r.json()["result"])


def faces(updates):
    found = {}
    for update in updates:
        for part in update.values():
            chat = part.get("chat") if isinstance(part, dict) else None
            if chat:
                name = chat.get("title") or " ".join(filter(None, (chat.get("first_name"), chat.get("last_name")))) or "Chat"
                name = " ".join(re.sub(r"[<>]", "", "".join(x if x.isprintable() else " " for x in name)).split())[:60] or "Chat"
                group = "Groups and channels" if chat.get("type") != "private" else "People"
                found[chat["id"]] = dict(id=f"{name} <{chat['id']}>", name=name, short=name, now="", group=group, detail=False, suggest=False)
    return list(found.values())
