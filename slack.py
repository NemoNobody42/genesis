"""A Slack workspace, read and written as the owner.

The owner makes their own Slack app from a prepared form and pastes its token.
Only the console keeps it. Direct messages are left out: nobody who wrote one
expects an agent to read it, and the owner can still find them in Slack.
"""

import json
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

API = "https://slack.com/api/"
SCOPES = ["channels:history", "channels:read", "chat:write", "groups:history", "groups:read", "search:read", "users:read"]
MANIFEST = dict(display_information=dict(name="Resonance", description="Lets my own agents look things up in Slack"),
                oauth_config=dict(scopes=dict(user=SCOPES)), settings=dict(org_deploy_enabled=False, socket_mode_enabled=False, token_rotation_enabled=False))
FORM = "https://api.slack.com/apps?new_app=1&manifest_json=" + quote(json.dumps(MANIFEST, separators=(",", ":")))
TOKEN = r"xox[pb]-[\w-]{20,300}"


class Wrong(RuntimeError):
    """What Slack refused, in words."""


SAID = {
    "invalid_auth": "Slack does not accept this token. Copy it again from your Slack app, under OAuth and Permissions.",
    "not_authed": "Slack does not accept this token. Copy it again from your Slack app, under OAuth and Permissions.",
    "token_revoked": "This token no longer works. Install your Slack app again and paste the new token.",
    "account_inactive": "This token no longer works. Install your Slack app again and paste the new token.",
    "missing_scope": "The Slack app lacks a permission for this. Add it in the app, install it again and paste the new token.",
    "not_in_channel": "You are not in this channel in Slack. Join it there first.",
    "channel_not_found": "There is no such channel. Ids come from slack_channels.",
    "is_archived": "This channel is archived.",
    "ratelimited": "Slack is busy. Try again in a minute.",
    "restricted_action": "Your workspace does not allow posting here.",
}


async def call(c, method, **args):
    r = await c.post(API + method, data={k: v for k, v in args.items() if v not in (None, "")})
    if r.status_code == 429:
        raise Wrong(SAID["ratelimited"])
    r.raise_for_status()
    got = r.json()
    if not got.get("ok"):
        why = str(got.get("error", ""))
        raise Wrong(SAID.get(why) or "Slack refused this" + (f" ({why})" if re.fullmatch(r"[a-z_]{1,40}", why) else "") + ".")
    return got, r


async def who(c):
    """Whose token this is, and what it may do."""
    got, r = await call(c, "auth.test")
    return f"{str(got.get('user', ''))[:60]} at {str(got.get('team', ''))[:80]}", [s.strip() for s in r.headers.get("x-oauth-scopes", "").split(",") if s.strip()]


def channel(value):
    if not isinstance(value, str) or not re.fullmatch(r"[CG][A-Z0-9]{5,20}", value):
        raise Wrong("Give the id of a channel, from slack_channels. Direct messages are not available.")
    return value


def plain(text, names):
    """Slack's own marks, as people read them."""
    text = re.sub(r"<@([A-Z0-9]+)(?:\|[^>]*)?>", lambda m: "@" + names.get(m[1], m[1]), str(text or ""))
    text = re.sub(r"<#[A-Z0-9]+\|([^>]*)>", r"#\1", text)
    text = re.sub(r"<(https?://[^|>]+)\|([^>]*)>", r"\2 (\1)", text)
    text = re.sub(r"<(https?://[^>]+)>", r"\1", text)
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def when(ts, zone):
    return datetime.fromtimestamp(float(ts), timezone.utc).astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M")


class Slack:
    people = {}  # names by workspace member, for a while

    @staticmethod
    async def names(c, ids):
        known, now = Slack.people, time.time()
        for i in list(dict.fromkeys(i for i in ids if i and known.get(i, ("", 0))[1] < now))[:20]:
            try:
                u = (await call(c, "users.info", user=i))[0]["user"]
                known[i] = (str((u.get("profile") or {}).get("display_name") or u.get("real_name") or u.get("name") or i)[:60], now + 86400)
            except (Wrong, KeyError, TypeError):
                known[i] = (i, now + 600)
        while len(known) > 2000:
            known.pop(next(iter(known)))
        return {i: known[i][0] for i in ids if i in known}

    @staticmethod
    async def slack_channels(c, a):
        words, rows, cursor = str(a.get("query") or "").lower().lstrip("#"), [], None
        for _ in range(5):
            got, _r = await call(c, "conversations.list", types="public_channel,private_channel", exclude_archived="true", limit=200, cursor=cursor)
            rows += [f"id {x['id']} | #{x['name']}" + ("" if x.get("is_member") else " | you are not in it") + (f" | {x['topic']['value'][:120]}" if (x.get("topic") or {}).get("value") else "")
                     for x in got.get("channels", []) if words in x["name"].lower()]
            cursor = (got.get("response_metadata") or {}).get("next_cursor")
            if not cursor or len(rows) > 100:
                break
        return "\n".join(rows[:100]) or "No channels found."

    @staticmethod
    async def slack_read(c, a):
        where, many = channel(a["channel"]), min(max(int(a.get("limit") or 30), 1), 100)
        if a.get("thread"):
            got, _ = await call(c, "conversations.replies", channel=where, ts=stamp(a["thread"]), limit=many)
            rows = got.get("messages", [])
        else:
            got, _ = await call(c, "conversations.history", channel=where, limit=many)
            rows = got.get("messages", [])[::-1]
        mentioned = [i for m in rows for i in re.findall(r"<@([A-Z0-9]+)", str(m.get("text") or ""))]
        names = await Slack.names(c, [m.get("user") for m in rows if m.get("user")] + mentioned)
        out = [f"{when(m['ts'], a['_zone'])} {names.get(m.get('user')) or str(m.get('username') or 'An app')[:60]}: {plain(m.get('text'), names)[:1500]}"
               + (f" [{m['reply_count']} replies, thread {m['ts']}]" if m.get("reply_count") and not a.get("thread") else "") for m in rows]
        return "\n".join(out)[-12000:] or "No messages here."

    @staticmethod
    async def slack_search(c, a):
        got, _ = await call(c, "search.messages", query=str(a["query"])[:300], count=min(max(int(a.get("limit") or 20), 1), 50), sort="timestamp")
        found = [m for m in (got.get("messages") or {}).get("matches", []) if re.fullmatch(r"[CG][A-Z0-9]+", str((m.get("channel") or {}).get("id"))) and not any(m["channel"].get(k) for k in ("is_im", "is_mpim"))]
        out = [f"{when(m['ts'], a['_zone'])} #{m['channel'].get('name', '')} (id {m['channel']['id']}) {str(m.get('username') or '')[:60]}: {plain(m.get('text'), {})[:800]}" for m in found]
        return "\n".join(out)[:12000] or "No messages found in channels. Direct messages are never searched."

    @staticmethod
    async def slack_send(c, a):
        said = str(a["text"]).strip()
        if len(said) > 4000:
            raise Wrong("At most 4000 characters in one message.")
        # Written by an agent, so it cannot call everybody in a channel together.
        said = re.sub(r"<!(channel|here|everyone|subteam)[^>]*>", r"\1", said)
        await call(c, "chat.postMessage", channel=channel(a["channel"]), text=said, thread_ts=stamp(a["thread"]) if a.get("thread") else None)
        return "Sent."


def stamp(value):
    if not re.fullmatch(r"\d{9,11}\.\d{1,6}", str(value)):
        raise Wrong("A thread is named by its number, from slack_read.")
    return str(value)
