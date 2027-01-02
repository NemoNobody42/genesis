"""Messages leave Resonance only to people the owner chose, and never with a key in sight."""

import json
import unittest
from unittest import mock

import httpx
from test_boundary import CSRF, RealClient, ServerCase

import channels
import integrations

BOT = "123456789:" + "fakeBotToken-" * 3
HOOK = "https://discord.com/api/webhooks/42/fake-hook"
SLACK = "https://hooks.slack.com/services/T0/B0/fake"


def conn(kind, token="", url="", allow=()):
    return dict(kind=kind, name="", url=channels.CHANNELS[kind][1] or url, token=token, allow=list(allow), method="GET", description="", write=False, ref=kind + url)


ALL = [
    conn("telegram", BOT, allow=["Ann <7>", "Team <-100>"]), conn("discord", HOOK), conn("slack", SLACK),
    conn("ntfy", url="https://ntfy.test/topic"), conn("email", "secret pass", "smtp://me%40x.test@mail.x.test:465", ["ann@y.test", "Bo <bo@y.test>"]),
]


class Sending(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        channels._sent.clear()
        self.seen, self.status = [], 200

        def answer(request):
            self.seen.append(request)
            return httpx.Response(self.status, json={})

        self.enterContext(mock.patch.object(httpx, "AsyncClient", lambda **k: RealClient(transport=httpx.MockTransport(answer), **k)))

    async def test_each_channel(self):
        for c in ALL[:4]:
            args = dict(text="Hi <!channel> @everyone & co", **({"to": "Team <-100>"} if c["allow"] else {}))
            self.assertEqual(await integrations.call(c, "send_message", args), "Sent")
        telegram, discord, slack, ntfy = self.seen
        self.assertEqual((str(telegram.url), json.loads(telegram.content)["chat_id"]), (f"https://api.telegram.org/bot{BOT}/sendMessage", "-100"))
        self.assertEqual((str(discord.url), json.loads(discord.content)["allowed_mentions"]), (HOOK, {"parse": []}))
        self.assertEqual((str(slack.url), json.loads(slack.content)["text"]), (SLACK, "Hi &lt;!channel&gt; @everyone &amp; co"))
        self.assertEqual((str(ntfy.url), ntfy.content.decode()), ("https://ntfy.test/topic", "Hi <!channel> @everyone & co"))

    async def test_email_is_encrypted_and_cannot_be_redirected(self):
        with mock.patch.object(channels.smtplib, "SMTP_SSL") as smtp:
            server = smtp.return_value
            await integrations.call(ALL[4], "send_message", dict(to="Bo <bo@y.test>", subject="Hi\nBcc: x@evil.test", text="Body"))
        server.login.assert_called_once_with("me@x.test", "secret pass")
        sent = server.send_message.call_args[0][0]
        self.assertEqual((sent["To"], sent["From"], sent["Bcc"], sent["Subject"]), ("bo@y.test", "me@x.test", None, "Hi Bcc: x@evil.test"))
        with mock.patch.object(channels.smtplib, "SMTP") as smtp:
            smtp.return_value.starttls.side_effect = channels.smtplib.SMTPNotSupportedError
            with self.assertRaises(RuntimeError):
                await integrations.call({**ALL[4], "url": ALL[4]["url"].replace("465", "587")}, "send_message", dict(to="ann@y.test", subject="a", text="b"))
            smtp.return_value.login.assert_not_called()

    async def test_the_agent_never_sees_a_key(self):
        for c in ALL:
            shown = json.dumps(await integrations.call(c))
            for secret in (BOT, HOOK, SLACK, "secret pass", "ntfy.test", "me@x.test", "me%40"):
                self.assertNotIn(secret, shown)
        self.status = 403
        with self.assertRaises(RuntimeError) as caught:
            await integrations.call(ALL[0], "send_message", dict(to="Ann <7>", text="x"))
        self.assertNotIn(BOT, str(caught.exception))

    async def test_refusals_send_nothing(self):
        for c, args in (
            (ALL[0], dict(text="x")), (ALL[0], dict(to="Eve <8>", text="x")), (ALL[0], dict(to="7", text="x")), (ALL[1], dict(text=" ")),
            (ALL[1], dict(text="x" * 2001)), (ALL[1], dict(text=5)), (ALL[1], []), (ALL[4], dict(to="ann@y.test", text="x")),
        ):
            self.assertTrue((await integrations.call(c, "send_message", args)).startswith("Not sent"), args)
        with self.assertRaises(PermissionError):
            await integrations.call(ALL[1], "request", {})
        self.assertEqual(self.seen, [])

    async def test_hourly_limit(self):
        for _ in range(channels.HOURLY):
            await integrations.call(ALL[1], "send_message", dict(text="x"))
        self.assertIn("last hour", await integrations.call(ALL[1], "send_message", dict(text="x")))
        self.assertEqual(await integrations.call(ALL[2], "send_message", dict(text="x")), "Sent")
        self.assertEqual(len(self.seen), channels.HOURLY + 1)

    def test_bad_settings_are_refused(self):
        for c, change in (
            (0, dict(url="https://evil.test")), (0, dict(token="x")), (0, dict(token=BOT + "/../x")), (0, dict(allow=["Ann"])), (0, dict(allow=["A <1>", "B <1>"])),
            (1, dict(token="https://evil.test/api/webhooks/1/a")), (1, dict(token="https://discord.com.evil.test/api/webhooks/1/a")), (2, dict(token="https://evil.test/services/a")),
            (3, dict(url="https://ntfy.test/")), (3, dict(url="https://ntfy.test/a/b")), (3, dict(url="ftp://ntfy.test/a")),
            (4, dict(url="smtp://mail.x.test:465")), (4, dict(url="smtp://me%40x.test@mail.x.test")), (4, dict(token="")), (4, dict(allow=["ann"])), (4, dict(allow=["a@b.test, c@d.test"])),
        ):
            with self.assertRaises(ValueError, msg=str(change)):
                integrations.validate({**ALL[c], **change})
        for c in ALL:
            integrations.validate(c)


class Setup(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        channels._sent.clear()
        self.seen = []

        def answer(request):
            self.seen.append(request)
            if request.url.path.endswith("getUpdates"):
                return httpx.Response(200, json={"result": [
                    {"update_id": 1, "message": {"chat": {"id": 7, "type": "private", "first_name": "Ann <b>", "last_name": "Lee"}}},
                    {"update_id": 2, "message": {"chat": {"id": 7, "type": "private", "first_name": "Ann <b>", "last_name": "Lee"}}},
                    {"update_id": 3, "my_chat_member": {"chat": {"id": -100, "type": "group", "title": "Team"}}},
                ]})
            return httpx.Response(200, json=[] if request.url.path == "/run/connections" else {})

        self.enterContext(mock.patch.object(httpx, "AsyncClient", lambda **k: RealClient(transport=httpx.MockTransport(answer), **k)))
        await self.login()

    async def post(self, **body):
        return await self.http.post("/api/connections", headers=CSRF, json=body)

    async def test_telegram_from_list_to_test(self):
        found = (await self.post(action="discover", kind="telegram", token=BOT)).json()
        self.assertEqual([p["id"] for p in found], ["Ann b Lee <7>", "Team <-100>"])
        self.assertEqual((await self.post(action="save", kind="telegram", token=BOT, allow=[])).status_code, 400)
        item = (await self.post(action="save", kind="telegram", token=BOT, allow=["Team <-100>"])).json()[0]
        self.assertEqual((item["name"], item["token"]), ("Telegram", "********"))
        self.assertEqual((await self.post(action="save", id=item["id"], kind="telegram", token="********", allow=["Team <-100>", "Ann b Lee <7>"])).status_code, 200)
        self.assertEqual((await self.post(action="assign", id=item["id"], slot="0", policy="ask")).status_code, 400)
        self.assertEqual((await self.post(action="test", id=item["id"], to="Eve <8>")).status_code, 400)
        self.assertEqual((await self.post(action="test", id=item["id"], to="Team <-100>")).status_code, 200)
        self.assertEqual(json.loads(self.seen[-1].content)["chat_id"], "-100")

    async def test_single_destination_needs_no_list(self):
        item = (await self.post(action="save", kind="discord", token=HOOK, url="https://evil.test", allow=["x"])).json()[0]
        self.assertEqual((item["url"], item["allow"]), ("https://discord.com", []))
        self.assertEqual((await self.post(action="assign", id=item["id"], slot="0", policy="ask")).status_code, 200)

    async def test_mail_password_stays_with_its_server(self):
        mail = dict(action="save", kind="email", url="smtp://me%40x.test@mail.x.test:465", token="abcd efgh ijkl mnop", allow=["ann@y.test", " "])
        item = (await self.post(**mail)).json()[0]
        self.assertEqual(item["allow"], ["ann@y.test"])
        self.assertEqual((await self.post(**{**mail, "id": item["id"], "token": "********", "url": "smtp://me%40x.test@evil.test:465"})).status_code, 400)
        local = (await self.post(**{**mail, "url": "smtp://me%40x.test@localhost:1025"})).json()[1]
        self.assertEqual(local["url"], "smtp://me%40x.test@host.docker.internal:1025")


if __name__ == "__main__":
    unittest.main()
