"""Google, Microsoft and Slack accounts for agents: mail, calendar, files, tasks and channels.

The owner registers their own app with Google or Microsoft and signs in there.
Only the console keeps the resulting tokens. A worker sends the name of a tool
and its arguments, and the console checks the grant again before it acts.
"""

import asyncio
import base64
import hashlib
import html
import json
import mimetypes
import os
import re
import secrets
import time
from datetime import datetime
from email.message import EmailMessage
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse

import attachments
import slack
from internet import _plain

TLS = httpx.create_ssl_context()
KINDS = {"google": ("Google", "https://www.googleapis.com/"), "microsoft": ("Microsoft 365 or Outlook", "https://graph.microsoft.com/"),
         "workspace": ("Slack workspace", slack.API)}
GOOGLE = "https://www.googleapis.com/auth/"
GMAIL, CALENDAR = "https://gmail.googleapis.com/gmail/v1/users/me", "https://www.googleapis.com/calendar/v3/calendars/primary/events"
DRIVE, TASKS = "https://www.googleapis.com/drive/v3/files", "https://tasks.googleapis.com/tasks/v1/lists/@default/tasks"
GRAPH = "https://graph.microsoft.com/v1.0/me"
MOST = 12000  # characters of one mail or file
FILE = 10_000_000


def text(about, **more):
    return dict(type="string", description=about, **more)


WHEN = "Local date and time, such as 2026-05-04T14:30"
LETTER = dict(to=dict(type="array", items=dict(type="string"), description="Email addresses"), subject=text("Subject"), body=text("Plain text"),
              reply_to=text("Id of the mail this answers, from mail_search. Leave out for a new conversation"))
# name: (label, group, only reads, description, arguments, which are needed, Google scope, Microsoft scope)
TOOLS = {
    "mail_search": ("Search mail", "Mail", True, "Find mail in the owner's mailbox, newest first", dict(query=text("Words to look for, or from:name, subject:word. Empty for the newest"), limit=dict(type="integer", minimum=1, maximum=20)), [], "gmail.readonly", "Mail.Read"),
    "mail_read": ("Read a mail", "Mail", True, "Read one mail in full", dict(id=text("From mail_search")), ["id"], "gmail.readonly", "Mail.Read"),
    "mail_draft": ("Write drafts", "Mail", False, "Put a draft in the owner's mailbox. Nothing is sent", LETTER, ["to", "subject", "body"], "gmail.compose", "Mail.ReadWrite"),
    "mail_send": ("Send mail", "Mail", False, "Send a mail as the owner. It cannot be taken back", LETTER, ["to", "subject", "body"], "gmail.send", "Mail.Send"),
    "calendar_events": ("See the calendar", "Calendar", True, "List the owner's calendar entries between two times", dict(start=text(WHEN), end=text(WHEN)), ["start", "end"], "calendar.events.readonly", "Calendars.Read"),
    "calendar_create": ("Add calendar entries", "Calendar", False, "Add an entry to the owner's own calendar. Nobody is invited", dict(title=text("Title"), start=text(WHEN), end=text(WHEN), place=text("Place"), notes=text("Notes")), ["title", "start", "end"], "calendar.events", "Calendars.ReadWrite"),
    "file_search": ("Search files", "Files", True, "Find files in the owner's online storage by name or content", dict(query=text("Words to look for")), ["query"], "drive.readonly", "Files.Read"),
    "file_read": ("Read a file", "Files", True, "Read the text of one file", dict(id=text("From file_search")), ["id"], "drive.readonly", "Files.Read"),
    "file_save": ("Save new files", "Files", False, "Save a new file in the owner's online storage. Give either text, or document for one you made or were given in this chat. It never replaces a file", dict(name=text("File name with its ending, such as plan.md"), text=text("What it says, for a text file"), document=dict(type="integer", description="Id from find_documents, to save that document as it is")), ["name"], "drive.file", "Files.ReadWrite"),
    "task_list": ("See tasks", "Tasks", True, "List the owner's open tasks", {}, [], "tasks.readonly", "Tasks.Read"),
    "task_add": ("Add tasks", "Tasks", False, "Add a task to the owner's list", dict(title=text("What to do"), due=text("Date, such as 2026-05-04"), notes=text("Notes")), ["title"], "tasks", "Tasks.ReadWrite"),
    # Slack has tools of its own, so these have no Google or Microsoft permission.
    "slack_channels": ("See channels", "Slack", True, "List the workspace's channels with their ids", dict(query=text("Part of the name. Empty for all")), [], "", "", "channels:read"),
    "slack_search": ("Search messages", "Slack", True, "Find messages in the owner's Slack channels, newest first. Not direct messages", dict(query=text("Words to look for. Also from:@name, in:#channel, after:2026-05-04"), limit=dict(type="integer", minimum=1, maximum=50)), ["query"], "", "", "search:read"),
    "slack_read": ("Read channels", "Slack", True, "Read the newest messages in a channel, or one thread in it", dict(channel=text("Id from slack_channels"), thread=text("Number of a thread, from slack_read. Leave out for the channel"), limit=dict(type="integer", minimum=1, maximum=100)), ["channel"], "", "", "channels:history"),
    "slack_send": ("Write in channels", "Slack", False, "Post a message in a channel. It appears under the owner's own name", dict(channel=text("Id from slack_channels"), text=text("The message"), thread=text("Number of a thread to answer in")), ["channel", "text"], "", "", "chat:write"),
}
PLACE = {"google": 6, "microsoft": 7, "workspace": 8}  # where a tool names the permission it needs


def fits(kind, tool):
    """Slack has its own tools, and the other two share theirs."""
    return tool in TOOLS and len(TOOLS[tool]) > PLACE[kind] and bool(TOOLS[tool][PLACE[kind]])


# A wider permission includes the narrower one.
WIDER = {"gmail.readonly": {"gmail.modify"}, "gmail.send": {"gmail.compose"}, "calendar.events.readonly": {"calendar.events"}, "tasks.readonly": {"tasks"},
         "Mail.Read": {"Mail.ReadWrite"}, "Files.Read": {"Files.ReadWrite"}, "Calendars.Read": {"Calendars.ReadWrite"}, "Tasks.Read": {"Tasks.ReadWrite"}}


class Fault(RuntimeError):
    """Something the agent or owner can be told as it is."""


def validate(c):
    if c.get("url") != KINDS[c["kind"]][1] or any(not fits(c["kind"], x) for x in c["allow"]):
        raise ValueError("Invalid account connection")


def reads(name):
    return name in TOOLS and TOOLS[name][2]


def menu(kind):
    return [dict(id=k, name=v[0], group="", now=v[3] + ".", suggest=v[2]) for k, v in TOOLS.items() if fits(kind, k)]


def specs(c):
    return [
        dict(type="function", function=dict(name=k, description=TOOLS[k][3], parameters=dict(type="object", properties=TOOLS[k][4], required=TOOLS[k][5])))
        for k in TOOLS if k in c["allow"]
    ]


# Worker side


zone = lambda: "UTC"  # the worker puts the agent's own time zone here
document = lambda ident: None  # and here how to get a document of this chat, as its bytes


async def ask(c, name, args):
    """Hand the call to the console, which holds the sign-in."""
    if name not in c["allow"]:
        raise PermissionError
    if name == "file_save" and args.get("document") is not None:
        raw = document(args["document"])
        if raw is None:
            raise Fault("There is no such document. Use find_documents for the ids.")
        args = {**{k: v for k, v in args.items() if k not in ("document", "text")}, "data": base64.b64encode(raw).decode()}
    async with httpx.AsyncClient(timeout=60, trust_env=False, verify=TLS) as client:
        r = await client.post(f"http://console:8000/cloud/{os.environ['SLOT']}/{quote(c['ref'], safe='')}", json=dict(tool=name, args=args, zone=zone()),
                              headers={"x-key": os.environ["KEY"], "x-genesis": "1"})
    if r.status_code != 200:
        detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else None
        raise Fault(detail if isinstance(detail, str) else "The account did not answer.")
    answer = r.json()
    if "data" not in answer:
        return answer["text"]
    # Opening someone else's file is the risky part, so it happens here, away from the sign-in.
    parts = await attachments.unpack(base64.b64decode(answer["data"]), answer["ext"], MOST, 1)
    said = "\n".join(p["text"] for p in parts or [] if p["type"] == "text")
    return answer["name"] + "\n" + (said[:MOST] or "This file holds no readable text.")


# Console side


def scopes(kind, tools):
    if kind == "google":
        return ["openid", "email"] + sorted({GOOGLE + TOOLS[t][6] for t in tools})
    return ["offline_access", "User.Read"] + sorted({TOOLS[t][7] for t in tools})


def missing(kind, tools, granted):
    have = {s.rsplit("/", 1)[-1] for s in granted}
    need = lambda t: TOOLS[t][PLACE[kind]]
    return [t for t in tools if need(t) not in have and not WIDER.get(need(t), set()) & have]


class Cloud:
    def __init__(self, path, library):
        self.path, self.library = path, library
        self.saved = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
        self.waiting, self.locks, self.polls = {}, {}, {}

    def save(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.saved), encoding="utf8")
        temp.chmod(0o600)
        temp.replace(self.path)

    def client(self):
        return httpx.AsyncClient(timeout=30, trust_env=False, verify=TLS)

    def settle(self, item, body):
        """Keep the owner's app registration beside a saved connection."""
        was = self.saved.get(item["id"], {})
        app, extra = str(body.get("app") or "").strip(), str(body.get("extra") or "").strip()
        if extra == "********":
            extra = was.get("extra", "")
        if (app, extra) != (was.get("app"), was.get("extra")):
            self.saved[item["id"]] = dict(app=app, extra=extra)  # another app needs a new sign-in
            self.save()

    @staticmethod
    def check(kind, body):
        app, extra = str(body.get("app") or "").strip(), str(body.get("extra") or "").strip()
        if kind == "workspace":
            if extra != "********" and not re.fullmatch(slack.TOKEN, extra):
                raise HTTPException(400, "The token starts with xoxp-. Copy it from your Slack app, under OAuth and Permissions.")
            return
        if kind == "google" and not re.fullmatch(r"[\w.-]{10,200}\.apps\.googleusercontent\.com", app):
            raise HTTPException(400, "The client ID ends in .apps.googleusercontent.com. Copy it from your Google project.")
        if kind == "google" and not re.fullmatch(r"[!-~]{0,200}", extra):
            raise HTTPException(400, "Check the client secret")
        if kind == "microsoft" and not re.fullmatch(r"[0-9a-fA-F-]{36}", app):
            raise HTTPException(400, "The application ID looks like 1a2b3c4d-1234-1234-1234-123456789abc")
        if kind == "microsoft" and not re.fullmatch(r"([0-9a-fA-F-]{36}|common|consumers|organizations|[a-z0-9.-]+\.[a-z]+)?", extra):
            raise HTTPException(400, "Check the directory ID, or leave it empty")

    def about(self, item):
        a = self.saved.get(item["id"], {})
        signed = bool(a.get("refresh"))
        wait = self.waiting.get(item["id"])
        if wait and wait["expires"] < time.time():
            wait = self.waiting.pop(item["id"]) and None
        return dict(app=a.get("app", ""), extra="********" if a.get("extra") and item["kind"] != "microsoft" else a.get("extra", ""), signed=signed, account=a.get("account", ""),
                    missing=[TOOLS[t][0] for t in missing(item["kind"], item["allow"], a.get("scope", []))] if signed else [],
                    waiting={k: wait[k] for k in ("link", "code") if k in wait} if wait else None, problem=a.get("problem", ""))

    async def forget(self, key, revoke=True):
        a = self.saved.pop(key, None)
        self.waiting.pop(key, None)
        if poll := self.polls.pop(key, None):
            poll.cancel()
        self.save()
        if revoke and a and a.get("refresh") and a["app"].endswith(".googleusercontent.com"):
            try:
                async with self.client() as c:
                    await c.post("https://oauth2.googleapis.com/revoke", data=dict(token=a["refresh"]))
            except httpx.HTTPError:
                pass  # the token is gone here either way

    # Signing in

    async def start(self, item, host):
        a = self.saved.get(item["id"])
        if not a:
            raise HTTPException(400, "Enter the app's ID on this connection first")
        want = scopes(item["kind"], item["allow"])
        if poll := self.polls.pop(item["id"], None):
            poll.cancel()
        a.pop("problem", None)
        if item["kind"] == "workspace":  # nothing to visit: the token is here, so it is only checked
            try:
                async with httpx.AsyncClient(timeout=30, trust_env=False, verify=TLS, headers={"Authorization": "Bearer " + a["extra"]}) as c:
                    a["account"], a["scope"] = await slack.who(c)
                a["refresh"] = "token"  # marks it as signed in
            except slack.Wrong as why:
                a.pop("refresh", None)
                a["problem"] = str(why)
            except (httpx.HTTPError, ValueError):
                raise HTTPException(400, "Slack could not be reached. Try again.")
            return self.save()
        if item["kind"] == "google":
            here = urlsplit("//" + host)
            # Google sends people back to this computer only. From another device the owner pastes the address.
            back = f"http://{here.netloc}/oauth/callback" if here.hostname in ("127.0.0.1", "localhost") else "http://127.0.0.1:8765/oauth/callback"
            proof, state = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
            link = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(dict(
                client_id=a["app"], redirect_uri=back, response_type="code", scope=" ".join(want), state=state, access_type="offline", prompt="consent",
                code_challenge=base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).rstrip(b"=").decode(), code_challenge_method="S256"))
            self.waiting[item["id"]] = dict(link=link, state=state, proof=proof, back=back, expires=time.time() + 900)
            return
        tenant = a["extra"] or "common"
        try:
            async with self.client() as c:
                r = await c.post(f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/devicecode", data=dict(client_id=a["app"], scope=" ".join(want)))
                got = r.json()
            if r.status_code != 200:
                raise HTTPException(400, self.explain(got))
            link = got["verification_uri"]
            if urlsplit(link).scheme != "https":
                raise ValueError
        except (httpx.HTTPError, ValueError, KeyError):
            raise HTTPException(400, "Microsoft could not be reached. Try again.")
        self.waiting[item["id"]] = dict(link=link, code=str(got["user_code"])[:20], expires=time.time() + min(int(got.get("expires_in", 900)), 1800))
        self.polls[item["id"]] = asyncio.create_task(self.poll(item["id"], tenant, a["app"], got["device_code"], max(int(got.get("interval", 5)), 2)))

    @staticmethod
    def explain(got):
        """Microsoft's and Google's error codes, in words."""
        code = str(got.get("error", ""))
        said = str(got.get("error_description", ""))
        if "AADSTS7000218" in said:
            return "In the app's Authentication page at Microsoft, set Allow public client flows to Yes."
        if "AADSTS700016" in said or code == "unauthorized_client":
            return "Microsoft does not know this app for this kind of account. Check the application ID, and which accounts the app supports."
        if "AADSTS50059" in said or "AADSTS50194" in said:
            return "This app belongs to one directory. Enter its directory (tenant) ID."
        if code == "invalid_client":
            return "The client ID and client secret do not belong together."
        if code == "redirect_uri_mismatch":
            return "Create the client ID as a Desktop app in your Google project."
        if code in ("access_denied", "authorization_declined"):
            return "The sign-in was declined."
        if code == "invalid_grant":
            return "The sign-in was not accepted. Start again."
        return "The sign-in did not work. Start again."

    async def poll(self, key, tenant, app, device, pause):
        while (wait := self.waiting.get(key)) and wait["expires"] > time.time():
            await asyncio.sleep(pause)
            try:
                async with self.client() as c:
                    got = (await c.post(f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
                                        data=dict(grant_type="urn:ietf:params:oauth:grant-type:device_code", client_id=app, device_code=device))).json()
            except (httpx.HTTPError, ValueError):
                continue
            if "access_token" in got:
                return self.keep(key, got)
            if got.get("error") == "slow_down":
                pause += 5
            elif got.get("error") != "authorization_pending":
                self.waiting.pop(key, None)
                self.saved.get(key, {})["problem"] = self.explain(got)
                return
        self.waiting.pop(key, None)

    async def finish(self, state, code, error=""):
        """Google sent the owner back. The state is used once, and ties the answer to the owner's own click."""
        key = next((k for k, w in self.waiting.items() if w.get("state") and state.isascii() and secrets.compare_digest(w["state"], state) and w["expires"] > time.time()), None)
        if not key:
            raise HTTPException(400, "This sign-in is no longer waiting. Start again in Resonance.")
        wait, a = self.waiting.pop(key), self.saved[key]
        if error or not code:
            a["problem"] = self.explain(dict(error=error))
            raise HTTPException(400, a["problem"])
        form = dict(client_id=a["app"], code=code, code_verifier=wait["proof"], grant_type="authorization_code", redirect_uri=wait["back"])
        if a["extra"]:
            form["client_secret"] = a["extra"]
        try:
            async with self.client() as c:
                got = (await c.post("https://oauth2.googleapis.com/token", data=form)).json()
        except (httpx.HTTPError, ValueError):
            got = {}
        if "access_token" not in got:
            a["problem"] = self.explain(got)
            raise HTTPException(400, a["problem"])
        self.keep(key, got)

    def keep(self, key, got):
        a = self.saved.get(key)
        if a is None:
            return
        self.waiting.pop(key, None)
        a.update(access=got["access_token"], expires=time.time() + int(got.get("expires_in", 3600)) - 60)
        if got.get("refresh_token"):
            a["refresh"] = got["refresh_token"]
        if got.get("scope"):
            a["scope"] = got["scope"].split()
        if got.get("id_token"):  # straight from the token server over TLS, so its signature adds nothing
            try:
                body = got["id_token"].split(".")[1]
                a["account"] = str(json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))).get("email") or "")[:200]
            except (ValueError, IndexError):
                pass
        a.pop("problem", None)
        self.save()

    async def token(self, item):
        a = self.saved.get(item["id"], {})
        if not a.get("refresh"):
            raise Fault("The owner has not signed in to this account yet. They can do that under Settings, Connections.")
        if item["kind"] == "workspace":
            return a["extra"]
        async with self.locks.setdefault(item["id"], asyncio.Lock()):
            if a.get("expires", 0) > time.time():
                return a["access"]
            google = item["kind"] == "google"
            form = dict(client_id=a["app"], grant_type="refresh_token", refresh_token=a["refresh"])
            if google and a["extra"]:
                form["client_secret"] = a["extra"]
            where = "https://oauth2.googleapis.com/token" if google else f"https://login.microsoftonline.com/{a['extra'] or 'common'}/oauth2/v2.0/token"
            async with self.client() as c:
                got = (await c.post(where, data=form)).json()
            if "access_token" not in got:
                if got.get("error") in ("invalid_grant", "interaction_required", "invalid_client"):
                    a.pop("refresh", None)
                    a["problem"] = "The sign-in ended. Sign in again." + (" Publish your Google project's consent screen, or this happens every 7 days." if google else "")
                    self.save()
                raise Fault("The sign-in to this account ended. Ask the owner to sign in again under Settings, Connections.")
            self.keep(item["id"], got)
            return a["access"]

    # Using it

    async def use(self, slot, key, tool, args, local="UTC"):
        item = self.library.find(key)
        allowed = item.get("scopes", {}).get(slot, item["allow"])
        if item["kind"] not in KINDS or slot not in item["agents"] or tool not in allowed or tool not in item["allow"]:
            raise HTTPException(403, "The owner has not allowed this")
        if not isinstance(args, dict) or any(not args.get(k) for k in TOOLS[tool][5]):
            raise HTTPException(400, "Missing: " + ", ".join(TOOLS[tool][5]))
        try:
            args = {**args, "_zone": ZoneInfo(str(local)).key}
        except (ZoneInfoNotFoundError, ValueError, OSError):
            args = {**args, "_zone": "UTC"}
        try:
            access = await self.token(item)
            if missing(item["kind"], [tool], self.saved[key].get("scope", [])):
                raise Fault("The owner's sign-in does not cover this. Ask them to sign in again under Settings, Connections.")
            async with httpx.AsyncClient(timeout=40, trust_env=False, verify=TLS, headers={"Authorization": "Bearer " + access}) as c:
                out = await getattr(dict(google=Google, microsoft=Microsoft, workspace=slack.Slack)[item["kind"]], tool)(c, args)
            return out if isinstance(out, dict) else dict(text=out)
        except (Fault, slack.Wrong) as fault:
            raise HTTPException(400, str(fault))
        except httpx.HTTPStatusError as error:
            raise HTTPException(400, refusal(error.response))
        except httpx.HTTPError:
            raise HTTPException(400, "The account could not be reached. Try again later.")
        except (KeyError, TypeError, ValueError, AttributeError):
            raise HTTPException(400, "Check the arguments. Dates look like 2026-05-04T14:30, and ids come from a search.")


def refusal(r):
    if r.status_code == 403 and ("SERVICE_DISABLED" in r.text or "accessNotConfigured" in r.text):
        return "The owner must turn on this service's API in their Google project, under APIs and services."
    return {400: "The account did not understand the request.", 401: "The account refused the sign-in.", 403: "The account does not allow this.", 404: "There is nothing with this id.",
            429: "The account is busy. Try later."}.get(r.status_code, f"The account answered with error {r.status_code}.")


# Shared pieces


async def got(request):
    r = await request
    r.raise_for_status()
    return r.json() if r.content else {}


def ident(value):
    if not isinstance(value, str) or not re.fullmatch(r"[\w=!.-]{1,400}", value) or not value.strip("."):
        raise ValueError
    return quote(value, safe="")


def moment(value, end=False):
    """A local time as the agent wrote it. The calendar itself knows the owner's time zone."""
    value = str(value).strip()
    day = re.fullmatch(r"\d{4}-\d\d-\d\d", value)
    when = datetime.fromisoformat(value + ("T23:59" if end else "T00:00") if day else value)
    return when


def letter(args):
    to = args["to"] if isinstance(args["to"], list) else [args["to"]]
    to = [str(x).strip() for x in to]
    if not 1 <= len(to) <= 20 or any(not re.fullmatch(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+", x) for x in to):
        raise Fault("Give complete email addresses, at most 20.")
    subject = " ".join(str(args["subject"]).split())[:300]
    return to, subject, str(args["body"])[:50000]


def lines(rows, none):
    return "\n".join(rows) if rows else none


def clip(value, most=MOST):
    value = re.sub(r"\n{3,}", "\n\n", value.replace("\r", "")).strip()
    return value[:most] + ("\n[Shortened]" if len(value) > most else "")


def parcel(args):
    """A new file's name and bytes."""
    name = re.sub(r'[\x00-\x1f<>:"|?*/\\]', "", str(args["name"])).strip(" .")[:150]
    data = base64.b64decode(args["data"], validate=True) if isinstance(args.get("data"), str) else str(args.get("text") or "").encode()
    if not name or not data:
        raise Fault("Give a file name, and either text or the id of a document.")
    if len(data) > FILE:
        raise Fault("This file is larger than 10 MB, so it cannot be saved there.")
    return name, data, mimetypes.guess_type(name)[0] or ("text/plain" if "data" not in args else "application/octet-stream")


async def raw(client, url, name, headers=None):
    """A file's bytes, for the worker to open. Follows the one hop storage services use, without the sign-in."""
    async with client.stream("GET", url, follow_redirects=True, headers=headers) as r:
        r.raise_for_status()
        data = bytearray()
        async for chunk in r.aiter_bytes():
            data.extend(chunk)
            if len(data) > FILE:
                raise Fault("This file is larger than 10 MB, so it cannot be read here.")
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in attachments.FORMATS:
        raise Fault("This kind of file cannot be read here.")
    return dict(name=name[:200], ext=ext, data=base64.b64encode(bytes(data)).decode())


class Google:
    @staticmethod
    async def mail_search(c, a):
        found = await got(c.get(GMAIL + "/messages", params=dict(q=str(a.get("query") or "")[:400], maxResults=min(max(int(a.get("limit") or 10), 1), 20))))
        heads = await asyncio.gather(*(got(c.get(f"{GMAIL}/messages/{ident(m['id'])}", params=[("format", "metadata")] + [("metadataHeaders", h) for h in ("From", "Subject", "Date")])) for m in found.get("messages", [])))
        rows = []
        for m in heads:
            h = Google.headers(m)
            rows.append(f"id {m['id']} | {h.get('date', '')} | from {h.get('from', '')} | {h.get('subject', '(no subject)')} | {html.unescape(m.get('snippet', ''))[:160]}")
        return lines(rows, "No mail found.")

    @staticmethod
    def headers(m):
        return {h["name"].lower(): " ".join(h["value"].split())[:300] for h in m.get("payload", {}).get("headers", [])}

    @staticmethod
    def body(part):
        """The plain text of a mail, or its web version without the markup, and the names of files."""
        plain, web, files = [], [], []

        def walk(p, depth=0):
            data = p.get("body", {}).get("data")
            if p.get("filename"):
                files.append(p["filename"][:120])
            elif data:
                said = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf8", "replace")
                (plain if p.get("mimeType") == "text/plain" else web if p.get("mimeType") == "text/html" else []).append(said)
            for q in p.get("parts", []) if depth < 12 else []:
                walk(q, depth + 1)

        walk(part)
        return "\n".join(plain) if plain else _plain("\n".join(web)), files

    @staticmethod
    async def mail_read(c, a):
        m = await got(c.get(f"{GMAIL}/messages/{ident(a['id'])}", params=dict(format="full")))
        h, (said, files) = Google.headers(m), Google.body(m["payload"])
        return "\n".join(f"{k.title()}: {h[k]}" for k in ("from", "to", "cc", "date", "subject") if k in h) + (f"\nFiles: {', '.join(files)}" if files else "") + "\n\n" + clip(said)

    @staticmethod
    async def compose(c, a):
        to, subject, body = letter(a)
        mail, thread = EmailMessage(), None
        mail["To"], mail["Subject"] = ", ".join(to), subject
        if a.get("reply_to"):
            old = await got(c.get(f"{GMAIL}/messages/{ident(a['reply_to'])}", params=[("format", "metadata"), ("metadataHeaders", "Message-ID"), ("metadataHeaders", "References")]))
            h, thread = Google.headers(old), old["threadId"]
            if re.fullmatch(r"<[!-~]+>", h.get("message-id", "")):
                mail["In-Reply-To"] = h["message-id"]
                mail["References"] = (h.get("references", "") + " " + h["message-id"]).strip()[-900:]
        mail.set_content(body)
        out = dict(raw=base64.urlsafe_b64encode(mail.as_bytes()).decode())
        return {**out, "threadId": thread} if thread else out

    @staticmethod
    async def mail_draft(c, a):
        await got(c.post(GMAIL + "/drafts", json=dict(message=await Google.compose(c, a))))
        return "The draft is in the mailbox. Nothing was sent."

    @staticmethod
    async def mail_send(c, a):
        await got(c.post(GMAIL + "/messages/send", json=await Google.compose(c, a)))
        return "Sent."

    @staticmethod
    async def zone(c):
        return (await got(c.get(CALENDAR, params=dict(maxResults=1)))).get("timeZone", "UTC")

    @staticmethod
    async def calendar_events(c, a):
        zone = await Google.zone(c)
        place = lambda t: (t if t.tzinfo else t.replace(tzinfo=ZoneInfo(zone))).isoformat()
        found = await got(c.get(CALENDAR, params=dict(timeMin=place(moment(a["start"])), timeMax=place(moment(a["end"], True)), singleEvents="true", orderBy="startTime", maxResults=50)))
        at = lambda e: e.get("dateTime", e.get("date", ""))[:16]
        return lines([f"{at(e['start'])} to {at(e['end'])} | {e.get('summary', '(no title)')}" + (f" | {e['location'][:120]}" if e.get("location") else "") for e in found.get("items", [])], "Nothing in this period.") + f"\n(Time zone {zone})"

    @staticmethod
    async def calendar_create(c, a):
        zone = await Google.zone(c)
        at = lambda v: dict(dateTime=moment(v).isoformat(), timeZone=zone)
        await got(c.post(CALENDAR, params=dict(sendUpdates="none"), json=dict(summary=str(a["title"])[:300], start=at(a["start"]), end=at(a["end"]), location=str(a.get("place") or "")[:300], description=str(a.get("notes") or "")[:4000])))
        return f"Added, in time zone {zone}."

    @staticmethod
    async def file_search(c, a):
        words = str(a["query"])[:200].replace("\\", "\\\\").replace("'", "\\'")
        found = await got(c.get(DRIVE, params=dict(q=f"(name contains '{words}' or fullText contains '{words}') and trashed = false", pageSize=20, fields="files(id,name,mimeType,modifiedTime)")))
        return lines([f"id {f['id']} | {f['name'][:160]} | changed {f.get('modifiedTime', '')[:10]}" for f in found.get("files", []) if not f["mimeType"].endswith(".folder")], "No files found.")

    @staticmethod
    async def file_read(c, a):
        where = f"{DRIVE}/{ident(a['id'])}"
        f = await got(c.get(where, params=dict(fields="name,mimeType,size")))
        kind = f["mimeType"].removeprefix("application/vnd.google-apps.")
        if kind != f["mimeType"]:
            as_ = {"document": "text/plain", "spreadsheet": "text/csv", "presentation": "text/plain"}.get(kind)
            if not as_:
                raise Fault("This kind of file cannot be read here.")
            r = await c.get(where + "/export", params=dict(mimeType=as_))
            r.raise_for_status()
            return f["name"][:200] + "\n" + clip(r.content.decode("utf-8-sig", "replace"))
        if int(f.get("size") or 0) > FILE:
            raise Fault("This file is larger than 10 MB, so it cannot be read here.")
        return await raw(c, where + "?alt=media", f["name"])

    @staticmethod
    async def file_save(c, a):
        name, data, kind = parcel(a)
        made = await got(c.post("https://www.googleapis.com/upload/drive/v3/files", params=dict(uploadType="multipart", fields="name,webViewLink"),
            files=[("metadata", (None, json.dumps(dict(name=name)), "application/json; charset=UTF-8")), ("file", (name, data, kind))]))
        return f"Saved {name} in Google Drive. {str(made.get('webViewLink') or '')[:300]}".strip()

    @staticmethod
    async def task_list(c, a):
        found = await got(c.get(TASKS, params=dict(showCompleted="false", maxResults=100)))
        return lines([f"{t['title'][:200]}" + (f" | due {t['due'][:10]}" if t.get("due") else "") + (f" | {t['notes'][:160]}" if t.get("notes") else "") for t in found.get("items", []) if t.get("title")], "No open tasks.")

    @staticmethod
    async def task_add(c, a):
        body = dict(title=str(a["title"])[:500], notes=str(a.get("notes") or "")[:4000])
        if a.get("due"):
            body["due"] = moment(a["due"]).strftime("%Y-%m-%dT00:00:00.000Z")
        await got(c.post(TASKS, json=body))
        return "Added."


class Microsoft:
    @staticmethod
    def who(p):
        p = (p or {}).get("emailAddress", {})
        return f"{p.get('name', '')} <{p.get('address', '')}>".strip()

    @staticmethod
    async def mail_search(c, a):
        params = {"$top": min(max(int(a.get("limit") or 10), 1), 20), "$select": "id,subject,from,receivedDateTime,bodyPreview"}
        words = str(a.get("query") or "").strip()[:400]
        if words:
            params["$search"] = '"' + words.replace("\\", "\\\\").replace('"', '\\"') + '"'
        else:
            params["$orderby"] = "receivedDateTime desc"
        found = await got(c.get(GRAPH + "/messages", params=params))
        return lines([f"id {m['id']} | {m.get('receivedDateTime', '')[:16]} UTC | from {Microsoft.who(m.get('from'))} | {(m.get('subject') or '(no subject)')[:200]} | {' '.join((m.get('bodyPreview') or '').split())[:160]}" for m in found.get("value", [])], "No mail found.")

    @staticmethod
    async def mail_read(c, a):
        m = await got(c.get(f"{GRAPH}/messages/{ident(a['id'])}", params={"$select": "subject,from,toRecipients,ccRecipients,receivedDateTime,body,hasAttachments"}, headers={"Prefer": 'outlook.body-content-type="text"'}))
        body = m.get("body") or {}
        said = _plain(body.get("content", "")) if body.get("contentType") == "html" else body.get("content", "")
        many = lambda key: ", ".join(Microsoft.who(p) for p in (m.get(key) or [])[:20])
        return f"From: {Microsoft.who(m.get('from'))}\nTo: {many('toRecipients')}\n" + (f"Cc: {many('ccRecipients')}\n" if m.get("ccRecipients") else "") + f"Date: {m.get('receivedDateTime', '')} \nSubject: {m.get('subject') or ''}" + ("\nHas files attached" if m.get("hasAttachments") else "") + "\n\n" + clip(said)

    @staticmethod
    def message(a):
        to, subject, body = letter(a)
        return dict(subject=subject, body=dict(contentType="Text", content=body), toRecipients=[dict(emailAddress=dict(address=x)) for x in to])

    @staticmethod
    async def mail_draft(c, a):
        message = Microsoft.message(a)
        if a.get("reply_to"):
            # Keep the owner's quoted history: the new text goes on top of it.
            await got(c.post(f"{GRAPH}/messages/{ident(a['reply_to'])}/createReply", json=dict(message=dict(toRecipients=message["toRecipients"]), comment=message["body"]["content"])))
        else:
            await got(c.post(GRAPH + "/messages", json=message))
        return "The draft is in the mailbox. Nothing was sent."

    @staticmethod
    async def mail_send(c, a):
        message = Microsoft.message(a)
        if a.get("reply_to"):
            await got(c.post(f"{GRAPH}/messages/{ident(a['reply_to'])}/reply", json=dict(message=dict(toRecipients=message["toRecipients"]), comment=message["body"]["content"])))
        else:
            await got(c.post(GRAPH + "/sendMail", json=dict(message=message)))
        return "Sent."

    @staticmethod
    async def calendar_events(c, a):
        found = await got(c.get(GRAPH + "/calendarView", params={"startDateTime": moment(a["start"]).isoformat(), "endDateTime": moment(a["end"], True).isoformat(), "$orderby": "start/dateTime", "$top": 50, "$select": "subject,start,end,location,isAllDay"}, headers={"Prefer": f'outlook.timezone="{a["_zone"]}"'}))
        return lines([f"{e['start']['dateTime'][:16]} to {e['end']['dateTime'][:16]} | {e.get('subject') or '(no title)'}" + (f" | {e['location']['displayName'][:120]}" if (e.get("location") or {}).get("displayName") else "") for e in found.get("value", [])], "Nothing in this period.") + f"\n(Time zone {a["_zone"]})"

    @staticmethod
    async def calendar_create(c, a):
        at = lambda v: dict(dateTime=moment(v).isoformat(), timeZone=a["_zone"])
        await got(c.post(GRAPH + "/events", json=dict(subject=str(a["title"])[:300], start=at(a["start"]), end=at(a["end"]), location=dict(displayName=str(a.get("place") or "")[:300]), body=dict(contentType="Text", content=str(a.get("notes") or "")[:4000]))))
        return f"Added, in time zone {a["_zone"]}."

    @staticmethod
    async def file_search(c, a):
        words = quote(str(a["query"])[:200].replace("'", "''"), safe="")
        found = await got(c.get(f"{GRAPH}/drive/root/search(q='{words}')", params={"$top": 20, "$select": "id,name,file,lastModifiedDateTime"}))
        return lines([f"id {f['id']} | {f['name'][:160]} | changed {f.get('lastModifiedDateTime', '')[:10]}" for f in found.get("value", []) if "file" in f], "No files found.")

    @staticmethod
    async def file_read(c, a):
        where = f"{GRAPH}/drive/items/{ident(a['id'])}"
        f = await got(c.get(where, params={"$select": "name,size"}))
        if int(f.get("size") or 0) > FILE:
            raise Fault("This file is larger than 10 MB, so it cannot be read here.")
        return await raw(c, where + "/content", f["name"])

    @staticmethod
    async def file_save(c, a):
        name, data, kind = parcel(a)
        made = await got(c.put(f"{GRAPH}/drive/root:/{quote(name, safe='')}:/content", params={"@microsoft.graph.conflictBehavior": "rename"}, content=data, headers={"Content-Type": kind}))
        return f"Saved {str(made.get('name') or name)[:160]} in OneDrive. {str(made.get('webUrl') or '')[:400]}".strip()

    @staticmethod
    async def tasks(c):
        for t in (await got(c.get(GRAPH + "/todo/lists"))).get("value", []):
            if t.get("wellknownListName") == "defaultList":
                return f"{GRAPH}/todo/lists/{ident(t['id'])}/tasks"
        raise Fault("This account has no task list yet.")

    @staticmethod
    async def task_list(c, a):
        found = await got(c.get(await Microsoft.tasks(c), params={"$filter": "status ne 'completed'", "$top": 100}))
        return lines([t["title"][:200] + (f" | due {t['dueDateTime']['dateTime'][:10]}" if t.get("dueDateTime") else "") for t in found.get("value", [])], "No open tasks.")

    @staticmethod
    async def task_add(c, a):
        body = dict(title=str(a["title"])[:255], body=dict(contentType="text", content=str(a.get("notes") or "")[:4000]))
        if a.get("due"):
            body["dueDateTime"] = dict(dateTime=moment(a["due"]).strftime("%Y-%m-%dT00:00:00"), timeZone=a["_zone"])
        await got(c.post(await Microsoft.tasks(c), json=body))
        return "Added."


def install(app, path, keys, library):
    import mcp_login

    cloud = Cloud(path, library)
    logins = mcp_login.Logins(path.with_name("mcp-logins.json"), library)
    library.cloud, library.logins = cloud, logins

    async def finish(state, code, error, issuer):
        """Whoever waits for this answer gets it. Only one can, because the state is random."""
        if not logins.waits(state):
            return await cloud.finish(state, code, error)
        try:
            await logins.finish(state, code, error, issuer)
        except Fault as fault:
            raise HTTPException(400, str(fault)) from None

    @app.get("/api/cloud")
    async def read():
        return dict(accounts={i["id"]: desk.about(i) for i in library.items if (desk := library.desk(i))})

    @app.post("/api/cloud")
    async def change(body: dict, req: Request):
        if body.get("action") == "finish":  # the address the owner was sent to, pasted from another device
            asked = parse_qs(urlsplit(str(body.get("address") or "")[:4000]).query)
            await finish(*(asked.get(k, [""])[0] for k in ("state", "code", "error", "iss")))
            return await read()
        item = library.find(body.get("id"))
        desk = library.desk(item)
        if not desk:
            raise HTTPException(400, "This connection has no sign-in")
        if desk is logins:
            if body.get("action") == "start":
                try:
                    await logins.start(item, req.headers.get("host", ""), req.headers.get("x-forwarded-proto") == "https" or req.url.scheme == "https")
                except Fault as fault:
                    raise HTTPException(400, str(fault)) from None
            elif body.get("action") == "forget":
                await logins.forget(item["id"], keep=True)
            else:
                raise HTTPException(400, "Unknown action")
            return await read()
        if body.get("action") == "start":
            await cloud.start(item, req.headers.get("host", ""))
        elif body.get("action") == "forget":
            was = cloud.saved.get(item["id"], {})
            await cloud.forget(item["id"])
            if was:
                cloud.saved[item["id"]] = dict(app=was["app"], extra=was["extra"])
                cloud.save()
        else:
            raise HTTPException(400, "Unknown action")
        return await read()

    @app.get("/oauth/callback")
    async def back(state: str = "", code: str = "", error: str = "", iss: str = ""):
        try:
            await finish(state[:200], code[:4000], error[:100], iss[:500])
            title, more = "You are signed in", "Close this tab and go back to Resonance."
        except HTTPException as fault:
            title, more = "Not signed in", str(fault.detail)
        return HTMLResponse(f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Resonance</title><body style='font:16px/1.6 system-ui;max-width:30em;margin:15vh auto;padding:0 20px;background:#14111d;color:#f0edf8'><h1>{html.escape(title)}</h1><p>{html.escape(more)}</p>")

    @app.post("/cloud/{slot}/{ref}")
    async def use(slot: str, ref: str, req: Request):
        given = req.headers.get("x-key", "")
        if slot not in keys or not given.isascii() or not secrets.compare_digest(given, keys[slot]):
            raise HTTPException(403)
        body = await req.json()
        if isinstance(body.get("wrote"), dict):
            item = library.find(ref)
            if slot not in item["agents"]:
                raise HTTPException(403, "The owner has not allowed this")
            library.replies.wrote(slot, item, body["wrote"].get("chat"), body["wrote"].get("message"))
            return dict(ok=True)
        if body.get("browse"):
            try:
                return await library.browser.use(slot, library.find(ref), str(body["browse"]), body.get("args") or {}, body.get("first") is True)
            except Fault as fault:
                raise HTTPException(400, str(fault)) from None
        if body.get("login") is True:
            item = library.find(ref)
            if not item["login"] or slot not in item["agents"]:
                raise HTTPException(403, "The owner has not allowed this")
            try:
                return await logins.token(item, str(body.get("refused") or ""))
            except Fault as fault:
                raise HTTPException(400, str(fault)) from None
            except httpx.HTTPError:
                raise HTTPException(400, "The sign-in service could not be reached. Try again later.") from None
        if body.get("tool") not in TOOLS:
            raise HTTPException(404, "There is no such tool")
        return await cloud.use(slot, ref, body["tool"], body.get("args"), body.get("zone") or "UTC")

    return cloud
