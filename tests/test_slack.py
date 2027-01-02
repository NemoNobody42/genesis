"""A Slack workspace as an account connection."""

import json
import unittest
from unittest import mock
from urllib.parse import parse_qs

import httpx

import cloud
import handbook
import slack
from test_cloud import CSRF, KEYS, ServerCase

TOKEN = "xoxp-" + "1a" * 20


class Workspace(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.login()
        self.asked, self.scopes, self.fail = [], ",".join(slack.SCOPES), None
        make = httpx.AsyncClient

        def client(*a, **k):
            return make(*a, **{**k, "transport": httpx.MockTransport(self.outside), "verify": False})

        fake = mock.patch.object(cloud.httpx, "AsyncClient", client)
        fake.start()
        self.addCleanup(fake.stop)

    def outside(self, request):
        if request.url.host != "slack.com":
            return httpx.Response(200, json=[])
        method, args = request.url.path.rsplit("/", 1)[1], {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.asked.append((method, args, request.headers.get("authorization")))
        if self.fail:
            return httpx.Response(200, json=dict(ok=False, error=self.fail))
        got = {
            "auth.test": dict(user="sam", team="Club"),
            "conversations.list": dict(channels=[dict(id="C12345678", name="general", is_member=True), dict(id="C22345678", name="random")]),
            "conversations.history": dict(messages=[dict(ts="1767300000.000200", user="U1", text="second"), dict(ts="1767290000.000100", user="U1", text="hi <@U1> see <https://x.test|this> &amp; that", reply_count=2)]),
            "users.info": dict(user=dict(profile=dict(display_name="Ann"))),
            "search.messages": dict(messages=dict(matches=[dict(ts="1767290000.0001", channel=dict(id="C12345678", name="general"), username="ann", text="found"), dict(ts="1767290000.0001", channel=dict(id="D12345678", name="x"), text="private words"),
                                                           dict(ts="1767290000.0001", channel=dict(id="G12345678", name="mpdm", is_mpim=True), text="private group")])),
        }.get(method, {})
        return httpx.Response(200, json=dict(ok=True, **got), headers={"x-oauth-scopes": self.scopes})

    async def post(self, path, body, status=200, headers=CSRF):
        r = await self.http.post(path, json=body, headers=headers)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    async def connect(self, tools, policy="allow"):
        items = await self.post("/api/connections", dict(action="save", kind="workspace", name="Club", url="", allow=tools, app="", extra=TOKEN))
        key = items[-1]["id"]
        self.assertNotIn(TOKEN, json.dumps(items))
        await self.post("/api/connections", dict(action="assign", id=key, slot="0", policy=policy, scope=tools))
        return key

    async def use(self, key, tool, args, status=200):
        return await self.post(f"/cloud/0/{key}", dict(tool=tool, args=args), status, {**CSRF, "x-key": KEYS["0"]})

    async def test_sign_in_and_reading(self):
        key = await self.connect(["slack_channels", "slack_read", "slack_search"])
        await self.use(key, "slack_channels", {}, 400)  # not checked yet
        got = await self.post("/api/cloud", dict(action="start", id=key))
        about = got["accounts"][key]
        self.assertEqual((about["signed"], about["account"], about["missing"]), (True, "sam at Club", []))
        self.assertNotIn(TOKEN, json.dumps(got))
        self.assertIn("C12345678 | #general", (await self.use(key, "slack_channels", {}))["text"])
        read = (await self.use(key, "slack_read", dict(channel="C12345678")))["text"]
        self.assertIn("Ann: hi @Ann see this (https://x.test) & that [2 replies, thread 1767290000.000100]", read)
        self.assertLess(read.index("hi @Ann"), read.index("second"))
        found = (await self.use(key, "slack_search", dict(query="found")))["text"]
        self.assertIn("#general", found)
        self.assertNotIn("private", found)
        self.assertTrue(all(a[2] == "Bearer " + TOKEN for a in self.asked))

    async def test_limits(self):
        key = await self.connect(["slack_read", "slack_send"])
        await self.post("/api/cloud", dict(action="start", id=key))
        await self.use(key, "slack_search", dict(query="x"), 403)
        await self.use(key, "slack_read", dict(channel="D12345678"), 400)
        await self.use(key, "slack_send", dict(channel="C12345678", text="Hello <!channel> all"))
        self.assertEqual(self.asked[-1][1], dict(channel="C12345678", text="Hello channel all"))
        self.fail = "not_in_channel"
        self.assertIn("Join it", (await self.use(key, "slack_read", dict(channel="C12345678"), 400))["detail"])

    async def test_a_token_that_does_less_or_nothing(self):
        self.scopes = "channels:read"
        key = await self.connect(["slack_channels", "slack_send"])
        got = await self.post("/api/cloud", dict(action="start", id=key))
        self.assertEqual(got["accounts"][key]["missing"], ["Write in channels"])
        self.fail = "invalid_auth"
        got = (await self.post("/api/cloud", dict(action="start", id=key)))["accounts"][key]
        self.assertFalse(got["signed"])
        self.assertIn("does not accept", got["problem"])

    async def test_settings(self):
        for change in (dict(extra="xapp-1"), dict(extra=""), dict(allow=["mail_send"])):
            await self.post("/api/connections", {**dict(action="save", kind="workspace", name="x", allow=["slack_read"], app="", extra=TOKEN), **change}, 400)
        menu = await self.post("/api/connections", dict(action="discover", kind="workspace"))
        self.assertEqual({m["id"] for m in menu}, {t for t in cloud.TOOLS if t.startswith("slack_")})

    def test_the_form_on_the_page_asks_for_what_the_tools_need(self):
        self.assertIn(slack.FORM, open("static/cloud.js", encoding="utf8").read())
        self.assertLessEqual({t[8] for t in cloud.TOOLS.values() if len(t) > 8}, set(slack.SCOPES))


class Links(unittest.TestCase):
    def test_every_page_an_agent_may_link_to_opens(self):
        page = open("static/ui.js", encoding="utf8").read()
        links = page.split("const inApp = /^(", 1)[1].split("|agent", 1)[0].split("|")
        self.assertEqual(set(links), set(handbook.PAGES))
        for at in handbook.PAGES:
            self.assertIn(f"[{handbook.PAGES[at][0]}](#{at})", handbook.MAP)


if __name__ == "__main__":
    unittest.main()
