"""Local owner profile, attributed requests and durable session lifecycle."""

import json
from urllib.parse import unquote

import httpx
from test_boundary import CSRF, KEYS, PASSWORD, ServerCase, client, fake_http, load


class Profile(ServerCase):
    async def remember(self):
        response = await self.http.post(
            "/api/login", json={"password": PASSWORD, "remember": True}, headers=CSRF
        )
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["set-cookie"].lower()
        self.assertIn("max-age=2592000", cookie)
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=strict", cookie)
        return self.http.cookies["genesis"]

    def restart(self):
        app = load(
            "server", self.server.password.parent.parent, {"KEYS": json.dumps(KEYS)}
        )
        self.addCleanup(app.comms_state.db.close)
        self.addCleanup(app.oversight_state.db.close)
        http = client(app.app, cookies=self.http.cookies)
        self.addAsyncCleanup(http.aclose)
        return http

    async def test_duration_choices_rotate_and_restore(self):
        await self.login()
        for mode in ("30", "60", "90", "forever", "session"):
            old = self.http.cookies["genesis"]
            r = await self.http.post("/api/session", json={"duration": mode}, headers=CSRF)
            self.assertEqual(r.status_code, 200)
            self.assertNotIn(old, self.server.sessions)
            self.assertNotIn(self.server.digest(old), self.server.remembered)
            self.assertEqual((await self.http.get("/api/session")).json()["duration"], mode)
            fresh = self.restart()
            restored = await fresh.get("/api/session")
            if mode == "session":
                self.assertEqual(restored.status_code, 401)
                self.assertNotIn("max-age", r.headers["set-cookie"].lower())
                continue
            self.assertEqual(restored.json()["duration"], mode)
            days = 365 if mode == "forever" else int(mode)
            self.assertIn("max-age=" + str(days*86400), r.headers["set-cookie"].lower())
            if mode == "forever":
                self.assertIsNone(restored.json()["expires"])
                renewed = await fresh.get("/api/profile")
                self.assertIn("max-age=31536000", renewed.headers["set-cookie"].lower())

    async def test_invalid_duration_preserves_session(self):
        await self.remember()
        for invalid in ("120", [], None, 60):
            r = await self.http.post("/api/session", json={"duration": invalid}, headers=CSRF)
            self.assertEqual(r.status_code, 400)
        self.assertEqual((await self.http.get("/api/session")).json()["duration"], "30")

    async def test_bootstrap_returns_only_sign_in_state(self):
        self.assertIs((await self.http.get("/signed-in")).json(), False)
        await self.remember()
        self.assertIs((await self.restart().get("/signed-in")).json(), True)
        await self.http.post("/api/logout", headers=CSRF)
        self.assertIs((await self.http.get("/signed-in")).json(), False)
        self.assertEqual((await self.http.get("/api/profile")).status_code, 401)

    async def test_ordinary_session_stops_at_restart(self):
        response = await self.login()
        self.assertNotIn("max-age", response.headers["set-cookie"].lower())
        self.assertEqual((await self.restart().get("/api/profile")).status_code, 401)

    async def test_remembered_session_restarts_and_revokes(self):
        cookie = await self.remember()
        self.assertNotIn(cookie, self.server.remember_file.read_text())
        http = self.restart()
        self.assertEqual((await http.get("/api/profile")).status_code, 200)
        self.assertEqual(
            (await http.post("/api/logout", headers=CSRF)).status_code, 200
        )
        self.assertEqual((await self.restart().get("/api/profile")).status_code, 401)

    async def test_password_reset_invalidates_remembered_cookie(self):
        await self.remember()
        self.server.password.write_text(self.server.ph.hash("another-test-password"))
        self.assertEqual((await self.restart().get("/api/profile")).status_code, 401)

    async def test_password_change_revokes_saved_session(self):
        await self.remember()
        new = "another-test-password"
        response = await self.http.post(
            "/api/password",
            headers=CSRF,
            json={"current": PASSWORD, "password": new, "confirm": new},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual((await self.restart().get("/api/profile")).status_code, 401)

    async def test_profile_validation_and_persistence(self):
        self.assertEqual((await self.http.get("/api/profile")).status_code, 401)
        await self.remember()
        self.assertEqual((await self.http.get("/api/profile")).json(), {})
        for invalid in [
            {},
            {"name": "   "},
            {"name": "a\nb"},
            {"name": 1},
            {"name": "a" * 81},
            {"name": "Me", "email": "invalid"},
        ]:
            response = await self.http.post("/api/profile", headers=CSRF, json=invalid)
            self.assertEqual(response.status_code, 400)
        for profile in [{"name": "Alex"}, {"name": "Morgan", "location": "Paris"}]:
            response = await self.http.post("/api/profile", headers=CSRF, json=profile)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                (await self.restart().get("/api/profile")).json(), response.json()
            )

    async def test_only_name_forwarded_from_stored_profile(self):
        await self.login()
        details = {"name": "Zoë O’Connor", "phone": "123456", "email": "me@example.org"}
        await self.http.post("/api/profile", headers=CSRF, json=details)
        seen = []

        def handler(req):
            seen.append(req)
            return httpx.Response(200, json=True)

        headers = {**CSRF, "x-genesis-owner": "fake"}
        with fake_http(self.server, handler):
            await self.http.post(
                "/api/0/chat", json={"text": "hello", "_owner": "fake"}, headers=headers
            )
            await self.http.post(
                "/api/0/upload",
                files={"files": ("file.txt", b"hello")},
                headers=headers,
            )
            await self.http.post("/api/0/status", json={}, headers=headers)
        self.assertEqual(len(seen), 3)
        for req in seen[:2]:
            self.assertEqual(unquote(req.headers["x-genesis-owner"]), details["name"])
            self.assertNotIn(b"fake", req.content)
            self.assertNotIn(b"example.org", req.content)
        self.assertNotIn("x-genesis-owner", seen[2].headers)
