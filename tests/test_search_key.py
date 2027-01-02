"""One Brave Search key for every agent. It never leaves the console."""
import unittest
from unittest.mock import AsyncMock, patch

import access_settings
from test_boundary import CSRF, KEYS, ServerCase, WorkerCase

KEY = "shared-test-key"


class Console(ServerCase):
    async def key(self, status=200, **body):
        r = await self.http.post("/api/search-key", json=body, headers=CSRF)
        self.assertEqual(r.status_code, status, r.text)
        self.assertNotIn(KEY, r.text)
        return r.json()

    async def search(self, slot="0", key=None, **body):
        return await self.http.post("/search/" + slot, json=body, headers={**CSRF, "x-key": KEYS[slot] if key is None else key})

    async def test_only_the_owner_sets_it_and_only_agents_use_it(self):
        await self.key(401, key=KEY)
        await self.login()
        self.assertEqual((await self.search(query="news")).status_code, 409)
        await self.key(409, test=True)
        for bad in (dict(key="a b"), dict(key=3), dict(key="a" * 513), dict(key=KEY, more=1), {}):
            await self.key(400, **bad)
        self.assertEqual(await self.key(key=KEY), dict(has_key=True))
        self.assertEqual((await self.http.get("/api/search-key")).json(), dict(has_key=True))
        with patch.object(access_settings.internet, "search", AsyncMock(return_value="Found")) as find:
            self.assertEqual((await self.search(query="news")).json(), dict(text="Found"))
            find.assert_awaited_once_with("news", KEY)
            self.assertEqual((await self.search(key="wrong", query="news")).status_code, 403)
            self.assertEqual((await self.search(key="", query="news")).status_code, 403)
            self.assertIn("works", (await self.key(test=True))["result"])
            find.side_effect = RuntimeError(KEY)
            r = await self.search(query="news")
            self.assertEqual((r.status_code, KEY in r.text), (502, False))
            await self.key(502, test=True)
        self.assertEqual((await self.search(query="x" * 401)).status_code, 400)
        self.assertEqual(await self.key(key=""), dict(has_key=False))


class Agent(WorkerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.run_action("save", self.config())

    async def settings(self, **body):
        return await self.run_action("web-settings", body)

    async def test_an_agent_searches_with_the_shared_key_unless_it_has_its_own(self):
        own, everyone = AsyncMock(return_value="Mine"), AsyncMock(return_value="Ours")
        self.assertEqual((await self.settings(fetch=False, search=True)).status_code, 400)
        r = await self.settings(fetch=False, search=True, shared=True)
        self.assertEqual(r.json(), dict(fetch=False, search=True, has_key=False))
        with patch.object(self.worker.internet, "search", own), patch.object(self.worker, "shared_search", everyone):
            self.assertIn("Ours", str(await self.worker.use_web("web_search", {"query": "news"})))
            own.assert_not_awaited()
            await self.settings(fetch=False, search=True, key="own-key")
            self.assertIn("Mine", str(await self.worker.use_web("web_search", {"query": "news"})))
            own.assert_awaited_once_with("news", "own-key")
            await self.settings(fetch=False, search=False)
            with self.assertRaises(PermissionError):
                await self.worker.use_web("web_search", {"query": "news"})
            self.assertEqual(everyone.await_count, 1)


if __name__ == "__main__":
    unittest.main()
