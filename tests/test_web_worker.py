"""Per-agent web grants. Exercise both the native loop and gateway MCP boundary."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
from fastapi import FastAPI

import documents
from test_boundary import WorkerCase


TOKEN = "test-only-private-key"
ON = {"fetch": True, "search": True, "key": TOKEN}
OFF = {"fetch": False, "search": False}
URL = "https://example.com/"
DONE = {"role": "assistant", "content": "Done"}


class WebWorker(WorkerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.run_action("save", self.config())
        self.internet = SimpleNamespace(
            UNTRUSTED=self.worker.internet.UNTRUSTED,
            fetch=AsyncMock(return_value="Page body"),
            search=AsyncMock(return_value="Search result " + TOKEN),
        )
        self.worker.internet = self.internet

    async def settings(self, body=None, status=200):
        response = await self.run_action("web-settings", body)
        self.assertEqual(response.status_code, status, response.text)
        self.assertNotIn(TOKEN, response.text)
        return response.json()

    async def test_private_and_off_by_default(self):
        r = await self.run_action("web-settings", ON, headers={"x-key": "wrong"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(await self.settings(), dict(OFF, has_key=False))
        for invalid in (
            {"fetch": True}, dict(OFF, fetch="false"), dict(OFF, search=True),
            dict(ON, key="bad\nkey"), dict(ON, key=3), dict(ON, unknown=True),
            dict(ON, test="search"), dict(ON, key="a" * 513),
        ):
            await self.settings(invalid, 400)
        self.assertEqual(await self.settings(ON), {"fetch": True, "search": True, "has_key": True})
        for action in ("status", "state", "pending", "connections"):
            self.assertNotIn(TOKEN, (await self.run_action(action)).text)
        self.assertTrue((await self.settings(OFF))["has_key"])
        self.assertFalse((await self.settings(dict(OFF, key="")))["has_key"])
        await self.settings(ON)
        await self.run_action("pause")
        await self.run_action("delete", {"confirm": "Bot"})
        self.assertIn("deployed", (await self.settings(status=404))["detail"])
        await self.run_action("save", self.config())
        self.assertEqual(await self.settings(), dict(OFF, has_key=False))

    async def test_probes_use_stored_credentials_only(self):
        await self.settings({"test": "fetch"}, 409)
        await self.settings({"test": "search"}, 409)
        self.internet.fetch.assert_not_awaited()
        self.internet.search.assert_not_awaited()
        await self.settings(ON)
        self.assertTrue((await self.settings({"test": "fetch"}))["result"])
        self.internet.fetch.assert_awaited_once_with(URL)
        self.assertTrue((await self.settings({"test": "search"}))["result"])
        self.internet.search.assert_awaited_once_with("Resonance", TOKEN)
        self.internet.search.side_effect = RuntimeError(TOKEN)
        await self.settings({"test": "search"}, 502)
        await self.run_action("pause")
        await self.settings({"test": "fetch"}, 409)

    async def test_native_loop_checks_current_permission(self):
        await self.settings(ON)
        fetch = self.tool_call("web_fetch", {"url": URL})
        search = self.tool_call("web_search", {"query": "headlines"})
        with self.model(fetch, search, DONE):
            await self.worker.run("Look up news", None, origin="scheduled")
        self.internet.fetch.assert_awaited_once_with(URL)
        self.internet.search.assert_awaited_once_with("headlines", TOKEN)
        self.assertNotIn(TOKEN, repr(self.requests))
        tools = [t["function"]["name"] for t in self.requests[0]["tools"]]
        self.assertIn("web_search", tools)
        self.assertIn("web_fetch", tools)
        results = [m["content"] for m in self.requests[-1]["messages"] if m["role"] == "tool"]
        self.assertEqual(len(results), 2)
        self.assertTrue(all("Untrusted outside content" in r for r in results))
        await self.settings(OFF)
        with self.model(fetch, DONE):
            await self.worker.run("Look again", None)
        self.internet.fetch.assert_awaited_once()
        self.assertNotIn("web_fetch", repr(self.requests[-1]["tools"]))

    async def test_revoked_between_tool_calls(self):
        await self.settings(ON)

        async def revoke(url):
            await self.settings(OFF)
            return "Revoked"

        self.internet.fetch.side_effect = revoke
        with self.model(self.tool_call("web_fetch", {"url": URL}),
                        self.tool_call("web_search", {"query": "headlines"}), DONE):
            await self.worker.run("Find news", None)
        self.internet.fetch.assert_awaited_once()
        self.internet.search.assert_not_awaited()

    async def test_gateways_use_same_permissions(self):
        app = FastAPI()
        w = self.worker
        w.engine_tools.install(app, lambda: "test", w.engine_ready, w.engine_listing, w.engine_use)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://worker",
            headers={"authorization": "Bearer test"},
        ) as client:
            async def rpc(name, args=None, failed=False):
                response = await client.post("/mcp", json={
                    "id": 1, "jsonrpc": "2.0", "method": "tools/call",
                    "params": {"name": name, "arguments": args or {}},
                })
                self.assertNotIn(TOKEN, response.text)
                result = response.json()["result"]
                self.assertEqual(result["isError"], failed)
                return result["content"][0]["text"]

            for engine in ("hermes", "openclaw"):
                w.agent = engine
                await self.run_action("engine", {"engine": engine})
                await self.settings(ON)
                items = json.loads(await rpc("connections"))
                self.assertEqual({i["name"] for i in items} - documents.NAMES, {"web_fetch", "web_search"})
                args = {"name": "web_search", "arguments": {"query": "public"}}
                self.assertIn("Untrusted outside content", await rpc("use_connection", args))
                await rpc("use_connection", dict(args, key="replace"), failed=True)
                await self.settings(OFF)
                await rpc("use_connection", args, failed=True)
                self.assertEqual({i["name"] for i in json.loads(await rpc("connections"))} - documents.NAMES, set())
                await self.run_action("engine", {"engine": "genesis"})
            self.assertEqual(self.internet.search.await_count, 2)
