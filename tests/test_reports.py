"""A problem report must be useful without giving away anything private."""

import unittest
from unittest import mock

import httpx
from test_boundary import CSRF, KEYS, RealClient, ServerCase

from reports import Reports, clean


class Cleaning(unittest.TestCase):
    def test_private_things_go(self):
        for text in (
            "http://192.168.1.20:8123/api", "https://box.example.com/x?token=abc", "host 10.0.0.7 refused", "fe80::1c2b:3d4e:5f60:7a8b",
            "homeassistant.local", "ann.smith+x@example.org", "C:\\Users\\annsmith\\Genesis", "/home/annsmith/genesis",
            "Bearer abc123", "password: hunter2", "key=xyz", "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9abc", "AnnSmith", "ann smith",
            "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----",
        ):
            out = clean("Failed: " + text, ["Ann Smith", "AnnSmith"]).lower()
            for secret in ("192.168", "example", "10.0.0", "fe80", "homeassistant", "annsmith", "ann smith", "abc", "hunter2", "xyz"):
                self.assertNotIn(secret, out, text)
            self.assertIn("failed", out)

    def test_useful_things_stay(self):
        text = "- 10:42 UTC POST /api/0/chat: ValueError at worker.py:120, Cannot read properties of undefined (ui.js:88)"
        self.assertEqual(clean(text, ["Atlas"]), text)

    def test_error_text_is_never_kept(self):
        reports = Reports()
        try:
            clean(None)
        except TypeError as exc:
            exc.args = ("private words",)
            reports.note("POST", "/api/0/memory/private-id", exc)
        self.assertRegex(reports.recent[0][1], r"^POST /api/0/memory: TypeError at reports\.py:\d+$")


class Report(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()

        async def worker(request):
            slot = request.url.host[-1]
            if request.url.path != "/run/status":
                return httpx.Response(500, json={})
            return httpx.Response(200, json={"name": "Agent Smith", "active": slot == "0", "engine": "genesis", "history": ["private words"]})

        self.enterContext(mock.patch.object(httpx, "AsyncClient", lambda **k: RealClient(transport=httpx.MockTransport(worker), **k)))

    async def test_report(self):
        body = {"errors": ["Agent Smith broke http://10.1.1.1/"], "browser": "Firefox 140", "servers": [1, 2]}
        self.assertEqual((await self.http.post("/api/report", headers=CSRF, json=body)).status_code, 401)
        await self.login()
        await self.http.post("/api/0/chat", headers=CSRF, json={"text": "private words", "mode": "chat"})
        r = await self.http.post("/api/report", headers=CSRF, json=body)
        text = r.json()["details"]
        self.assertIn(f"{len(KEYS)} on Resonance, 1 paused", text)
        self.assertIn("1 of 2 connected", text)
        self.assertIn("POST /api/0/chat: 500", text)
        for secret in ("Smith", "10.1.1.1", "private"):
            self.assertNotIn(secret, text)
        self.assertTrue(r.json()["url"].startswith("https://github.com/"))
        for bad in ({"errors": "x"}, {"errors": ["x"] * 11}, {"servers": ["1", 2]}, {"browser": 5}):
            self.assertEqual((await self.http.post("/api/report", headers=CSRF, json={**body, **bad})).status_code, 400)


if __name__ == "__main__":
    unittest.main()
