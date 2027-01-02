"""Voice settings, and what passes through the console to a voice server."""

import json
import pathlib
import time

import engines
import httpx
import unittest
from test_boundary import CSRF, ServerCase, fake_http

LISTEN = dict(mode="server", url="http://localhost:9000/v1/", model="whisper-1", token="hear-key", language="en")
SPEAK = dict(mode="server", url="http://voice.test/v1", model="tts", token="say-key", voice="anna", speed=1.25)


class Voices(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.login()
        self.seen = []

    async def post(self, path, body, status=200):
        r = await self.http.post(path, json=body, headers=CSRF)
        self.assertEqual(r.status_code, status, r.text)
        return r

    def settings(self, **more):
        return dict(dict(listen=LISTEN, speak=SPEAK, send=True, aloud=False, agents={"1": {"voice": "bob"}, "0": {"voice": ""}}), **more)

    def server_(self, request):
        self.seen.append(request)
        path = request.url.path
        if path.endswith("/transcriptions"):
            return httpx.Response(200, json={"text": " Hello there "})
        if path.endswith("/voices"):
            return httpx.Response(200, json={"voices": ["zoe", {"id": "anna"}]})
        return httpx.Response(200, content=b"SOUND", headers={"content-type": "text/html"})

    async def test_both_ways(self):
        shown = (await self.post("/api/voice", self.settings())).json()
        self.assertNotIn("key", json.dumps(shown))
        self.assertEqual((shown["listen"]["url"], shown["agents"]), ("http://host.docker.internal:9000/v1", {"1": {"voice": "bob"}}))
        with fake_http(self.server, self.server_):
            r = await self.http.post("/api/voice/upload", content=b"\x1aE", headers={**CSRF, "content-type": "audio/webm;codecs=opus"})
            self.assertEqual(r.json(), {"text": "Hello there"})
            self.assertEqual(self.seen[-1].headers["authorization"], "Bearer hear-key")
            self.assertIn(b'filename="speech.webm"', self.seen[-1].content)
            for slot, name in (("1", "bob"), ("0", "anna")):
                r = await self.post("/api/voice/speak", dict(text="Hi", slot=slot))
                self.assertEqual((r.content, r.headers["content-type"]), (b"SOUND", "audio/mpeg"))
                self.assertEqual(json.loads(self.seen[-1].content)["voice"], name)
            self.assertEqual((await self.http.get("/api/voice/voices")).json(), ["anna", "zoe"])
            self.assertEqual((await self.http.post("/api/voice/upload", content=b"x", headers={**CSRF, "content-type": "text/html"})).status_code, 400)

    async def test_kokoro(self):
        await self.post("/api/voice", self.settings())
        await self.post("/api/voice/kokoro", dict(install=True), 409)  # no helper
        state = pathlib.Path(self.server.voice_state.path).parent
        helper = lambda **more: (state / "engines-status.json").write_text(json.dumps(dict(seen=time.time(), can_adopt=True, **more)))
        helper()
        await self.post("/api/voice/kokoro", dict(install=True), 409)  # a helper that does not know it
        helper(kokoro=False)
        await self.post("/api/voice/kokoro", dict(install="yes"), 400)
        got = (await self.post("/api/voice/kokoro", dict(install=True))).json()
        self.assertEqual(("kokoro", True, False), (got["speak"]["mode"], got["kokoro"]["pending"], got["kokoro"]["installed"]))
        job = json.loads((state / "engines.json").read_text())
        self.assertTrue(engines.valid_browser(job, 4, time.time()))
        for bad in ({**job, "image": "x"}, {**job, "browser": True}, {**job, "kokoro": 1}):
            self.assertFalse(engines.valid_browser(bad, 4, time.time()))
        await self.post("/api/voice/speak", dict(text="Hi", slot="0"), 409)
        helper(kokoro=True, done=job["id"])
        with fake_http(self.server, self.server_):
            for asked, used in (("am_adam", "am_adam"), ("af_bella(2)+af_sky(1)", "af_bella(2)+af_sky(1)"), ("Microsoft Zira", "af_heart"), ("../x", "af_heart")):
                await self.post("/api/voice/speak", dict(text="Hi", slot="0", voice=asked))
                sent = self.seen[-1]
                self.assertEqual(("http://kokoro:8880/v1/audio/speech", used), (str(sent.url), json.loads(sent.content)["voice"]))
                self.assertNotIn("authorization", sent.headers)  # the key of the owner's own server
        await self.post("/api/voice", self.settings(listen={**LISTEN, "mode": "kokoro"}), 400)
        got = (await self.post("/api/voice/kokoro", dict(install=False))).json()
        self.assertEqual("off", got["speak"]["mode"])

    async def test_keys_stay_with_their_address(self):
        await self.post("/api/voice", self.settings())
        same = self.settings(speak={**SPEAK, "token": "********", "voice": "zoe"})
        await self.post("/api/voice", {**same, "listen": {**LISTEN, "token": "********"}})
        await self.post("/api/voice", self.settings(speak={**SPEAK, "token": "********", "url": "http://elsewhere.test/v1"}), 400)
        for bad in (dict(speed=9), dict(url="file:///etc"), dict(url="http://a:b@c.test"), dict(mode="loud"), dict(model=""), dict(token="ü")):
            await self.post("/api/voice", self.settings(speak={**SPEAK, **bad}), 400)
        await self.post("/api/voice", self.settings(listen={**LISTEN, "language": "english please"}), 400)

    async def test_nothing_is_called_until_set_up_and_failures_are_plain(self):
        await self.post("/api/voice/speak", dict(text="Hi"), 409)
        await self.post("/api/voice", self.settings())
        with fake_http(self.server, lambda r: httpx.Response(401, text="secret detail")):
            r = await self.post("/api/voice/speak", dict(text="Hi"), 502)
        self.assertIn("refused the key", r.text)
        self.assertNotIn("secret detail", r.text)
        self.http.cookies.clear()
        self.assertEqual((await self.http.get("/api/voice")).status_code, 401)


if __name__ == "__main__":
    unittest.main()
