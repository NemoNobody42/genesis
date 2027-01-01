"""Connections are set up once, and an agent gets only what it was given."""

import json
import unittest
from unittest import mock

from fastapi.responses import JSONResponse

from test_boundary import CSRF, HA, ServerCase, WorkerCase

import connections
import documents

HOME = {"action": "save", "kind": "ha", "name": "House", "url": "http://localhost:8123", "token": "fake-secret", "allow": ["light.desk"], "write": True}


class Shared(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.workers = {"0": [], "1": []}
        self.down = set()

        async def forward(slot, action, body):
            assert action == "connections"
            if slot in self.down or slot not in self.workers:
                return JSONResponse({"detail": "Worker unavailable"}, 503)
            if "items" not in body:
                return JSONResponse(self.workers[slot])
            self.workers[slot] = json.loads(json.dumps(body["items"]))
            return JSONResponse(True)

        self.server.library_state.forward = forward

    async def post(self, body, code=200):
        r = await self.http.post("/api/connections", json=body, headers=CSRF)
        self.assertEqual(r.status_code, code, r.text)
        self.assertNotIn("fake-secret", r.text)
        return r.json()

    async def test_assign_change_and_remove(self):
        self.assertEqual((await self.http.get("/api/connections")).status_code, 401)
        await self.login()
        (item,) = await self.post(HOME)
        self.assertEqual(item["url"], "http://host.docker.internal:8123")
        self.assertEqual(self.workers, {"0": [], "1": []})
        give = {"action": "assign", "id": item["id"], "slot": "0"}
        await self.post({**give, "policy": "always"}, 400)
        await self.post({**give, "slot": "9", "policy": "ask"}, 400)
        await self.post({**give, "policy": "ask"}, 400)
        await self.post({**give, "policy": "ask", "scope": ["light.desk"]})
        (got,) = self.workers["0"]
        self.assertEqual((got["policy"], got["token"], got["ref"]), ("ask", "fake-secret", item["id"]))
        self.assertEqual(self.workers["1"], [])
        # Editing reaches the agents that have it and keeps the hidden token.
        await self.post({**HOME, "id": item["id"], "token": "********", "allow": ["light.desk", "light.bed"]})
        self.assertEqual(self.workers["0"][0]["allow"], ["light.desk"])
        self.assertEqual(self.workers["0"][0]["token"], "fake-secret")
        moved = {**HOME, "id": item["id"], "token": "********", "url": "http://evil.test"}
        await self.post(moved, 400)
        await self.post({**moved, "action": "discover"}, 400)
        self.down.add("0")
        await self.post({**give, "policy": None}, 409)
        await self.post({"action": "delete", "id": item["id"]}, 409)
        self.down.clear()
        await self.post({"action": "delete", "id": item["id"]})
        self.assertEqual(self.workers["0"], [])

    async def test_home_assistant_address_is_only_the_server(self):
        await self.login()
        (item,) = await self.post({**HOME, "url": "http://home.test:8123/api/mcp/"})
        self.assertEqual(item["url"], "http://home.test:8123")
        too_many = {**HOME, "allow": [f"light.l{n}" for n in range(401)]}
        self.assertIn("at most 400", str(await self.post(too_many, 400)))
        # Another page on the same server keeps the token. Another server does not.
        again = {**HOME, "id": item["id"], "token": "********"}
        await self.post({**again, "url": "http://home.test:8123/lovelace/0?edit=1"})
        await self.post({**again, "url": "http://evil.test:8123/api"}, 400)
        await self.post({**again, "url": "http://home.test:8124/api"}, 400)
        await self.post(dict(action="assign", id=item["id"], slot="0", policy="ask", scope=["light.desk"]))
        # An MCP server's path is part of its address.
        rows = await self.post({**HOME, "kind": "mcp", "name": "Tools", "url": "http://home.test:8123/api/mcp", "allow": ["x"], "write": False})
        self.assertEqual(rows[-1]["url"], "http://home.test:8123/api/mcp")
        # A wrong address saved earlier is repaired, for the agent as well.
        library = self.server.library_state
        library.items[0]["url"] = self.workers["0"][0]["url"] = "http://home.test:8123/api/mcp"
        library.save()
        library.items = connections.Library(library.path, library.keys, library.forward).items
        (first, _) = (await self.http.get("/api/connections")).json()
        self.assertEqual((first["url"], self.workers["0"][0]["url"]), ("http://home.test:8123",) * 2)
        self.assertEqual((self.workers["0"][0]["token"], self.workers["0"][0]["policy"]), ("fake-secret", "ask"))

    async def test_scopes_are_independent_and_fail_closed(self):
        await self.login()
        home = {**HOME, "allow": ["light.desk", "light.bed"]}
        (item,) = await self.post(home)
        give = dict(action="assign", id=item["id"], slot="0", policy="ask")
        for bad in ([], None, ["light.no"], "light.desk"):
            await self.post(dict(give, scope=bad), 400)
        await self.post(dict(give, scope=["light.desk"]))
        await self.post(dict(give, slot="1", scope=["light.bed"]))
        await self.post(dict(give, policy="allow"))
        self.assertEqual(self.workers["0"][0]["allow"], ["light.desk"])
        self.assertEqual(self.workers["1"][0]["allow"], ["light.bed"])
        self.down.add("0")
        await self.post(dict(give, scope=["light.bed"]), 409)
        self.down.clear()
        await self.post(dict(home, id=item["id"], allow=["light.bed", "light.new"]))
        self.assertEqual(self.workers["0"], [])
        self.assertEqual(self.workers["1"][0]["allow"], ["light.bed"])
        (result,) = await self.post(dict(give, slot="1", policy=None))
        self.assertEqual(result["scopes"], {})

    async def test_older_connections_are_adopted(self):
        await self.login()
        old = dict(HA, policy="ask", description="", method="GET", write=False, name="", ref="")
        old["token"] = "fake-secret"
        self.workers = {"0": [dict(old)], "1": [dict(old, policy="allow")]}
        r = await self.http.get("/api/connections")
        self.assertNotIn("fake-secret", r.text)
        (item,) = r.json()
        self.assertEqual(item["agents"], {"0": "ask", "1": "allow"})
        self.assertEqual(self.workers["0"][0]["ref"], item["id"])
        self.assertEqual((await self.http.get("/api/connections")).json(), [item])
        self.server.library_state.clear("0")
        self.assertEqual((await self.http.get("/api/connections")).json()[0]["agents"], {"1": "allow"})


class Tools(WorkerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.worker.agent = "hermes"
        await self.run_action("save", self.config())
        await self.run_action("engine", {"engine": "hermes"})
        # The key is fixed at start. This process started without an engine.
        from fastapi import FastAPI
        import httpx
        app = FastAPI()
        self.worker.engine_tools.install(
            app, lambda: "engine-key", self.worker.engine_ready, self.worker.engine_listing, self.worker.engine_use)
        self.mcp = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://w")
        self.addAsyncCleanup(self.mcp.aclose)
        self.worker.comms.message_tools = mock.AsyncMock(return_value=([], {}))

    async def rpc(self, method, params=None, key="engine-key"):
        return await self.mcp.post(
            "/mcp", json=dict(jsonrpc="2.0", id=1, method=method, params=params or {}),
            headers={"authorization": "Bearer " + key})

    async def use(self, tool, args=None):
        r = (await self.rpc("tools/call", {"name": tool, "arguments": args or {}})).json()["result"]
        return r["content"][0]["text"], r["isError"]

    async def test_permissions_hold_for_other_engines(self):
        self.assertEqual((await self.rpc("tools/list", key="wrong")).status_code, 401)
        tools = (await self.rpc("tools/list")).json()["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["handbook", "connections", "use_connection"])
        listed, failed = await self.use("connections")
        self.assertEqual(({i["name"] for i in json.loads(listed)} - documents.NAMES, failed), (set(), False))
        light = {"name": "c0_home", "arguments": {"entity": "light.desk", "action": "turn_on"}}
        self.assertTrue((await self.use("use_connection", light))[1])
        item = dict(HA, ref="a", name="House", policy="ask", allow=["light.desk"], write=True)
        await self.run_action("connections", {"items": [item]})
        real = self.worker.call
        done = mock.AsyncMock(return_value="on")

        async def call(c, name=None, args=None):
            return await (real(c) if name is None else done(c, name, args))

        with mock.patch.object(self.worker, "call", call):
            listed, _ = await self.use("connections")
            self.assertIn("owner's approval", listed)
            self.assertNotIn(HA["token"], listed)
            text, failed = await self.use("use_connection", light)
            self.assertIn("Waiting for your approval", text)
            done.assert_not_awaited()
            flat = {"name": "c0_home", "entity": "light.desk", "action": "turn_off"}
            self.assertIn("Waiting", (await self.use("use_connection", flat))[0])
            wrong = {"name": "c0_home", "arguments": {"entity": "lock.door", "action": "turn_on"}}
            text, failed = await self.use("use_connection", wrong)
            self.assertTrue(failed)
            self.assertIn("light.desk", text)
            self.assertEqual(len((await self.run_action("pending")).json()["requests"]), 2)
            await self.run_action("connections", {"items": [dict(item, policy="allow")]})
            self.assertEqual((await self.run_action("pending")).json()["requests"], [])
            text, failed = await self.use("use_connection", light)
            self.assertFalse(failed)
            self.assertIn("\non\n", text)
            await self.run_action("pause")
            self.assertTrue((await self.use("use_connection", light))[1])
        done.assert_awaited_once()

    async def test_form_saves_keep_connections(self):
        await self.run_action("connections", {"items": [dict(HA, ref="a")]})
        cfg = self.config(engine="hermes", name="Renamed")
        self.assertEqual((await self.run_action("save", cfg)).status_code, 200)
        self.assertEqual(self.worker.get("config")["connectors"][0]["token"], HA["token"])


if __name__ == "__main__":
    unittest.main()
