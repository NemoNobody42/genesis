"""Exercise the console/worker coordination boundary without live credentials."""

import json
import os
from unittest import mock

import httpx
from test_boundary import CSRF, KEYS, RealClient, ServerCase

import team


class Coordination(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.status = {
            i: {
                "name": "Agent " + i,
                "active": True,
                "busy": False,
                "engine": "genesis",
                "key": "private",
                "history": ["private"],
                "last_activity": 100,
            }
            for i in KEYS
        }
        self.calls = []

        async def worker(request):
            slot = request.url.host[-1]
            self.assertEqual(request.headers["x-key"], KEYS[slot])
            if request.url.path == "/run/status":
                return httpx.Response(200, json=self.status[slot])
            self.calls.append((slot, request.url.path, json.loads(request.content)))
            return httpx.Response(200, json={"reply": "done", "history": "private"})

        def route(**kwargs):
            class Router(httpx.AsyncBaseTransport):
                async def handle_async_request(_, request):
                    transport = (
                        httpx.ASGITransport(app=self.server.app)
                        if request.url.host == "console"
                        else httpx.MockTransport(worker)
                    )
                    return await transport.handle_async_request(request)

            return RealClient(transport=Router(), **kwargs)

        self.enterContext(mock.patch.object(httpx, "AsyncClient", route))
        self.enterContext(mock.patch.dict(os.environ, TEAM_ENABLED="1"))

    async def assign(self, slot):
        return await self.http.post("/api/team", headers=CSRF, json={"overseer": slot})

    async def ask(self, slot="1", reason="It is no longer needed"):
        return await team.team_call("0", KEYS["0"], "request_agent_deletion", {"slot": slot, "reason": reason})

    async def removals(self):
        rows = (await self.http.get("/api/bots")).json()
        return next((r["removals"], r["pending"]) for r in rows if r["id"] == "0")

    async def decide(self, key, approve=True):
        return (await self.http.post("/api/team/removal", headers=CSRF, json={"id": key, "approve": approve})).status_code

    async def drop(self, key, name="Agent 1", slot="1"):
        r = await self.http.post(f"/api/{slot}/delete", headers=CSRF, json={"confirm": name, "request": key})
        return r.status_code

    def deleted(self):
        return [(slot, body) for slot, path, body in self.calls if path == "/run/delete"]

    async def test_only_the_overseer_checks_for_updates(self):
        await self.login()
        await self.assign("0")
        with mock.patch("updater.latest", return_value=dict(tag="v9.0.0", version="9.0.0", notes="n", packaged=True, checked=1)):
            self.assertIn('"latest": "9.0.0"', await team.team_call("0", KEYS["0"], "check_for_updates", {}))
            self.assertIn("denied", await team.team_call("1", KEYS["1"], "check_for_updates", {}))

    async def test_deletion_request_needs_both_confirmations(self):
        await self.login()
        await self.assign("0")
        self.assertIn("Nothing has been deleted", await self.ask())
        await self.ask()  # asking again adds nothing
        (item,), pending = await self.removals()
        self.assertEqual((item["slot"], item["name"], pending), ("1", "Agent 1", 1))
        self.assertEqual(await self.drop(item["id"]), 409)  # second step without the first
        self.assertEqual(await self.decide(item["id"]), 200)
        self.assertEqual(self.deleted(), [])  # the first step alone deletes nothing
        await self.ask()
        self.assertEqual(await self.drop("other"), 409)
        self.assertEqual(await self.drop(item["id"], "Agent 0", "0"), 409)
        self.assertEqual(await self.drop(item["id"], "Agent"), 409)
        self.server.team_state.removals[0]["ok"] -= 601
        self.assertEqual(await self.drop(item["id"]), 409)  # too long after the first
        self.assertEqual(self.deleted(), [])
        await self.decide(item["id"])
        self.assertEqual(await self.drop(item["id"]), 200)
        ((slot, body),) = self.deleted()
        self.assertEqual((slot, body["confirm"], "request" in body), ("1", "Agent 1", False))
        self.assertEqual(await self.removals(), ([], 0))

    async def test_deletion_requests_that_go_nowhere(self):
        self.assertEqual(await self.decide("x"), 401)
        await self.login()
        await self.assign("0")
        for slot, reason in (("0", "me"), ("9", "x"), ("1", " "), ("1", "x" * 501)):
            self.assertIn("denied", await self.ask(slot, reason))
        with self.assertRaises(Exception):  # a worker key opens no owner route
            async with httpx.AsyncClient() as client:
                r = await client.post("http://console:8000/api/team/removal", json={"id": "x", "approve": True},
                                      headers={"x-key": KEYS["0"], "x-genesis": "1"})
                r.raise_for_status()
        other = await team.team_call("1", KEYS["1"], "request_agent_deletion", {"slot": "0", "reason": "x"})
        self.assertIn("denied", other)
        self.assertEqual(await self.removals(), ([], 0))
        await self.ask()
        (item,), _ = await self.removals()
        self.status["1"]["name"] = "Someone else"
        self.assertEqual(await self.decide(item["id"]), 409)
        self.assertEqual(await self.decide(item["id"], False), 200)
        self.assertEqual(await self.removals(), ([], 0))
        await self.ask()
        self.server.team_state.removals[0]["expires"] = 1
        self.assertEqual(await self.removals(), ([], 0))
        await self.ask()
        self.assertEqual(len(self.server.team_state.removals), 1)
        await self.assign("1")  # a new overseer starts without the old one's requests
        self.assertEqual(self.server.team_state.removals, [])
        self.assertEqual(self.deleted(), [])

    async def test_the_owner_sorts_the_agents(self):
        put = lambda order: self.http.post("/api/team/order", json={"order": order}, headers=CSRF)
        self.assertEqual((await put(["1", "0"])).status_code, 401)
        await self.login()
        for bad in (None, "10", ["9"], ["0", "0"], [1]):
            self.assertEqual((await put(bad)).status_code, 400)
        self.assertEqual((await put(["1", "0"])).json()["order"], ["1", "0"])
        await self.assign("0")
        self.assertEqual((await self.http.get("/api/team")).json(), {"overseer": "0", "order": ["1", "0"]})
        self.assertEqual(json.loads(self.server.team_state.path.read_text())["order"], ["1", "0"])

    async def test_owner_and_worker_boundaries(self):
        self.assertEqual((await self.http.get("/api/team")).status_code, 401)
        self.assertEqual((await self.assign("0")).status_code, 401)
        await self.login()
        self.assertEqual((await self.assign("9")).status_code, 400)
        self.status["1"]["engine"] = "hermes"
        self.assertEqual((await self.assign("1")).status_code, 400)
        self.status["1"]["name"] = ""
        self.assertEqual((await self.assign("1")).status_code, 400)
        self.assertEqual((await self.assign("0")).status_code, 200)
        self.assertEqual((await self.http.get("/api/team")).json(), {"overseer": "0", "order": []})
        self.assertEqual(await team.team_tools("1", KEYS["1"]), [])
        self.assertEqual(await team.team_tools("0", KEYS["1"]), [])
        response = await self.http.post(
            "/api/1/delegate", headers=CSRF, json={"task": "do", "source": "0"}
        )
        self.assertGreaterEqual(response.status_code, 400)
        self.assertEqual(self.calls, [])
        await self.assign(None)
        self.assertEqual(await team.team_tools("0", KEYS["0"]), [])

    async def test_coordination(self):
        await self.login()
        await self.assign("0")
        self.status["0"]["busy"] = True
        tools = await team.team_tools("0", KEYS["0"])
        self.assertEqual(
            [t["function"]["name"] for t in tools],
            ["list_agents", "delegate_task", "read_messages", "request_agent_deletion", "check_for_updates", "engine_docs", "read_engine_settings", "change_engine_settings", "setup_options", "draft_agent_setup"],
        )
        roster = await team.team_call("0", KEYS["0"], "list_agents", {})
        self.assertNotIn("private", roster)
        self.assertEqual([p["slot"] for p in json.loads(roster)["agents"]], ["1"])
        reply = await team.team_call(
            "0", KEYS["0"], "delegate_task", {"slot": "1", "task": " check "}
        )
        self.assertEqual(
            json.loads(reply), {"reply": "done", "slot": "1", "status": "completed"}
        )
        self.assertEqual(
            self.calls, [("1", "/run/delegate", {"task": "check", "source": "0"})]
        )
        os.environ["TEAM_ENABLED"] = "0"
        self.assertEqual(await team.team_tools("0", KEYS["0"]), [])

    async def test_refuse_invalid_delegations(self):
        await self.login()
        await self.assign("0")
        task = {"slot": "1", "task": "check"}
        for args in (
            dict(task, slot="0"),
            dict(task, slot="9"),
            dict(task, task=" "),
            dict(task, source="0"),
        ):
            await team.team_call("0", KEYS["0"], "delegate_task", args)
        for slot, field, value in (
            ("1", "busy", True),
            ("1", "active", False),
            ("0", "active", False),
        ):
            with mock.patch.dict(self.status[slot], {field: value}):
                await team.team_call("0", KEYS["0"], "delegate_task", task)
        await self.assign("1")
        await team.team_call("0", KEYS["0"], "delegate_task", task)
        self.assertEqual(self.calls, [])

    async def test_role_persistence_and_clear(self):
        await self.login()
        await self.assign("0")
        state = self.server.team_state

        def reload_role():
            return team.Team(state.path, KEYS, state.forward).overseer

        self.assertEqual(reload_role(), "0")
        state.clear("1")
        self.assertEqual(reload_role(), "0")
        state.clear("0")
        self.assertIsNone(reload_role())
