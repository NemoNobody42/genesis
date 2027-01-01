import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import push
from test_boundary import CSRF, PASSWORD, ServerCase, WorkerCase, fake_http

AT = "https://fcm.googleapis.com/fcm/send/abc"


class Browser:
    def __init__(self, at=AT):
        self.at, self.key, self.secret = at, ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef"

    def body(self, **more):
        return {"action": "on", "endpoint": self.at, "keys": dict(p256dh=push.text64(push.point(self.key.public_key())), auth=push.text64(self.secret)), "words": False, "replies": True, **more}

    def read(self, sealed):
        salt, theirs = sealed[:16], sealed[21:86]
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
        start = push.extract(salt, push.expand(push.extract(self.secret, shared), b"WebPush: info\0" + push.point(self.key.public_key()) + theirs, 32))
        plain = AESGCM(push.expand(start, b"Content-Encoding: aes128gcm\0", 16)).decrypt(push.expand(start, b"Content-Encoding: nonce\0", 12), sealed[86:], None)
        return json.loads(plain[:-1])


class StandardTests(unittest.TestCase):
    def test_the_example_of_the_standard(self):
        sender = ec.derive_private_key(int.from_bytes(push.raw64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
        sealed = push.encrypt(b"When I grow up, I want to be a watermelon", "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", "BTBZMqHH6r4Tts7J_aSIgg", push.raw64("DGv6ra1nlYgDCS1FRnbzlw"), sender)
        self.assertEqual("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN", push.text64(sealed))

    def test_only_known_services(self):
        for good in (AT, "https://web.push.apple.com/x", "https://updates.push.services.mozilla.com/wpush/v2/x", "https://wns2-by3p.notify.windows.com/w/?token=x"):
            self.assertTrue(push.allowed(good), good)
        for bad in ("http://fcm.googleapis.com/x", "https://fcm.googleapis.com:8443/x", "https://evilfcm.googleapis.com.example.com/", "https://a@fcm.googleapis.com/x", "https://notfcm.googleapis.com/x",
                    "https://127.0.0.1/", "https://[::1", None, "https://fcm.googleapis.com/" + "x" * 1000):
            self.assertFalse(push.allowed(bad), bad)


class SendingTests(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.login()
        self.push, self.sent, self.status, self.phone = self.server.push_state, [], 201, Browser()
        self.agents = []

        async def bots():
            return self.agents

        self.push.bots = bots

        def take(request):
            self.sent.append(request)
            return httpx.Response(self.status)

        self.enterContext(fake_http(push, take))

    async def post(self, **body):
        return await self.http.post("/api/push", json=body, headers=CSRF)

    async def test_hidden_and_shown_words(self):
        self.assertEqual(200, (await self.post(**self.phone.body())).status_code)
        await self.push.tell("reply", "Cain", "My **secret** plan", "agent/0/Chat")
        self.assertEqual(dict(title="An agent replied", body="", place="agent/0/Chat", tag="reply:agent/0/Chat"), self.phone.read(self.sent[0].content))
        token = self.sent[0].headers["authorization"].split("t=")[1].split(",")[0]
        self.assertEqual("https://fcm.googleapis.com", jwt.decode(token, self.push.signer().public_key(), ["ES256"], audience="https://fcm.googleapis.com")["aud"])
        await self.post(**self.phone.body(words=True, replies=False))
        await self.push.tell("reply", "Cain", "x")
        await self.push.tell("approval", "Cain needs your approval", "My **secret** plan")
        self.assertEqual(2, len(self.sent))
        self.assertEqual("My secret plan", self.phone.read(self.sent[1].content)["body"])

    async def test_news_is_told_once(self):
        await self.post(**self.phone.body())
        said = lambda n, origin="chat": dict(id=n, text="Hi", origin=origin)
        for agents, expected in (
            ([dict(id="0", name="Cain", answer=said(3), pending=1)], 0),  # how things stood already
            ([dict(id="0", name="Cain", answer=said(3), pending=1)], 0),
            ([dict(id="0", name="Cain", answer=said(5), pending=1)], 1),
            ([dict(id="0", name="Cain", answer=said(7, "agent"), pending=1)], 1),  # a talk between agents
            ([dict(id="0", name="Cain", answer=said(7), pending=2)], 2),
            ([dict(id="0", name="Cain", answer=said(7), pending=0)], 2),
            ([dict(id="0", detail="Worker unavailable")], 2),
            ([dict(id="0", name="Cain", answer=said(7), pending=0)], 2),
        ):
            self.agents = agents
            await self.push.look()
            self.assertEqual(expected, len(self.sent), agents)

    async def test_signing_out_and_dead_addresses_end_it(self):
        await self.post(**self.phone.body())
        self.status = 410
        self.assertEqual(502, (await self.post(action="test", endpoint=AT)).status_code)
        self.assertEqual({}, self.push.devices)
        self.status = 201
        await self.post(**self.phone.body())
        await self.http.post("/api/logout", json={}, headers=CSRF)
        self.sent.clear()
        await self.push.tell("reply", "Cain", "x")
        self.assertEqual(([], {}), (self.sent, self.push.devices))

    async def test_bad_requests(self):
        good = self.phone.body()
        for bad in (dict(endpoint="https://example.com/x"), dict(keys=dict(p256dh="AAAA", auth="AAAA")), dict(keys=None), dict(words=1), dict(action="x")):
            self.assertEqual(400, (await self.post(**{**good, **bad})).status_code, bad)
        self.assertEqual(200, (await self.http.get("/sw.js")).status_code)
        self.assertEqual(self.push.public(), (await self.http.get("/api/push")).json()["key"])
        self.assertTrue(self.push.key_file.exists())


class WorkerSays(WorkerCase):
    async def test_newest_answer(self):
        await self.run_action("save", self.config())
        self.assertEqual({}, self.worker.newest())
        self.worker.message("user", "Hi", origin="chat")
        self.worker.reply("Hello")
        self.worker.reply("A picture changed", visual=True)
        self.assertEqual(("Hello", "chat"), (self.worker.newest()["text"], self.worker.newest()["origin"]))
        self.assertEqual("Hello", (await self.run_action("status")).json()["answer"]["text"])


if __name__ == "__main__":
    unittest.main()
